"""Small, session-scoped speech worker for the desktop reader.

This file also runs directly under the user's Book2Speech Python interpreter.
"""

from __future__ import annotations

import base64
import functools
import hashlib
import heapq
import io
import json
import math
import os
import re
import secrets
import select
import shutil
import socket
import subprocess
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    import numpy as np
    from kokoro import KModel, KPipeline

if __package__:
    from .engines import (
        ENGINES,
        LISTENER,
        SAVED,
        Cancelled,
        Downloading,
        Engine,
        Task,
        free_memory,
    )
    from .takes import spoken_length
    from .timed_speech import RATE, pointers, share_words, speech
else:
    from engines import (
        ENGINES,
        LISTENER,
        SAVED,
        Cancelled,
        Downloading,
        Engine,
        Task,
        free_memory,
    )
    from takes import spoken_length
    from timed_speech import RATE, pointers, share_words, speech

# Kokoro's voice IDs and labels per language, best first. The reader page shares
# this file. Voices of the other engines start with the engine, as in omni:female.
VOICES: dict[str, dict[str, str]] = json.loads(
    (Path(__file__).parent / "reader_assets" / "voices.json").read_text(
        encoding="utf-8"
    )
)
VOICE_IDS = {voice for voices in VOICES.values() for voice in voices}
EXTRAS = {
    "j": 'Japanese needs more packages in the Book2Speech environment: pip install "misaki[ja]", then python -m unidic download',
    "z": 'Chinese needs more packages in the Book2Speech environment: pip install "misaki[zh]"',
}
FRAMES_PER_SECOND = 25  # Of engines that speak several passages at once.
LOCK = threading.Lock()
IDLE = 900
RESTING = 300  # Seconds without speech until a large model leaves the memory.
SPEECH = Path.home() / ".libris" / "speech"
SPEECH_LIMIT = 1 << 30  # About four hours of narration.
# Counts the changes to how the engines beside Kokoro are used. Stored passages
# from before such a change are spoken again.
RECIPE = 2


def default_voice(lang: str) -> str:
    """Return the preferred Kokoro voice for a language."""
    return next(iter(VOICES[lang]))


def accent(lang: str, voice: str = "") -> str:
    """Return Kokoro's one-letter language code.

    English has two, so the voice decides between American and British.
    """
    if lang == "en" and voice.startswith("b"):
        return "b"
    return default_voice(lang)[0]


def interpreter(program: str = "") -> str | None:
    """Find the Python that runs Book2Speech, where Kokoro is installed."""
    exe = shutil.which(program or "book2speech")
    if not exe:
        return None
    cli = Path(exe)
    choices = [
        cli.with_name("python.exe"),
        cli.with_name("python"),
        cli.parent.parent / "python.exe",
    ]
    return next((str(p) for p in choices if p.is_file()), shutil.which("python"))


