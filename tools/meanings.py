"""Build the table of word meanings that ships with Libris.

The English, German and Spanish editions of Wiktionary list translations for each
sense of a word. Every such sense becomes one row with its words by language.
Kaikki publishes the editions as JSON. This reads about 950 MB from its server and
takes a few minutes:

    python -m tools.meanings
"""

from __future__ import annotations

import gzip
import json
import lzma
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from typing import Any
from urllib.request import urlopen

from libris.meanings import FILE, LANGS

KAIKKI = "https://kaikki.org/dictionary/"
EDITIONS = {
    "en": KAIKKI + "English/kaikki.org-dictionary-English.jsonl.gz",
    "de": KAIKKI + "downloads/de/de-extract.jsonl.gz",
    "es": KAIKKI + "downloads/es/es-extract.jsonl.gz",
}
SKIP = set(
    "archaic obsolete dated outdated rare dialectal nonstandard vulgar offensive"
    " derogatory slur Alemannic-German".split()
)
# Any other label marks a word of one region or style. Those come last.
PLAIN = set("masculine feminine neuter plural singular common reflexive".split())


def term(text: object) -> str:
    """Return a translation without remarks, or "" if it is not a usable word."""
    word = re.sub(r"\s*\(.*\)$", "", " ".join(str(text or "").split()))
    return (
        "" if len(word) > 60 or re.search(r"[\[\]{}<>|=*;≈]|^[-–—?]*$", word) else word
    )


def meanings(
    edition: str, lines: Iterable[bytes]
) -> Iterator[tuple[str, dict[str, list[str]]]]:
    """Return a description and the words by language for each translated sense."""
    for line in lines:
        if b'"translations"' not in line:
            continue
        entry: dict[str, Any] = json.loads(line)
        word = term(entry.get("word"))
        if entry.get("lang_code") != edition or not word:
            continue
        senses = entry.get("senses", [])
        groups = defaultdict(list)
        for item in entry.get("translations", []):
            groups[item.get("sense") or item.get("sense_index") or ""].append(item)
        for sense in senses:
            gloss = (sense.get("glosses") or [""])[-1]
            for item in sense.get("translations", []):
                groups[item.get("sense") or gloss].append(item)
        for gloss, items in groups.items():
            found: dict[str, dict[str, bool]] = defaultdict(dict)
            for item in items:
                lang, text = item.get("lang_code"), term(item.get("word"))
                labels = set(item.get("tags", []))
                if lang in LANGS and lang != edition and text and not labels & SKIP:
                    found[lang].setdefault(text, bool(labels - PLAIN))
            if found:
                words = {k: sorted(v, key=lambda x: v[x]) for k, v in found.items()}
                yield " ".join(gloss.split())[:80], {edition: [word], **words}


def read(edition: str) -> list[str]:
    """Download an edition and return its rows as JSON lines."""
    with urlopen(EDITIONS[edition], timeout=60) as source:
        rows = [
            json.dumps([gloss, words], ensure_ascii=False, separators=(",", ":"))
            for gloss, words in meanings(edition, gzip.open(source))
        ]
    print(edition, len(rows), "meanings", flush=True)
    return rows


def main() -> None:
    """Read all editions at the same time and write the table."""
    with ProcessPoolExecutor() as pool:
        rows = [row for part in pool.map(read, EDITIONS) for row in part]
    FILE.parent.mkdir(exist_ok=True)
    with lzma.open(FILE, "wt", encoding="utf-8", preset=9) as out:
        out.writelines(row + "\n" for row in rows)
    print(FILE, FILE.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
