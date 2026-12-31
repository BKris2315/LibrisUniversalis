"""Small, session-scoped Kokoro worker for the desktop reader.

This file also runs directly under the user's Book2Speech Python interpreter.
"""

import base64
import functools
import io
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

VOICES = (
    "af_heart",
    "af_bella",
    "af_sarah",
    "am_michael",
    "am_adam",
    "bf_emma",
    "bm_george",
)
LOCK = threading.Lock()
IDLE = 900


def interpreter(program=""):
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


def reader_url(index, fragment="", program="", on_start=None):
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
def model():
    import torch
    from huggingface_hub import hf_hub_download
    from kokoro import KModel

    torch.set_num_threads(min(4, torch.get_num_threads()))
    get = lambda name: cached_asset(name, hf_hub_download)
    return KModel(
        "hexgrad/Kokoro-82M", get("config.json"), get("kokoro-v1_0.pth")
    ).eval()


def cached_asset(name, download):
    from huggingface_hub import try_to_load_from_cache

    repo = "hexgrad/Kokoro-82M"
    existing = try_to_load_from_cache(repo, name)
    return (
        existing if isinstance(existing, str) else download(repo_id=repo, filename=name)
    )


@functools.lru_cache(maxsize=2)
def pipeline(accent):
    from kokoro import KPipeline

    return KPipeline(
        lang_code=accent, repo_id="hexgrad/Kokoro-82M", model=model(), device="cpu"
    )


@functools.lru_cache(maxsize=6)
def narrate(text, voice):
    import numpy as np
    from huggingface_hub import hf_hub_download

    if __package__:
        from .timed_speech import WORD, pointers
    else:
        from timed_speech import WORD, pointers
    synth = pipeline(voice[0])
    path = cached_asset(f"voices/{voice}.pt", hf_hub_download)
    parts = []
    marks = []
    frames = 0
    for result in synth(text, voice=path):
        data = np.asarray(result.audio, dtype=np.float32).reshape(-1)
        for token in result.tokens or ():
            if token.start_ts is None or token.end_ts is None:
                continue
            for w in WORD.findall(token.text):
                marks.append(
                    (w, frames / 24000 + token.start_ts, frames / 24000 + token.end_ts)
                )
        frames += len(data)
        parts.append(data)
    if not frames:
        raise ValueError("No spoken words in this passage")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        out.writeframes(
            (np.clip(np.concatenate(parts), -1, 1) * 32767).astype("<i2").tobytes()
        )
    return json.dumps(
        {
            "audio": base64.b64encode(buf.getvalue()).decode("ascii"),
            "words": pointers([text], marks),
        }
    ).encode()


class SpeechHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def valid(self):
        return (
            self.path == "/speak"
            and self.headers.get("Origin") in ("null", "file://")
            and self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"
        )

    def reply(self, status, body=b""):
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

    def do_OPTIONS(self):
        if self.valid():
            self.reply(204)
        else:
            self.send_error(403)

    def do_POST(self):
        if not self.valid() or not secrets.compare_digest(
            self.headers.get("X-Libris-Key", ""), self.server.key
        ):
            self.send_error(403)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                raise ValueError
            data = json.loads(self.rfile.read(size))
            text, voice = data["text"], data["voice"]
            if (
                not isinstance(text, str)
                or not 0 < len(text) <= 500
                or voice not in VOICES
            ):
                raise ValueError
        except (ValueError, TypeError, KeyError):
            self.reply(400, b'{"error":"Invalid voice or passage"}')
            return
        self.server.used = time.monotonic()
        try:
            with LOCK:
                payload = narrate(text, voice)
        except Exception as exc:
            self.reply(500, json.dumps({"error": str(exc)[:180]}).encode())
            return
        self.reply(200, payload)


def serve():
    with ThreadingHTTPServer(("127.0.0.1", 0), SpeechHandler) as server:
        server.timeout = 5
        server.key = secrets.token_urlsafe(32)
        server.used = time.monotonic()
        print(f"live={server.server_port}.{server.key}", flush=True)
        sys.stdout = open(os.devnull, "w")
        while time.monotonic() - server.used < IDLE or LOCK.locked():
            server.handle_request()


if __name__ == "__main__" and sys.argv[1:] == ["serve"]:
    serve()
