"""Search free books and published editions in both reading languages."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import urlencode

from . import catalog
from .models import LANGUAGES
from .typedefs import CatalogEntry

# Open Library's language filter uses bibliographic MARC codes.
MARC = {
    "de": "ger",
    "fr": "fre",
    "nl": "dut",
    "cs": "cze",
    "ro": "rum",
    "el": "gre",
    "zh": "chi",
}
ACCESS = {
    "borrowable": "Can be borrowed",
    "public": "Free to read online",
    "printdisabled": "Restricted access",
}
LIMIT = 200


def author_name(author: str) -> str:
    """Return the first author without dates or punctuation."""
    name = author.split(";")[0]
    return " ".join(re.findall(r"[^\W\d_]+", name, flags=re.UNICODE))


def gutenberg_hits(
    query: str, langs: Sequence[str], entries: Sequence[CatalogEntry]
) -> list[list[dict[str, Any]]]:
    """Search the Gutenberg catalogue in several languages at once.

    Translated titles rarely resemble each other. The best match in one language
    therefore also brings up books by the same author in the others.
    """
    found = [catalog.matches(entries, lang, query) for lang in langs]
    for group in found:
        group.sort(key=lambda x: catalog.score(query, x[1]), reverse=True)
    best = [group[:3] for group in found]
    results = []
    for i, lang in enumerate(langs):
        rows = [(x, "") for x in found[i]]
        known = {x[0] for x in found[i]}
        originals = [x for j, group in enumerate(best) if i != j for x in group]
        for original in originals if query else ():
            if not original[2].split(",")[0].strip():
                continue
            for x in catalog.related(entries, lang, original):
                if x[0] not in known:
                    known.add(x[0])
                    rows.append((x, "Same author · "))
        results.append(
            [
                {
                    "title": x[1],
                    "author": x[2],
                    "note": note + "Free EPUB from Project Gutenberg",
                    "entry": x,
                    "url": f"{catalog.PG}/ebooks/{x[0]}",
                }
                for x, note in rows
            ]
        )
    return results


def library_hits(query: str, lang: str) -> list[dict[str, Any]]:
    """Search Open Library, which lists editions but offers no direct download."""
    code = MARC.get(lang, LANGUAGES[lang][1][:3])
    params = {
        "q": f"{query} language:{code}",
        "fields": "key,title,author_name,first_publish_year,language,ebook_access",
        "limit": 25,
    }
    with catalog.request(
        "https://openlibrary.org/search.json?" + urlencode(params)
    ) as stream:
        docs = json.load(stream)["docs"]
    return [
        {
            "title": x["title"],
            "author": ", ".join(x.get("author_name", [])),
            "note": " · ".join(
                str(part)
                for part in (
                    ACCESS.get(x.get("ebook_access"), "Listing only"),
                    "Open Library",
                    x.get("first_publish_year"),
                )
                if part
            ),
            "entry": None,
            "url": "https://openlibrary.org" + x["key"],
        }
        for x in docs
        if re.fullmatch(r"/works/OL\d+W", x.get("key", ""))
    ]


def find(
    query: str, langs: Sequence[str], entries: Sequence[CatalogEntry]
) -> tuple[list[tuple[list[dict[str, Any]], int]], str]:
    """Search every source for a title, author or Gutenberg number.

    An empty query lists the Gutenberg catalogue without going online.

    Returns:
        For each language the hits to show and the number found, then a warning
        if a source did not answer.
    """
    query = query.strip()
    groups = gutenberg_hits(query, langs, entries)
    results = [(group[:LIMIT], len(group)) for group in groups]
    if not query or query.isdecimal():
        return results, ""

    def online(lang: str) -> list[dict[str, Any]] | Exception:
        try:
            return library_hits(query, lang)
        except (OSError, ValueError, KeyError) as exc:
            return exc

    warning = ""
    with ThreadPoolExecutor(len(langs)) as pool:
        for i, extra in enumerate(pool.map(online, langs)):
            if isinstance(extra, Exception):
                warning = f"Open Library is unavailable ({extra})."
            else:
                hits, count = results[i]
                results[i] = (hits + extra, count + len(extra))
    return results, warning
