"""A database of words that share a meaning, whatever their language.

Two kinds of evidence are kept apart. Wiktionary lists translations for each sense
of a word, so its rows are meanings, and words in one row translate each other in
any direction. Ordinary dictionaries only link two words without saying which sense
they mean. Merging words along such links would put "house", "theatre" and "war"
into one row, so links stay links. Where nothing else is known, a chain of two links
through a third language serves as a guess.

The database only grows. Adding a source again stores a new version of it, and
lookups see the newest version of each source.
"""

from __future__ import annotations

import json
import lzma
import sqlite3
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from pathlib import Path

# The table that tools/meanings.py builds. A new edition needs a new name, and
# replaces every earlier one with the same beginning.
EDITIONS = "wiktionary-"
TABLE = EDITIONS + "2026-10-30"
FILE = Path(__file__).parent / "data" / "meanings.jsonl.xz"
LANGS = ("en", "de", "es", "hu")

# Marks a translation that was only guessed through a third language.
GUESS = "≈ "
MOST = 8  # Translations kept per word.
GUESSES = 3

TABLES = f"""
CREATE TABLE IF NOT EXISTS source (id INTEGER PRIMARY KEY, name TEXT);
CREATE VIEW IF NOT EXISTS newest AS SELECT max(id) AS id FROM source
    GROUP BY CASE WHEN name LIKE '{EDITIONS}%' THEN '{EDITIONS}' ELSE name END;
CREATE TABLE IF NOT EXISTS word (
    id INTEGER PRIMARY KEY, lang TEXT, text TEXT, UNIQUE (lang, text));
CREATE TABLE IF NOT EXISTS meaning (
    id INTEGER PRIMARY KEY, source INTEGER, gloss TEXT);
CREATE TABLE IF NOT EXISTS sense (
    meaning INTEGER, word INTEGER, place INTEGER, PRIMARY KEY (meaning, word)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS sense_word ON sense (word, meaning, place);
CREATE TABLE IF NOT EXISTS link (
    word INTEGER, other INTEGER, source INTEGER, place INTEGER,
    PRIMARY KEY (word, other, source)
) WITHOUT ROWID;
"""

Scores = dict[str, dict[str, float]]


def shipped() -> Iterator[tuple[str, dict[str, list[str]]]]:
    """Return the meanings that come with Libris, as ``add_meanings`` takes them."""
    with lzma.open(FILE, "rt", encoding="utf-8") as lines:
        for line in lines:
            gloss, words = json.loads(line)
            yield gloss, words


def clean(text: str) -> str:
    """Return a word with plain spaces and composed accents."""
    return unicodedata.normalize("NFC", " ".join(text.split()))


def scores() -> Scores:
    """Return an empty table of translations and their scores by word."""
    return defaultdict(lambda: defaultdict(float))


