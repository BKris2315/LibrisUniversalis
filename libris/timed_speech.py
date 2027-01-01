"""Speech with word times.

This file runs under the Book2Speech Python interpreter, so it imports nothing
from the rest of Libris.
"""

from __future__ import annotations

import json
import re
import sys
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import closing
from difflib import SequenceMatcher
from itertools import accumulate
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import numpy as np

RATE = 24000
# Kokoro reports phoneme durations in frames of 600 samples.
FRAMES_PER_SECOND = 40

# Python's \w leaves out combining marks, which carry the vowels in Hindi. The
# reader counts them as part of a word, and both sides must count alike.
MARKS = "".join(
    chr(c) for c in range(0x300, 0x10000) if unicodedata.category(chr(c))[0] == "M"
)
WORD = re.compile(rf"(?:[^\W_]|[{MARKS}])+(?:['’](?:[^\W_]|[{MARKS}])+)*")
CLAUSE = re.compile(r"[.,!?;:…，。！？；：、।]+")

Mark = tuple[str, float, float]


def pointers(lines: Sequence[str], spoken: Sequence[Mark]) -> list[list[float]]:
    """Match spoken words to the text.

    Returns:
        ``[start, line, word, end]`` for every word found in both.
    """
    expected = [
        (word.casefold(), i, j)
        for i, line in enumerate(lines)
        for j, word in enumerate(WORD.findall(line))
    ]
    matcher = SequenceMatcher(
        None,
        [w for w, _, _ in expected],
        [w.casefold() for w, _, _ in spoken],
        autojunk=False,
    )
    times = []
    for a, b, n in matcher.get_matching_blocks():
        for k in range(n):
            _, i, j = expected[a + k]
            _, start, end = spoken[b + k]
            times.append([round(start, 3), i, j, round(end, 3)])
    return times


def pieces(text: str, code: str) -> list[str]:
    """Split text so that no piece exceeds Kokoro's 510-phoneme limit.

    Kokoro splits English itself. In other languages it cuts off the excess,
    and one Chinese or Japanese character takes several phonemes.
    """
    lines = [line.strip() for line in re.split(r"\n+", text) if line.strip()]
    if code in "ab":
        return lines
    limit = 90 if code in "jz" else 350
    result = []
    for rest in lines:
        while len(rest) > limit:
            window = rest[:limit]
            cut = max((m.end() for m in CLAUSE.finditer(window)), default=0)
            cut = cut or window.rfind(" ") + 1 or limit
            result.append(rest[:cut].strip())
            rest = rest[cut:].strip()
        if rest:
            result.append(rest)
    return result


def _clauses(text: str) -> Iterator[tuple[int, str]]:
    """Yield the offset and text of each stretch between punctuation marks."""
    start = 0
    for match in CLAUSE.finditer(text):
        yield start, text[start : match.start()]
        start = match.end()
    yield start, text[start:]


def estimate_words(text: str, phonemes: str, durations: Sequence[float]) -> list[Mark]:
    """Derive word times from phoneme durations.

    Kokoro only returns word tokens for English. Elsewhere the spaces between
    phoneme groups usually mark the words. Where the counts differ, as with
    numbers, contractions or Chinese, words share their clause by length.

    Args:
        text: The spoken text.
        phonemes: The phonemes the model received, one character each.
        durations: Frames per phoneme, with one extra entry at both ends.
    """
    if len(durations) != len(phonemes) + 2:
        return []
    times = [t / FRAMES_PER_SECOND for t in accumulate(durations)]
    written = [words for _, part in _clauses(text) if (words := WORD.findall(part))]
    sounded = [
        groups
        for offset, part in _clauses(phonemes)
        if (
            groups := [
                (offset + m.start(), offset + m.end())
                for m in re.finditer(r"\S+", part)
                if any(ch.isalpha() for ch in m.group())
            ]
        )
    ]
    if len(written) != len(sounded):
        written = [[word for words in written for word in words]]
        sounded = [[group for groups in sounded for group in groups]]
    marks: list[Mark] = []
    for words, groups in zip(written, sounded):
        if not words or not groups:
            continue
        if len(words) == len(groups):
            spans = groups
        else:
            voiced = [i for a, b in groups for i in range(a, b)]
            edges = [0, *accumulate(map(len, words))]
            scale = len(voiced) / edges[-1]
            spans = []
            for a, b in zip(edges, edges[1:]):
                first = min(int(a * scale), len(voiced) - 1)
                last = max(first, min(int(b * scale), len(voiced)) - 1)
                spans.append((voiced[first], voiced[last] + 1))
        # times[i] is where phoneme i starts, since entry 0 is the lead-in.
        marks.extend((word, times[a], times[b]) for word, (a, b) in zip(words, spans))
    return marks


