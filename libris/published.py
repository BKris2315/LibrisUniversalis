"""Look up existing editions before choosing a translation model."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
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


def author_name(author: str) -> str:
    """Return the first author without dates or punctuation."""
    name = author.split(";")[0]
    return " ".join(re.findall(r"[^\W\d_]+", name, flags=re.UNICODE))


def find(
    title: str, author: str, lang: str, entries: Sequence[CatalogEntry]
) -> tuple[list[dict[str, Any]], str]:
    """Offer direct downloads only where a provider publishes the file."""
    if not title.strip() and not author.strip():
        raise ValueError("Enter a title or an author.")
    name = author_name(author)
    names = catalog.tokens(name)
    found = catalog.matches(entries, lang, title.strip())
    if names:
        found = [x for x in found if names <= catalog.tokens(x[2])]
    found.sort(key=lambda x: catalog.score(title, x[1]), reverse=True)
    results = [
        {
            "name": x[1],
            "label": "Download EPUB · Gutenberg #" + x[0],
            "entry": x,
            "url": f"https://www.gutenberg.org/ebooks/{x[0]}",
        }
        for x in found[:60]
    ]
    code = MARC.get(lang, LANGUAGES[lang][1][:3])
    params = {
        "q": "language:" + code,
        "fields": "key,title,author_name,first_publish_year,language,ebook_access",
        "limit": 25,
    }
    if title.strip():
        params["title"] = title.strip()
    if name:
        params["author"] = name
    warning = ""
    try:
        with catalog.request(
            "https://openlibrary.org/search.json?" + urlencode(params)
        ) as stream:
            docs = json.load(stream)["docs"]
        for x in docs:
            if not re.fullmatch(r"/works/OL\d+W", x.get("key", "")):
                continue
            action = {
                "borrowable": "Check loan",
                "public": "Read online",
                "printdisabled": "Restricted access",
            }.get(x.get("ebook_access"), "Catalogue")
            results.append(
                {
                    "name": x["title"] + " — " + ", ".join(x.get("author_name", [])),
                    "label": f"{action} · Open Library {x.get('first_publish_year', '')}",
                    "url": "https://openlibrary.org" + x["key"],
                }
            )
    except (OSError, ValueError, KeyError) as e:
        warning = f"Open Library unavailable ({e}). Showing Gutenberg results only."
    return results, warning
