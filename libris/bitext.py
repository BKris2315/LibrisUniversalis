"""Match two editions sentence by sentence, whatever their paragraphs look like.

Publishers break paragraphs and mark dialogue differently. Only the sentences and
their order are comparable, so paragraphs play no part in the matching. They come
back at the end, when the rows follow the paragraphs of the first edition.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from itertools import groupby

import numpy as np

# A sentence ends at its punctuation and any closing quotes. The next one starts
# after a space, except in Chinese and Japanese.
SENTENCE = re.compile(
    r"(?<=[.!?…।؟])[\"'”’»›)\]]*\s+(?=[^a-zà-öø-ÿ])|(?<=[。！？])[」』”’）]*(?=[^」』”’）])"
)
WORD = re.compile(r"[^\W\d_][^\W_]{2,}|\d+")
LONGEST = 600

# How many sentences on each side may form one match.
GROUPS = ((1, 1), (1, 2), (2, 1), (1, 3), (3, 1), (2, 2), (1, 4), (4, 1))
MERGE = 0.04  # Cost of each further sentence in a match.
UNKNOWN = 0.3  # Distance if a sentence has nothing to compare except its length.
WINDOW = 600  # Sentences matched at once.
BORDER = 20  # Skipped sentences that two chapters starting together make up for.
MARGIN = 80  # How far a match may be from the outline, in sentences.

# Sentence ranges that belong together: start and end on each side.
Link = tuple[int, int, int, int]
Borders = tuple[dict[int, int], dict[int, int]]


@dataclass(frozen=True)
class Sentence:
    """A sentence and the number of its paragraph."""

    text: str
    paragraph: int


def split(paragraphs: Iterable[str]) -> list[Sentence]:
    """Cut paragraphs into sentences without losing any text."""
    result = []
    for number, paragraph in enumerate(paragraphs):
        start = 0
        ends = [m.end() for m in SENTENCE.finditer(paragraph)] + [len(paragraph)]
        for end in ends:
            while end - start > LONGEST:
                cut = paragraph.rfind(" ", start + LONGEST // 2, start + LONGEST) + 1
                cut = cut or start + LONGEST
                result.append(Sentence(paragraph[start:cut], number))
                start = cut
            if paragraph[start:end].strip():
                result.append(Sentence(paragraph[start:end], number))
                start = end
    return result


def unit(x: np.ndarray) -> np.ndarray:
    """Scale each row to length one."""
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1e-8)


def name_vectors(left: Sequence[str], right: Sequence[str]) -> list[np.ndarray]:
    """Describe sentences by the names and numbers found in both editions.

    This works without a language model. Names mostly survive translation, apart
    from endings, so a word counts if it starts with a name from the other side.
    """

    def names(texts: Sequence[str]) -> Counter[str]:
        # The first word of a sentence is capitalized anyway.
        return Counter(
            w.casefold()
            for text in texts
            for w in WORD.findall(text)[1:]
            if w[0].isupper() or w[0].isdigit()
        )

    a, b = names(left), names(right)
    starts = Counter(w[:n] for w in b for n in range(3, len(w) + 1))
    shared = [w for w, _ in a.most_common(4000) if w in starts][:400]
    index = {w: i for i, w in enumerate(shared)}
    sides = []
    for texts in (left, right):
        x = np.zeros((len(texts), len(shared) + 1), dtype=np.float32)
        for i, text in enumerate(texts):
            for w in WORD.findall(text):
                if not (w[0].isupper() or w[0].isdigit()):
                    continue
                w = w.casefold()
                for n in range(len(w), 0 if w[0].isdigit() else 2, -1):
                    if w[:n] in index:
                        x[i, index[w[:n]]] = 1
                        break
        sides.append(x)
    seen = sum(x.sum(0) for x in sides)
    return [x / np.sqrt(np.maximum(seen, 1)) for x in sides]


def sums(x: np.ndarray, n: int) -> np.ndarray:
    """Add up every run of ``n`` neighbouring rows."""
    total = np.concatenate([np.zeros((1, *x.shape[1:]), x.dtype), np.cumsum(x, 0)])
    return total[n:] - total[:-n]


def link(
    vectors: Sequence[np.ndarray],
    lengths: Sequence[np.ndarray],
    ratio: float,
    trust_length: float,
    skip: float,
    corridor: tuple[np.ndarray, np.ndarray] | None = None,
    end: int | None = None,
    borders: Borders = ({}, {}),
) -> list[Link]:
    """Find the cheapest way to walk through both texts in order.

    Args:
        vectors: One row per sentence for each side.
        lengths: Characters per sentence for each side.
        ratio: Usual length of the second text relative to the first.
        trust_length: Weight of the length compared with the vectors.
        skip: Cost of leaving one sentence without a counterpart.
        corridor: First and last place on the right for each sentence on the left.
        end: First place on the right where the walk may stop. None means that it
            covers the whole text.
        borders: Places on each side where a chapter starts, with its length.
    """
    rows, columns = (len(x) for x in lengths)
    costs = {}
    for m, n in GROUPS:
        if m > rows or n > columns:
            continue
        a, b = sums(vectors[0], m), sums(vectors[1], n)
        distance = 1 - unit(a) @ unit(b).T
        distance[~a.any(1)] = UNKNOWN
        distance[:, ~b.any(1)] = UNKNOWN
        x, y = sums(lengths[0], m) * ratio, sums(lengths[1], n)
        gap = np.abs(np.log((x[:, None] + 12) / (y[None, :] + 12)))
        costs[m, n] = (m + n) / 2 * (distance + trust_length * gap) + MERGE * (
            m + n - 2
        )
        if corridor:
            place = np.arange(len(b))
            low, high = (side[: len(a), None] for side in corridor)
            costs[m, n][(place < low) | (place > high)] = np.inf
    best = np.full((rows + 1, columns + 1), np.inf)
    # Group number per cell, -1 to skip on the left and -2 on the right.
    step = np.full((rows + 1, columns + 1), -2, dtype=np.int8)
    offsets = skip * np.arange(columns + 1)
    best[0] = offsets
    starts = np.array(list(borders[1]), dtype=int)
    sizes = np.array(list(borders[1].values()), dtype=float)

    def bonus(size: int) -> np.ndarray:
        # Short chapters are weak evidence. They would attract any other one.
        return skip * np.minimum(BORDER, np.minimum(size, sizes) / 4)

    def spread(costs: np.ndarray, choice: np.ndarray) -> np.ndarray:
        # Skips on the right stay within this row. A running minimum covers them.
        level = np.minimum.accumulate(costs - offsets)
        skipped = level < costs - offsets
        choice[skipped] = -2
        return np.where(skipped, level + offsets, costs)

    if 0 in borders[0]:
        best[0, starts] -= bonus(borders[0][0])
        best[0] = spread(best[0], step[0])
    for i in range(1, rows + 1):
        current = best[i - 1] + skip
        choice = np.full(columns + 1, -1, dtype=np.int8)
        for k, (m, n) in enumerate(GROUPS):
            if m > i or (m, n) not in costs:
                continue
            candidate = best[i - m, :-n] + costs[m, n][i - m]
            better = candidate < current[n:]
            current[n:][better] = candidate[better]
            choice[n:][better] = k
        best[i] = spread(current, choice)
        if i in borders[0]:
            best[i, starts] -= bonus(borders[0][i])
            best[i] = spread(best[i], choice)
        step[i] = choice
    links = []
    i, j = rows, columns
    if end is not None:
        end = min(max(end, 0), columns)
        j = end + int(best[rows, end:].argmin())
    while i or j:
        kind = int(step[i, j]) if i else -2
        m, n = (1, 0) if kind == -1 else (0, 1) if kind == -2 else GROUPS[kind]
        links.append((i - m, i, j - n, j))
        i, j = i - m, j - n
    return links[::-1]


def outline(
    vectors: Sequence[np.ndarray], lengths: Sequence[np.ndarray], ratio: float
) -> tuple[list[int], list[int]]:
    """Find roughly which places correspond, by comparing blocks of sentences.

    This sees both texts as a whole, so a long preface or glossary in only one
    edition does not shift everything after it.
    """
    size = max(16, max(map(len, lengths)) // 1500)
    blocks, sizes = [], []
    for v, n in zip(vectors, lengths):
        starts = np.arange(0, len(n), size)
        block = unit(np.add.reduceat(v, starts))
        # All parts of a novel resemble each other. Compare what sets them apart.
        blocks.append(block - block.mean(0))
        sizes.append(np.add.reduceat(n, starts))
    points = [(0, 0)]
    for _, i, _, j in link(blocks, sizes, ratio, 0.1, 0.42):
        points.append((min(i * size, len(lengths[0])), min(j * size, len(lengths[1]))))
    return [p[0] for p in points], [p[1] for p in points]


def match(
    left: Sequence[Sentence],
    right: Sequence[Sentence],
    embed: Callable[[list[str]], np.ndarray] | None = None,
    progress: Callable[[float], object] = lambda share: None,
    borders: Borders = ({}, {}),
) -> list[Link]:
    """Match two texts of any length.

    Args:
        left: Sentences of the first edition.
        right: Sentences of the second edition.
        embed: Turns texts into vectors that are close for similar meanings.
        progress: Receives the finished share.
        borders: Sentences on each side that start a chapter, with the number of
            sentences in it. Chapters tend to start together, but need not.
    """
    texts = [[s.text for s in side] for side in (left, right)]
    lengths = [np.array([len(t) for t in side], dtype=np.float32) for side in texts]
    if embed:
        total = len(left) + len(right)
        vectors = []
        for side in texts:
            parts = []
            for start in range(0, len(side), 480):
                progress((sum(map(len, vectors)) + start) / total)
                parts.append(embed(side[start : start + 480]))
            vectors.append(np.vstack(parts))
        # Longer sentences say more about the meaning of a group.
        vectors = [
            v * np.sqrt(n)[:, None].astype(np.float32) for v, n in zip(vectors, lengths)
        ]
    else:
        vectors = name_vectors(texts[0], texts[1])
    ratio = float(lengths[1].sum() / max(1, lengths[0].sum()))
    trust, skip = (0.1, 0.4) if embed else (0.4, 0.6)
    corridor = None
    if max(len(left), len(right)) > WINDOW:
        path = outline(vectors, lengths, ratio)
        places = np.arange(len(left) + 1)
        corridor = [
            np.interp(places + shift, *path).astype(int) + shift
            for shift in (-MARGIN, MARGIN)
        ]
    result: list[Link] = []
    i = j = 0
    while i < len(left) or j < len(right):
        a, b = len(left), len(right)
        limits = end = None
        if corridor:
            if i + WINDOW < a:
                a = i + WINDOW
                # The text goes on, so let the match itself decide where to stop.
                end = int(corridor[0][a]) - j
                b = min(b, max(j, int(corridor[1][a])))
            limits = (corridor[0][i:a] - j, corridor[1][i:a] - j)
        found = link(
            [vectors[0][i:a], vectors[1][j:b]],
            [lengths[0][i:a], lengths[1][j:b]],
            ratio,
            trust,
            skip,
            limits,
            end,
            (
                {k - i: n for k, n in borders[0].items() if i <= k <= a},
                {k - j: n for k, n in borders[1].items() if j <= k <= b},
            ),
        )
        if a < len(left):
            # The end of a window is cut off at an arbitrary place.
            found = [x for x in found if x[1] <= WINDOW * 2 // 3]
        result.extend((p + i, q + i, r + j, s + j) for p, q, r, s in found)
        i, j = result[-1][1], result[-1][3]
    return reunite(result, lengths, ratio)


def reunite(
    links: Sequence[Link], lengths: Sequence[np.ndarray], ratio: float
) -> list[Link]:
    """Match lone sentences that face each other between two matches.

    A free translation can look unrelated, but nothing else fits into its place.
    """
    result: list[Link] = []
    for whole, group in groupby(links, lambda x: x[1] > x[0] and x[3] > x[2]):
        parts = list(group)
        a, b, c, d = parts[0][0], parts[-1][1], parts[0][2], parts[-1][3]
        if not whole and 0 < b - a <= 2 and 0 < d - c <= 2:
            x, y = lengths[0][a:b].sum() * ratio, lengths[1][c:d].sum()
            if max(x, y) < 2 * min(x, y):
                parts = [(a, b, c, d)]
        result.extend(parts)
    return result


def join(sentences: Sequence[Sentence]) -> str:
    """Restore running text with a blank line between paragraphs."""
    text = ""
    for n, s in enumerate(sentences):
        if n and s.paragraph != sentences[n - 1].paragraph:
            text = text.rstrip() + "\n\n"
        text += s.text
    return text.strip()


def rows(
    links: Sequence[Link], left: Sequence[Sentence], right: Sequence[Sentence]
) -> list[Link]:
    """Group matches by the paragraphs of the first edition.

    Text without a counterpart stays with its own paragraph, or forms a row by
    itself.
    """
    blocks: list[Link] = []
    for a, b, c, d in links:
        if blocks:
            i, j, k, m = blocks[-1]
            if b > a:
                same = j > i and left[a].paragraph == left[j - 1].paragraph
            else:
                same = m > k and right[c].paragraph == right[m - 1].paragraph
            if same:
                blocks[-1] = (i, b, k, d)
                continue
        blocks.append((a, b, c, d))
    return blocks
