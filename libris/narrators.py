"""Design, copy and keep narrators for OmniVoice, Zonos3 Mini and Higgs TTS 3.

The library page uses the functions up to ``ask``. The rest runs in a process of
its own under the Book2Speech interpreter, which holds the speech models.
Narrators live in Book2Speech's voice folder, so both programs share them.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import wave
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

    import numpy as np

# What a designed narrator says. A few seconds are enough to know the voice, and
# a longer sample would slow OmniVoice down in every passage it reads.
SAMPLES = {
    "en": "In the evenings the old miller sat in front of his house, lit his pipe and began to tell a story.",
    "hu": "Esténként a vén molnár kiült a háza elé, rágyújtott a pipájára, és mesélni kezdett.",
    "de": "Abends setzte sich der alte Müller vor sein Haus, zündete seine Pfeife an und begann zu erzählen.",
    "es": "Por las noches, el viejo molinero se sentaba delante de su casa, encendía la pipa y empezaba a contar una historia.",
    "fr": "Le soir, le vieux meunier s'asseyait devant sa maison, allumait sa pipe et commençait à raconter une histoire.",
    "it": "La sera il vecchio mugnaio si sedeva davanti a casa, accendeva la pipa e cominciava a raccontare una storia.",
    "pt": "À noite, o velho moleiro sentava-se em frente de casa, acendia o cachimbo e começava a contar uma história.",
}
TAKES = 3
LENGTH = 1, 20  # Seconds that the engines accept as a recording.


def folder() -> Path:
    """Return Book2Speech's voice folder, found by the same rules."""
    if custom := os.getenv("BOOK2SPEECH_VOICES"):
        return Path(custom)
    if custom := os.getenv("BOOK2SPEECH_DATA"):
        return Path(custom) / "voices"
    if sys.platform == "win32":
        base = Path(os.getenv("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "book2speech" / "voices"


def language(clip: Path) -> str:
    """Return the language of a narrator's recording, or "" if it is not known.

    Narrators saved by Book2Speech itself carry no language. If it has replaced
    one of ours, the words no longer match.
    """
    try:
        data = json.loads(clip.with_suffix(".json").read_text(encoding="utf-8"))
        words = clip.with_suffix(".txt").read_text(encoding="utf-8")
        return str(data["lang"]) if data["text"] == words else ""
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def saved() -> dict[str, Path]:
    """Return the recording of each narrator by name."""
    clips = [p for p in folder().glob("*.wav") if p.with_suffix(".txt").is_file()]
    return {p.stem: p for p in sorted(clips, key=lambda p: p.stem.casefold())}


def mood_folder(name: str) -> Path:
    """Return where the recordings of a narrator in other moods are kept.

    Book2Speech does not look into folders, so they are no narrators there.
    """
    return folder() / "moods" / name


def recordings(name: str) -> dict[str, Path]:
    """Return the recordings of a narrator in other moods than calm."""
    clips = mood_folder(name).glob("*.wav")
    return {p.stem: p for p in sorted(clips) if p.with_suffix(".txt").is_file()}


def clean(name: str) -> str:
    """Return a name that can serve as a file name."""
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]|^[\s.]+|[\s.]+$', "", name)


def save(name: str, clip: Path, text: str, lang: str, mood: str = "") -> None:
    """Keep a WAV recording and the words spoken in it as a narrator.

    With a mood the recording is added to the narrator of this name. Without one
    it replaces the narrator and the recordings of the old voice in other moods.
    """
    if mood:
        target = mood_folder(name) / f"{mood}.wav"
    else:
        target = folder() / f"{name}.wav"
        shutil.rmtree(mood_folder(name), ignore_errors=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = text.strip()
    target.with_suffix(".txt").write_text(text, encoding="utf-8")
    target.with_suffix(".json").write_text(json.dumps({"lang": lang, "text": text}))
    # The recording comes last, because its time tells that the voice has changed.
    temp = target.with_suffix(".tmp")
    shutil.copyfile(clip, temp)
    temp.replace(target)


def remove(name: str) -> None:
    """Delete a narrator."""
    for suffix in (".wav", ".txt", ".json"):
        (folder() / (name + suffix)).unlink(missing_ok=True)
    shutil.rmtree(mood_folder(name), ignore_errors=True)


def ask(
    program: str,
    request: dict[str, Any],
    progress: Callable[[str], object],
    finished: Callable[[], object] = lambda: None,
) -> Any:
    """Send a request to the speech models and return the answer.

    Args:
        program: Book2Speech command. Empty searches PATH.
        request: Name of a function in ``ACTIONS`` under ``action``, and its
            arguments.
        progress: Receives status messages.
        finished: Called when a part of the work is complete, such as a chapter.

    Raises:
        RuntimeError: If Book2Speech is missing or the request fails.
    """
    from .live import interpreter

    python = interpreter(program)
    if not python:
        raise RuntimeError(
            "Book2Speech was not found. Choose its command under Audio → Book2Speech."
        )
    with subprocess.Popen(
        [python, "-B", str(Path(__file__).resolve()), json.dumps(request)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as process:
        assert process.stdout is not None
        for line in process.stdout:
            # The models may print messages of their own.
            if not line.startswith('{"narrator": '):
                continue
            kind, value = json.loads(line)["narrator"]
            if kind == "progress":
                progress(value)
            elif kind == "finished":
                finished()
            elif kind == "error":
                raise RuntimeError(value)
            else:
                return value
    raise RuntimeError("The speech model stopped unexpectedly.")


def write(path: Path, samples: np.ndarray, rate: int) -> str:
    """Write a mono WAV file and return its path."""
    import numpy as np

    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        out.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
    return str(path)


def patiently(action: Callable[[], Any], report: Callable[[str], object]) -> Any:
    """Repeat an action while the model it needs is being downloaded."""
    from engines import Downloading

    while True:
        try:
            return action()
        except Downloading as exc:
            report(str(exc))
            time.sleep(2)


def design(
    report: Callable[[str], object],
    style: str,
    speed: float,
    text: str,
    lang: str,
    out: str,
) -> list[str]:
    """Let OmniVoice invent people who match a description, one per take."""
    from engines import ENGINES

    engine = ENGINES["omni"]
    report("Loading OmniVoice…")
    patiently(lambda: engine.model, report)
    import torch

    takes = []
    for i in range(1, TAKES + 1):
        report(f"Designing take {i} of {TAKES}…")
        torch.manual_seed(secrets.randbelow(1 << 31))
        samples, rate = engine.design(text, style, lang, speed)
        if not LENGTH[0] <= len(samples) / rate <= LENGTH[1]:
            raise RuntimeError(
                f"The sample is {len(samples) / rate:.1f} seconds long. Change its text"
                f" so that it takes {LENGTH[0]} to {LENGTH[1]} seconds to say."
            )
        takes.append(write(Path(out) / f"take{i}.wav", samples, rate))
    return takes


def copy(report: Callable[[str], object], clip: str, out: str) -> str:
    """Check a recording and convert it to WAV."""
    from src.reference import VoiceReference

    report("Checking the recording…")
    samples, rate = VoiceReference.from_path(Path(clip)).decode()
    return write(Path(out) / "copy.wav", samples, rate)


def hear(
    report: Callable[[str], object],
    engine: str,
    name: str,
    text: str,
    lang: str,
    out: str,
) -> str:
    """Let an engine read a text with a saved narrator."""
    from engines import ENGINES, SAVED

    speaker = ENGINES[engine]
    if not speaker.installed():
        raise RuntimeError(
            f"{speaker.label} is not installed in the Book2Speech environment."
        )
    report(f"Loading {speaker.label}…")
    patiently(lambda: speaker.model, report)
    report(f"{speaker.label} is reading…")
    samples, rate = speaker.speak(text, SAVED + name, lang, False, lambda: False)
    return write(Path(out) / f"{engine}.wav", samples, rate)


def record(
    report: Callable[..., object], engine: str, voice: str, lang: str, source: str
) -> None:
    """Let an engine read chapters, and write their audio and word times.

    All of them are one piece of work, so the model is loaded once, and an engine
    that speaks several passages at once goes on with the next chapter early.

    Args:
        report: Receives status messages, and ``kind="finished"`` after a chapter.
        engine: A key of ``ENGINES``.
        voice: A name from its voices. Empty uses the first one.
        lang: The language.
        source: A JSON file with the audio file and the lines of each chapter.
    """
    from engines import ENGINES, LISTENER
    from timed_speech import render, share_words, split

    speaker = ENGINES[engine]
    if not speaker.installed():
        raise RuntimeError(
            f"{speaker.label} is not installed in the Book2Speech environment."
        )
    report(f"Loading {speaker.label}…")
    patiently(lambda: speaker.model, report)
    try:
        patiently(lambda: LISTENER.prepare(lang), report)
    except (RuntimeError, OSError):
        report("The speech checker is not available. Recording without it…")
    voice = voice or next(iter(speaker.built_in()))
    chapters = json.loads(Path(source).read_bytes())
    # Shorter passages than Kokoro's, so that the mood can change more often.
    parts = [split(lines, 300) for _, lines in chapters]
    texts = [text for part in parts for text in part]
    passages = (
        (samples, rate, share_words(text, samples, rate))
        for text, (samples, rate) in zip(texts, speaker.read(texts, voice, lang))
    )
    for (target, lines), part in zip(chapters, parts):
        render(lines, Path(target), passages, len(part), report)
        report("", kind="finished")


ACTIONS = {"design": design, "copy": copy, "hear": hear, "record": record}


def main(request: dict[str, Any]) -> None:
    """Carry out a request and print the messages and the answer."""
    output = sys.stdout
    sys.stdout = sys.stderr

    def send(value: object, kind: str = "progress") -> None:
        print(json.dumps({"narrator": [kind, value]}), file=output, flush=True)

    try:
        action = ACTIONS[request.pop("action")]
        send(action(send, **request), "result")
    except Exception as exc:
        text = str(exc) or type(exc).__name__
        if "out of memory" in text.lower():
            text = "The graphics card has too little free memory. Close other programs that use it."
        send(text[:300], "error")


if __name__ == "__main__":
    main(json.loads(sys.argv[1]))