class Meanings:
    """Words, the meanings they share and the links between them."""

    def __init__(self, path: Path | str) -> None:
        """Open the database, creating it if needed."""
        self.db = sqlite3.connect(path)
        self.db.executescript(TABLES)
        self.ids: dict[tuple[str, str], int] = {}

    def close(self) -> None:
        """Close the database."""
        self.db.close()

    def sources(self) -> list[str]:
        """Return the names of the sources added so far."""
        return [x for (x,) in self.db.execute("SELECT DISTINCT name FROM source")]

    def _source(self, name: str) -> int:
        """Register a new version of a source."""
        row = self.db.execute("INSERT INTO source (name) VALUES (?)", (name,))
        return int(row.lastrowid or 0)

    def _word(self, lang: str, text: str) -> int:
        """Return the number of a word, adding it if it is new."""
        key = lang, clean(text)
        if key not in self.ids:
            self.db.execute(
                "INSERT OR IGNORE INTO word (lang, text) VALUES (?, ?)", key
            )
            self.ids[key] = self.db.execute(
                "SELECT id FROM word WHERE lang = ? AND text = ?", key
            ).fetchone()[0]
        return self.ids[key]

    def add_meanings(
        self, name: str, rows: Iterable[tuple[str, Mapping[str, Sequence[str]]]]
    ) -> None:
        """Add a source that separates meanings.

        Args:
            name: Name of the source. These rows replace its earlier ones.
            rows: A description of each meaning and its words by language, the most
                usual first.
        """
        with self.db:
            source = self._source(name)
            for gloss, words in rows:
                meaning = self.db.execute(
                    "INSERT INTO meaning (source, gloss) VALUES (?, ?)", (source, gloss)
                ).lastrowid
                self.db.executemany(
                    "INSERT OR IGNORE INTO sense VALUES (?, ?, ?)",
                    [
                        (meaning, self._word(lang, text), place)
                        for lang, texts in words.items()
                        for place, text in enumerate(texts)
                    ],
                )

    def add_links(
        self, name: str, lang: str, other: str, words: Mapping[str, Sequence[str]]
    ) -> None:
        """Add an ordinary dictionary from one language to another.

        Args:
            name: Name of the source. These links replace its earlier ones.
            lang: Language of the headwords.
            other: Language of the translations.
            words: Translations by headword, the most usual first.
        """
        with self.db:
            source = self._source(name)
            self.db.executemany(
                "INSERT OR IGNORE INTO link VALUES (?, ?, ?, ?)",
                [
                    (self._word(lang, head), self._word(other, text), source, place)
                    for head, texts in words.items()
                    for place, text in enumerate(texts)
                ],
            )

    def known(self, lang: str, target: str) -> Scores:
        """Score the translations that some source states outright."""
        found = scores()
        for head, text, place, other in self.db.execute(
            "SELECT a.text, b.text, x.place, y.place FROM word a"
            " JOIN sense x ON x.word = a.id"
            " JOIN meaning m ON m.id = x.meaning AND m.source IN newest"
            " JOIN sense y ON y.meaning = x.meaning"
            " JOIN word b ON b.id = y.word AND b.lang = ?"
            " WHERE a.lang = ?",
            (target, lang),
        ):
            found[head.lower()][text] += 1 / (1 + place) / (1 + other)
        for one, two in (("word", "other"), ("other", "word")):
            for head, text, place in self.db.execute(
                f"SELECT a.text, b.text, place FROM link"
                f" JOIN word a ON a.id = {one} AND a.lang = ?"
                f" JOIN word b ON b.id = {two} AND b.lang = ?"
                " WHERE source IN newest",
                (lang, target),
            ):
                if lang == "en":
                    head = head.removeprefix("to ")
                found[head.lower()][text] += 1 / (1 + place)
        return found

    def guessed(self, lang: str, target: str, bridge: str) -> Scores:
        """Score the translations reached through a third language."""
        found = scores()
        onward = self.known(bridge, target)
        # An ambiguous word in the middle says little about each of its meanings.
        weight = {word: sum(texts.values()) ** 0.5 for word, texts in onward.items()}
        for head, middles in self.known(lang, bridge).items():
            for middle, score in middles.items():
                key = middle.lower().removeprefix("to ")
                for text, further in onward.get(key, {}).items():
                    found[head][text] += score * further / weight[key]
        return found

    def dictionary(
        self, lang: str, target: str, bridges: Sequence[str] = ("en", "de", "es")
    ) -> dict[str, list[str]]:
        """Return the translations of every word, the most likely first.

        Words that no source translates get guesses, marked with ``GUESS``.
        """

        def best(texts: Mapping[str, float], count: int) -> list[str]:
            return sorted(texts, key=lambda text: -texts[text])[:count]

        words = {w: best(t, MOST) for w, t in self.known(lang, target).items()}
        guesses = scores()
        for bridge in bridges:
            if bridge in (lang, target):
                continue
            for word, texts in self.guessed(lang, target, bridge).items():
                if word not in words:
                    for text, score in texts.items():
                        guesses[word][text] += score
        for word, texts in guesses.items():
            words[word] = [GUESS + text for text in best(texts, GUESSES)]
        return words
