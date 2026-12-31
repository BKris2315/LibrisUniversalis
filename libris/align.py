"""Optional local transcription for chapter recordings without word timestamps."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import url2pathname

from . import reader
from .timed_speech import WORD, pointers
from .typedefs import Book, Progress


def align(
    book: Book,
    lang: str,
    indices: Iterable[int],
    progress: Progress,
    model: str = "tiny",
) -> Book:
    """Add Whisper word times to existing chapter recordings.

    Args:
        book: Shelf book, changed in place.
        lang: Language of the recordings.
        indices: Zero-based chapters to align.
        progress: Receives status messages.
        model: Whisper model name. A copy of ``tiny`` on the shelf is used first.

    Raises:
        RuntimeError: If faster-whisper is not installed.
        ValueError: If too few words match the text.
    """
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            'Install the optional alignment dependencies with pip install ".[align]"'
        ) from exc
    cached = reader.LIBRARY / "models" / "whisper-tiny"
    if model == "tiny" and (cached / "model.bin").is_file():
        model = str(cached)
    side = book["langs"].index(lang)
    speech = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=2)
    for i in indices:
        chapter = book["chapters"][i]
        url = urlsplit(chapter["audio"][lang])
        if url.scheme != "file" or url.netloc:
            raise ValueError("Expected a local chapter recording")
        path = Path(url2pathname(url.path))
        segments, info = speech.transcribe(
            str(path),
            language=lang,
            word_timestamps=True,
            beam_size=1,
            condition_on_previous_text=False,
        )
        spoken = []
        for segment in segments:
            progress(f"Chapter {i + 1} · {int(100 * segment.end / info.duration)}%")
            for word in segment.words or []:
                for token in WORD.findall(word.word):
                    spoken.append((token, word.start, word.end))
        lines = [r[side] for r in chapter["rows"]]
        times = pointers(lines, spoken)
        count = sum(len(WORD.findall(t)) for t in lines)
        if not times or len(times) < 0.25 * count:
            raise ValueError(
                f"Too few matching words in chapter {i + 1}. Check the edition and language."
            )
        chapter.setdefault("timings", {})[lang] = times
        chapter.setdefault("timingSource", {})[lang] = "Whisper"
    return book
