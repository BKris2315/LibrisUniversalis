"""Judge and mend what a speech model has said.

Speech models now and then pause inside a phrase, say a syllable twice or skip
words. This file also runs under the Book2Speech Python interpreter.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import TYPE_CHECKING, NamedTuple

if TYPE_CHECKING:
    import numpy as np

if __package__:
    from .timed_speech import WORD, pauses, share_words
else:
    from timed_speech import WORD, pauses, share_words

# Speakers part their phrases for up to this many seconds without a comma.
BREATH = 0.3
# What remains of a longer pause after mending.
REST = 0.14
# Takes with fewer flaws than this are kept. See ``flaws``.
GOOD = 0.5
SENTENCE = re.compile(r"""(?P<mark>[.!?…]+)["'”’“»«)\]]*(?=\s)""")
# Words that end in a period without ending the sentence. live.js has the same.
SHORT = re.compile(
    r"[^\W\d_]|\d+|dr|prof|ifj|özv|id|pl|kb|ún|vö|ill|sz|mr|mrs|ms|st|jr|sr|sra|mme|vol",
    re.IGNORECASE,
)


def spoken_length(text: str) -> float:
    """Estimate how many seconds a text takes to say.

    Chinese, Japanese and Korean characters take longer than letters.
    """
    letters = sum(3 if c >= "\u2e80" else 1 for c in text if not c.isspace())
    return letters / 12


def stops(text: str) -> int:
    """Count the places between words where punctuation asks for a pause."""
    words = list(WORD.finditer(text))
    between = (
        text[a.end() : b.start()].strip(" \n-") for a, b in zip(words, words[1:])
    )
    return sum(map(bool, between))


class Pace(NamedTuple):
    """How a narrator speaks in a recording."""

    total: float  # Seconds for each second of ``spoken_length``, with pauses.
    voiced: float  # The same without pauses.
    pause: float  # Seconds of silence at a punctuation mark.

    def speed(self, text: str) -> float:
        """Return the factor that makes up for a recording with other pauses.

        OmniVoice fixes the length of a passage beforehand, from its letters and
        the overall pace of the recording. If the recording pauses more often
        than the text does, time is left over, and the model fills it with
        pauses in the wrong places.
        """
        usual = spoken_length(text)
        if not usual:
            return 1.0
        wanted = usual * self.voiced + stops(text) * self.pause
        return min(1.5, max(0.9, usual * self.total / wanted))


def pace(text: str, samples: np.ndarray, rate: int) -> Pace:
    """Measure the pace of a recording whose words are known."""
    (_, begin), *gaps, (finish, _) = pauses(samples, rate)
    silent = sum(b - a for a, b in gaps)
    usual = spoken_length(text) or 1.0
    # OmniVoice leaves a little silence at both ends of a recording.
    whole = min(len(samples) / rate, finish - begin + 0.2)
    voiced = max(finish - begin - silent, 0.1)
    count = stops(text)
    pause = min(0.6, max(0.2, silent / count)) if count else 0.3
    return Pace(whole / usual, voiced / usual, pause)


def stray_pauses(
    text: str, samples: np.ndarray, rate: int
) -> list[tuple[float, float]]:
    """Find long pauses that no punctuation mark explains, in seconds."""
    marks = share_words(text, samples, rate)
    parted = [(a[2], b[1]) for a, b in zip(marks, marks[1:]) if b[1] > a[2]]
    return [
        (start, end)
        for start, end in pauses(samples, rate)[1:-1]
        if end - start > BREATH
        and not any(a <= start + 0.02 and b >= end - 0.02 for a, b in parted)
    ]


def trim_start(samples: np.ndarray, rate: int) -> np.ndarray:
    """Drop a faint click before the first word, with the silence after it.

    OmniVoice starts about every fourth passage with one, and then waits for up
    to a second.
    """
    import numpy as np

    (_, begin), *gaps, _ = pauses(samples, rate)
    if gaps and gaps[0][0] - begin < 0.1 and gaps[0][1] - gaps[0][0] > 0.15:
        click = samples[int(begin * rate) : int(gaps[0][0] * rate) + 1]
        if np.abs(click).max() < 0.3 * np.abs(samples).max():
            return samples[int((gaps[0][1] - 0.1) * rate) :]
    return samples


def mend(samples: np.ndarray, rate: int, gaps: list[tuple[float, float]]) -> np.ndarray:
    """Shorten pauses to a length that listeners do not notice."""
    import numpy as np

    kept, last = [], 0
    for start, end in gaps:
        kept.append(samples[last : int((start + REST / 2) * rate)])
        last = int((end - REST / 2) * rate)
    return np.concatenate([*kept, samples[last:]])


def letters(text: str) -> str:
    """Return only the letters of a text, for comparing it by sound."""
    return "".join(c for c in text.casefold() if c.isalpha())


def compare(text: str, heard: str) -> tuple[int, float]:
    """Compare a text with what a speech recognizer heard.

    Returns:
        How many syllables or words were said twice, and the share of the text
        that was not heard as written, from 0 to 1.
    """
    wanted, heard = letters(text), letters(heard)
    if not wanted:
        return 0, 0.0
    matcher = SequenceMatcher(None, wanted, heard, autojunk=False)
    repeats = 0
    for tag, _, _, a, b in matcher.get_opcodes():
        if tag == "insert" and b - a > 1:
            extra = heard[a:b]
            repeats += any(
                SequenceMatcher(None, extra, near, autojunk=False).ratio() > 0.6
                for near in (heard[b : b + len(extra)], heard[max(0, 2 * a - b) : a])
            )
    return repeats, 1 - matcher.ratio()


def unlikely(text: str, seconds: float) -> float:
    """Rate a length that a text can hardly have. Zero is fine."""
    usual = spoken_length(text)
    # A single word may take a second, but it need not.
    long = seconds / max(1.0, usual)
    short = usual / max(seconds, 0.01)
    return 0.0 if max(long, short) < 2 else max(long, short)


def flaws(text: str, seconds: float, silent: float, heard: str | None) -> float:
    """Rate a take. Zero is flawless and ``GOOD`` is still acceptable.

    Args:
        text: The passage.
        seconds: The length of the take.
        silent: The length of its stray pauses together.
        heard: What a speech recognizer heard. None if there is none.
    """
    score = unlikely(text, seconds) + silent / 2
    if heard is not None:
        repeats, missed = compare(text, heard)
        score += repeats + 4 * max(0.0, missed - 0.1)
    return score


def sentences(text: str) -> list[str]:
    """Split a passage after its sentences. Joined together they are the passage."""
    parts, start = [], 0
    for end in SENTENCE.finditer(text):
        following = WORD.search(text, end.end())
        before = WORD.findall(text, start, end.start())
        if following and following.group()[0].islower():
            continue
        if end["mark"] == "." and before and SHORT.fullmatch(before[-1]):
            continue
        parts.append(text[start : end.end()])
        start = end.end()
    return [part for part in (*parts, text[start:]) if part.strip()]