def reader_url(
    index: Path,
    fragment: str = "",
    program: str = "",
    on_start: Callable[[subprocess.Popen[str]], object] | None = None,
) -> str:
    """Start a speech worker if possible and return the reader address.

    ``on_start`` receives the worker process so the caller can stop it.
    """
    url = index.as_uri()
    python = interpreter(program)
    if python:
        try:
            server = subprocess.Popen(
                [python, "-B", str(Path(__file__).resolve()), "serve"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            assert server.stdout is not None
            greeting = server.stdout.readline().strip()
            server.stdout.close()
            if greeting.startswith("live="):
                fragment = fragment + "&" + greeting
                if on_start:
                    on_start(server)
        except OSError:
            pass
    return url + ("#" + fragment if fragment else "")


@functools.lru_cache(maxsize=1)
def model() -> KModel:
    """Load the shared Kokoro model once."""
    import torch
    from huggingface_hub import hf_hub_download
    from kokoro import KModel

    torch.set_num_threads(min(4, torch.get_num_threads()))
    config, weights = (
        cached_asset(name, hf_hub_download)
        for name in ("config.json", "kokoro-v1_0.pth")
    )
    return KModel("hexgrad/Kokoro-82M", config, weights).eval()


def cached_asset(name: str, download: Callable[..., str]) -> str:
    """Return a model file, avoiding network requests once it is cached."""
    from huggingface_hub import try_to_load_from_cache

    repo = "hexgrad/Kokoro-82M"
    existing = try_to_load_from_cache(repo, name)
    return (
        existing if isinstance(existing, str) else download(repo_id=repo, filename=name)
    )


@functools.lru_cache(maxsize=3)
def pipeline(code: str) -> KPipeline:
    """Load the text processing for one of Kokoro's language codes."""
    from kokoro import KPipeline

    try:
        return KPipeline(
            lang_code=code, repo_id="hexgrad/Kokoro-82M", model=model(), device="cpu"
        )
    except (ImportError, RuntimeError) as exc:
        if code in EXTRAS:
            raise RuntimeError(EXTRAS[code]) from exc
        raise


def engine_of(voice: str) -> tuple[Engine | None, str]:
    """Split a voice ID into its engine and name. Kokoro has no engine object."""
    key, colon, name = voice.partition(":")
    return (ENGINES[key], name) if colon else (None, voice)


def known_voice(voice: object, lang: object) -> bool:
    """Tell whether a voice exists and the language is a plain code."""
    if not isinstance(voice, str) or not isinstance(lang, str):
        return False
    if voice in VOICE_IDS:
        return True
    key, _, name = voice.partition(":")
    engine = ENGINES.get(key)
    if not engine or not re.fullmatch("[a-z]{2,3}", lang):
        return False
    return (
        voice in engine.voices()
        if name.startswith(SAVED)
        else name in engine.built_in()
    )


def cache_file(text: str, voice: str, lang: str = "") -> Path:
    """Return where the narration of a passage is stored."""
    engine, name = engine_of(voice)
    parts = ["live-v1", voice, text]
    if engine:
        parts += [lang, engine.identity(name, lang), RECIPE]
    key = json.dumps(parts).encode()
    return SPEECH / (hashlib.sha256(key).hexdigest() + ".json")


def recall(text: str, voice: str, lang: str = "") -> bytes | None:
    """Return stored narration and mark it as recently used."""
    try:
        path = cache_file(text, voice, lang)
        payload = path.read_bytes()
        os.utime(path)
    except OSError:
        return None
    return payload


def store(text: str, voice: str, payload: bytes, lang: str = "") -> None:
    """Keep narration on disk and drop the least recently used beyond the limit.

    Reading goes on without a cache if the disk is full or read-only.
    """
    try:
        path = cache_file(text, voice, lang)
        SPEECH.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_bytes(payload)
        temp.replace(path)
        files = [(p.stat(), p) for p in SPEECH.glob("*.json")]
        total = sum(stat.st_size for stat, _ in files)
        for stat, old in sorted(files, key=lambda item: item[0].st_mtime_ns):
            if total <= SPEECH_LIMIT:
                break
            if old != path:
                old.unlink(missing_ok=True)
                total -= stat.st_size
    except OSError:
        pass


def package(samples: np.ndarray, rate: int, words: list[list[float]]) -> bytes:
    """Return JSON holding WAV audio and word times."""
    import numpy as np

    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        out.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    return json.dumps(
        {"audio": base64.b64encode(buf.getvalue()).decode("ascii"), "words": words}
    ).encode()


def alone(engine: Engine, action: Callable[[], Any]) -> Any:
    """Let an engine do something while no other one is on the graphics card.

    Raises:
        RuntimeError: If the card has too little memory, in words for the reader.
    """
    others = [e for e in ENGINES.values() if e is not engine and e.loaded()]
    for other in others:
        other.release()
    if others:
        free_memory()
    try:
        return action()
    except Exception as exc:
        if "out of memory" not in str(exc).lower():
            raise
        engine.release()
    # Outside the handler, where nothing holds on to the failed step any more.
    free_memory()
    raise RuntimeError(
        f"The graphics card has too little free memory for {engine.label}. "
        "Close other programs that use it, then press Play."
    )


def narrate(
    text: str,
    voice: str,
    lang: str = "",
    quick: bool = False,
    gone: Callable[[], bool] = lambda: False,
) -> bytes:
    """Synthesize a passage as JSON holding WAV audio and word times.

    Args:
        text: The passage.
        voice: A Kokoro voice, or an engine and its voice as in ``omni:female``.
        lang: The language for engines whose voices speak several.
        quick: Prefer speed to quality, since the reader is about to wait.
        gone: Tells whether the reader has stopped waiting for this passage.
    """
    engine, name = engine_of(voice)
    if engine:
        samples, rate = alone(
            engine, lambda: engine.speak(text, name, lang, quick, gone)
        )
        marks = share_words(text, samples, rate)
        return package(samples, rate, pointers([text], marks))
    from huggingface_hub import hf_hub_download

    synth = pipeline(voice[0])
    path = cached_asset(f"voices/{voice}.pt", hf_hub_download)
    samples, marks = speech(synth, text, path)
    return package(samples, RATE, pointers([text], marks))


def passage(
    text: str,
    voice: str,
    lang: str = "",
    quick: bool = False,
    gone: Callable[[], bool] = lambda: False,
) -> bytes:
    """Return narration from the cache, or synthesize one passage at a time.

    Raises:
        Cancelled: If the reader left before the passage was ready.
    """
    payload = recall(text, voice, lang)
    if payload is None:
        with LOCK:
            if gone():
                raise Cancelled
            # A parallel request may have finished the same passage meanwhile.
            payload = recall(text, voice, lang)
            if payload is None:
                payload = narrate(text, voice, lang, quick, gone)
                store(text, voice, payload, lang)
    return payload


class Later(Exception):
    """The passage takes longer. The page shows the message and asks again."""


class Wanted(Task):
    """A passage that the reader page will need soon."""

    def __init__(self, text: str, voice: str, lang: str, queue: Queue) -> None:
        """Look for the passage in the cache."""
        super().__init__(text)
        self.voice, self.lang, self.queue = voice, lang, queue
        self.payload = recall(text, voice, lang)
        self.final = self.payload is not None
        self.taken = self.final
        self.dropped = False
        self.error: Exception | None = None

    def gone(self) -> bool:
        """Tell whether the page has moved on or stopped asking."""
        with self.queue.changed:
            if not self.queue.needs(self):
                self.dropped = True
            return self.dropped

    def quick(self) -> bool:
        """Tell whether the page has little speech left to play."""
        return self.queue.quick

    def spoken(self, final: bool) -> None:
        """Keep a take for the page."""
        assert self.best is not None
        samples = self.best[1]
        marks = share_words(self.text, samples, RATE)
        payload = package(samples, RATE, pointers([self.text], marks))
        if final:  # Until then it has flaws that nobody should hear twice.
            store(self.text, self.voice, payload, self.lang)
        with self.queue.changed:
            self.payload, self.final = payload, final
            self.queue.changed.notify_all()


class Queue:
    """Speaks the passage that the page waits for together with the next ones.

    An engine that speaks several passages at once may need minutes for each, and
    still be faster than the listener with all of them. So each request names the
    passages that follow. A thread speaks them, also between two requests.
    """

    PATIENCE = 5  # Seconds until the page gets an answer, if only to ask again.
    MEMORY = 10  # Seconds without a request after which nobody seems to listen.
    LONG = 26  # Seconds of speech in a long passage. The page begins with short ones.
    SOUND = 0.25  # Seconds to compute the sound of a second of speech and check it.
    SPARE = 8  # Seconds that passages lose while the prompts of later ones are read.

    def __init__(self) -> None:
        """Start without passages."""
        self.changed = threading.Condition()
        self.wanted: dict[str, Wanted] = {}
        self.asked = 0.0
        self.quick = True
        self.thread: threading.Thread | None = None

    def needs(self, task: Wanted) -> bool:
        """Tell whether the page still wants a passage."""
        recent = time.monotonic() - self.asked < self.MEMORY
        return recent and self.wanted.get(task.text) is task

    def clear(self) -> None:
        """Forget all passages, so that another engine can have the card."""
        with self.changed:
            self.wanted = {}

    def ask(self, texts: Sequence[str], voice: str, lang: str, quick: bool) -> None:
        """Replace the passages to speak by those that are needed now."""
        self.asked, self.quick = time.monotonic(), quick
        old, self.wanted = self.wanted, {}
        for text in texts:
            task = old.get(text)
            same = task and (task.voice, task.lang) == (voice, lang)
            if not same or task.dropped or task.error:
                task = Wanted(text, voice, lang, self)
            self.wanted[text] = task
        if not self.thread and not all(t.taken for t in self.wanted.values()):
            self.thread = threading.Thread(target=self.work, daemon=True)
            self.thread.start()

    def following(self, voice: str, lang: str) -> Wanted | None:
        """Return the next passage in a voice that nobody speaks yet."""
        with self.changed:
            for task in self.wanted.values():
                if not task.taken and (task.voice, task.lang) == (voice, lang):
                    task.taken = True
                    return task
        return None

    def work(self) -> None:
        """Speak until nothing is left to do."""
        while True:
            with self.changed:
                task = next((t for t in self.wanted.values() if not t.taken), None)
                if not task:
                    self.thread = None
                    return
                longest = max(self.wanted, key=len)
            voice, lang = task.voice, task.lang
            engine, name = engine_of(voice)
            assert engine is not None

            def speak() -> None:
                following = functools.partial(self.following, voice, lang)
                for _ in engine.together(following, name, lang, longest, self.LONG):
                    pass

            try:
                with LOCK:
                    alone(engine, speak)
            except Exception as exc:
                with self.changed:
                    for task in self.wanted.values():
                        if not task.final:
                            task.taken, task.error = True, exc
                    self.changed.notify_all()

    def delay(self, rate: float) -> float | None:
        """Estimate how long to wait until speech can go on without a gap.

        Args:
            rate: How fast the page plays it.

        Returns:
            Seconds, or None as long as nobody knows.
        """
        engine, _ = engine_of(next(iter(self.wanted.values())).voice)
        assert engine is not None
        # The other thread may unload the model, and this one must not load it.
        pace = getattr(vars(engine).get("model"), "pace", 0)
        places: list[float] = []  # When the passages being spoken are finished.
        checked = played = result = 0.0
        for task in self.wanted.values():
            length = len(task.best[1]) / RATE if task.best else spoken_length(task.text)
            if not task.payload:
                if not pace:
                    return None
                said = task.line.frames if task.line else 0
                frames = max(0.0, length * FRAMES_PER_SECOND - said)
                start = heapq.heappop(places) if places and not task.line else 0.0
                heapq.heappush(places, start + frames * pace)
                checked = max(checked, start + frames * pace) + length * self.SOUND
                result = max(result, checked + self.SPARE - played)
            played += length / rate
        return result

    def passage(
        self,
        texts: Sequence[str],
        voice: str,
        lang: str,
        quick: bool,
        silent: bool,
        rate: float,
        gone: Callable[[], bool] = lambda: False,
    ) -> bytes:
        """Return speech for the first passage, and go on with the others.

        Args:
            texts: The passage and those that follow it.
            voice: An engine and its voice.
            lang: The language.
            quick: Whether the page has little speech left to play. A take that
                needs to be repeated is good enough then.
            silent: Whether the page waits for this passage to go on. It gets the
                passage only if the next ones will be ready in time.
            rate: How fast the page plays.
            gone: Tells whether the page has closed the connection.

        Raises:
            Cancelled: If the page left.
            Later: If it takes longer.
        """
        until = time.monotonic() + self.PATIENCE
        with self.changed:
            task = self.wanted.get(texts[0])
            # The page has not heard of an error between its last two requests.
            if not (task and task.error and task.voice == voice and self.needs(task)):
                self.ask(texts, voice, lang, quick)
                task = self.wanted[texts[0]]
            while True:
                if task.error:
                    self.wanted = {}  # The next request tries again.
                    raise task.error
                delay = self.delay(rate) if silent and self.wanted else 0.0
                if task.payload and (task.final or quick) and delay == 0:
                    return task.payload
                if gone() or not self.needs(task):
                    raise Cancelled
                left = until - time.monotonic()
                if left <= 0:
                    break
                self.changed.wait(min(left, 0.5))
        about = f" · about {math.ceil(delay / 10) * 10} seconds" if delay else ""
        raise Later(f"Preparing speech{about}…")


QUEUE = Queue()


def offer() -> str:
    """Describe the installed engines for the reader page, as URL-safe Base64.

    The page starts with the first one that speaks the language.
    """
    engines = [
        {
            "label": engine.label,
            "download": "" if engine.folder() else engine.size,
            "langs": sorted(engine.languages) if engine.languages else None,
            "voices": engine.voices(),
            "several": engine.several,
        }
        for engine in sorted(ENGINES.values(), key=lambda e: not e.suits())
        if engine.installed()
    ]
    data = json.dumps(engines, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(data).decode().rstrip("=") if engines else ""


class SpeechServer(ThreadingHTTPServer):
    """Loopback server with a session key and the time of its last request."""

    key: str
    used: float
    spoke: float = 0.0

    def service_actions(self) -> None:
        """Unload large models after a while without speech."""
        if self.spoke and time.monotonic() - self.spoke > RESTING:
            if LOCK.acquire(blocking=False):
                try:
                    self.spoke = 0.0
                    for engine in ENGINES.values():
                        engine.release()
                    LISTENER.release()
                    free_memory()
                finally:
                    LOCK.release()


class SpeechHandler(BaseHTTPRequestHandler):
    """Answer the reader page. Other origins and hosts are refused."""

    server: SpeechServer

    def log_message(self, format: str, *args: Any) -> None:
        """Keep book passages out of the console."""

    def valid(self) -> bool:
        """Accept only the local reader page talking to this server."""
        return (
            self.path in ("/speak", "/ping")
            and self.headers.get("Origin") in ("null", "file://")
            and self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"
        )

    def reply(self, status: int, body: bytes = b"") -> None:
        """Send a JSON response that the local page may read."""
        self.send_response(status)
        self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
        self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "POST")
        self.send_header("Access-Control-Allow-Headers", "Content-Type,X-Libris-Key")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def gone(self) -> bool:
        """Tell whether the page has closed this connection."""
        try:
            ready, _, _ = select.select([self.connection], [], [], 0)
            return bool(ready) and not self.connection.recv(1, socket.MSG_PEEK)
        except OSError:
            return True

    def do_OPTIONS(self) -> None:
        """Answer the browser's preflight request."""
        if self.valid():
            self.reply(204)
        else:
            self.send_error(403)

    def do_POST(self) -> None:
        """Return speech for a passage, or note that the reader is still open."""
        if not self.valid() or not secrets.compare_digest(
            self.headers.get("X-Libris-Key", ""), self.server.key
        ):
            self.send_error(403)
            return
        self.server.used = time.monotonic()
        if self.path == "/ping":
            self.reply(204)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536:
                raise ValueError
            data = json.loads(self.rfile.read(size))
            voice, lang = data["voice"], data.get("lang", "")
            following = data.get("next", [])
            rate = min(4.0, max(0.25, float(data.get("rate", 1))))
            if not isinstance(following, list):
                raise ValueError
            texts = [data["text"], *following]
            if (
                not all(isinstance(t, str) and 0 < len(t) <= 500 for t in texts)
                or len(texts) > 20
                or not known_voice(voice, lang)
            ):
                raise ValueError
        except (ValueError, TypeError, KeyError, AttributeError):
            self.reply(400, b'{"error":"Invalid voice or passage"}')
            return
        try:
            quick, silent = bool(data.get("quick")), bool(data.get("silent"))
            engine, _ = engine_of(voice)
            if engine and engine.several:
                payload = QUEUE.passage(
                    texts, voice, lang, quick, silent, rate, self.gone
                )
            else:
                QUEUE.clear()
                payload = passage(texts[0], voice, lang, quick, self.gone)
        except Cancelled:
            return
        except (Downloading, Later) as exc:
            self.reply(202, json.dumps({"wait": str(exc)}).encode())
            return
        except Exception as exc:
            self.reply(500, json.dumps({"error": str(exc)[:240]}).encode())
            return
        finally:
            self.server.used = self.server.spoke = time.monotonic()
        self.reply(200, payload)


def serve() -> None:
    """Print the port and key, then serve until the reader has been gone a while."""
    with SpeechServer(("127.0.0.1", 0), SpeechHandler) as server:
        server.timeout = 5
        server.key = secrets.token_urlsafe(32)
        server.used = time.monotonic()
        engines = offer()
        suffix = "." + engines if engines else ""
        print(f"live={server.server_port}.{server.key}{suffix}", flush=True)
        sys.stdout = open(os.devnull, "w")
        while time.monotonic() - server.used < IDLE or LOCK.locked():
            server.handle_request()
            server.service_actions()


if __name__ == "__main__" and sys.argv[1:] == ["serve"]:
    serve()