def pauses(samples: np.ndarray, rate: int) -> list[tuple[float, float]]:
    """Find the silent stretches of a recording in seconds.

    The first and last always reach the ends of the recording, and may be empty.
    """
    import numpy as np

    step = rate // 100
    count = max(1, len(samples) // step)
    blocks = np.resize(samples[: count * step], (count, step))
    level = np.sqrt((blocks.astype(np.float64) ** 2).mean(axis=1))
    loud = np.flatnonzero(level > level.max() * 0.03)
    total = len(samples) / rate
    if not loud.size:
        return [(0.0, total), (total, total)]
    gaps = [
        (float(a + 1) / 100, float(b) / 100)
        for a, b in zip(loud, loud[1:])
        if b - a > 12  # Shorter silences belong to consonants such as k and t.
    ]
    return [(0.0, float(loud[0]) / 100), *gaps, (float(loud[-1] + 1) / 100, total)]


def share_words(text: str, samples: np.ndarray, rate: int) -> list[Mark]:
    """Estimate word times for an engine that reports none.

    Punctuation marks are assigned to the pauses that suit them best. The words
    between two of those pauses share the speech there by length.
    """
    words = list(WORD.finditer(text))
    if not words:
        return []
    # Digits stand for whole words, so they take longer than letters.
    sizes = [1 + sum(5 if c.isdigit() else 1 for c in w.group()) for w in words]
    edges = [0, *accumulate(sizes)]
    (_, begin), *gaps, (finish, _) = pauses(samples, rate)

    def voiced(start: float, end: float) -> float:
        silent = sum(max(0.0, min(end, b) - max(start, a)) for a, b in gaps)
        return end - start - silent

    pace = max(voiced(begin, finish), 0.01) / edges[-1]
    # Each stop is a word count with the pause that may follow that many words.
    stops = [(0, 0.0, begin)]
    for i, (word, after) in enumerate(zip(words, words[1:]), 1):
        if text[word.end() : after.start()].strip():
            stops.extend((i, start, end) for start, end in gaps)
    stops.append((len(words), finish, finish))
    # Find the cheapest path from the first stop to the last. A pause used is
    # rewarded, and speech that is too long or too short for its words costs.
    best: list[tuple[float, int] | None] = [(0.0, 0)]
    for j, (count, start, _) in enumerate(stops[1:], 1):
        options = []
        for i in range(j):
            known = best[i]
            done, _, end = stops[i]
            if (
                known
                and done < count
                and (end < start or (i == 0 and count == len(words)))
            ):
                wanted = (edges[count] - edges[done]) * pace
                miss = voiced(end, start) - wanted
                options.append((known[0] + miss * miss / wanted - 0.15, i))
        best.append(min(options, default=None))
    path = [len(stops) - 1]
    while path[-1]:
        step = best[path[-1]]
        assert step is not None
        path.append(step[1])
    path.reverse()
    marks: list[Mark] = []
    for i, j in zip(path, path[1:]):
        (done, _, start), (count, end, _) = stops[i], stops[j]
        scale = (end - start) / (edges[count] - edges[done])
        for n in range(done, count):
            a, b = (start + (edges[k] - edges[done]) * scale for k in (n, n + 1))
            marks.append((words[n].group(), a, b))
    return marks


def token_words(tokens: Iterable[Any]) -> Iterator[Mark]:
    """Yield word times from Kokoro's English tokens."""
    for token in tokens:
        if token.start_ts is None or token.end_ts is None:
            continue
        for word in WORD.findall(token.text):
            yield word, token.start_ts, token.end_ts


def speech(
    pipeline: Any, text: str, voice: str, speed: float = 1
) -> tuple[np.ndarray, list[Mark]]:
    """Synthesize text with a Kokoro pipeline.

    Returns:
        Samples at 24 kHz and the time of each word in seconds. Text without
        anything to pronounce becomes a short silence, so playback continues.
    """
    import numpy as np

    samples: list[np.ndarray] = []
    marks: list[Mark] = []
    frames = 0
    for result in pipeline(pieces(text, pipeline.lang_code), voice=voice, speed=speed):
        if result.audio is None:
            continue
        if result.tokens:
            words = list(token_words(result.tokens))
        elif result.pred_dur is not None:
            # The model skips phonemes missing from its vocabulary.
            known = "".join(p for p in result.phonemes if p in pipeline.model.vocab)
            words = estimate_words(result.graphemes, known, result.pred_dur.tolist())
        else:
            words = []
        offset = frames / RATE
        marks.extend((w, offset + start, offset + end) for w, start, end in words)
        data = np.asarray(result.audio, dtype=np.float32).reshape(-1)
        samples.append(data)
        frames += data.size
    if not frames:
        return np.zeros(RATE // 5, dtype=np.float32), []
    return np.concatenate(samples), marks


def split(lines: Sequence[str], size: int) -> list[str]:
    """Return the passages of a chapter, with about ``size`` characters each."""
    from src.chaptering import split_for_tts

    return split_for_tts(" ".join(lines), size, flexible=True)


def render(
    lines: Sequence[str],
    target: Path,
    passages: Iterator[tuple[np.ndarray, int, list[Mark]]],
    count: int,
    report: Callable[[str], object],
) -> None:
    """Write one chapter recording and a JSON file with its word times.

    Args:
        lines: The paragraphs or sentences of the chapter.
        target: The audio file. The word times go beside it.
        passages: The samples, sampling rate and word times of each passage. Those
            of the next chapter may follow.
        count: How many passages the chapter has.
        report: Receives a message before each passage.
    """
    from src.audio import ChapterWriter

    spoken: list[Mark] = []
    with closing(ChapterWriter()) as writer:
        for i in range(1, count + 1):
            report(f"chunk {i} of {count}")
            data, rate, marks = next(passages)
            start, end = writer.append(data, rate)
            spoken.extend(
                (w, start + s, min(end, start + e))
                for w, s, e in marks
                if start + s < end
            )
        times = pointers(lines, spoken)
        temp = target.with_name("pending" + target.suffix)
        writer.export(temp)
        target.with_suffix(".json").write_text(json.dumps(times), encoding="utf-8")
        temp.replace(target)


def main(source: str, target: str, voice: str, code: str) -> None:
    """Record a chapter with Kokoro."""
    import torch
    from src.tts_engines import KokoroEngine

    torch.set_num_threads(min(4, torch.get_num_threads()))
    engine = KokoroEngine(voice=voice, lang_code=code)

    def say(text: str) -> tuple[np.ndarray, int, list[Mark]]:
        data, marks = speech(engine.pipeline, text, engine.voice, engine.speed)
        return data, RATE, marks

    lines = json.loads(Path(source).read_bytes())
    texts = split(lines, 450)
    render(
        lines,
        Path(target),
        map(say, texts),
        len(texts),
        lambda text: print(text, flush=True),
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
