"""Build a local, offline bookshelf for a browser."""

from __future__ import annotations

import hashlib
import json
import math
import posixpath
import re
import tarfile
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from bs4 import BeautifulSoup

from . import books
from .books import metadata
from .typedefs import Book, Chapter

LIBRARY = Path.home() / ".libris" / "reader"
ASSETS = Path(__file__).with_name("reader_assets")


def chapter(title: str) -> Chapter:
    """Return an empty chapter."""
    return {"title": title, "rows": [], "audio": {}}


def bilingual(path: Path) -> Book:
    """Read a bilingual HTML edition written by Libris."""
    soup = BeautifulSoup(path.read_bytes(), "html.parser", from_encoding="utf-8")
    chapters = []
    for block in soup.select("h1,h2,h3,h4,h5,h6,div.paragraph"):
        if block.name != "div":
            heading = block.select_one("span.original") or block
            chapters.append(chapter(heading.get_text(strip=True)))
            continue
        if not chapters:
            chapters.append(chapter(path.stem))
        for i, pair in enumerate(block.select(".pair")):
            a, b = pair.select("span[lang]")
            chapters[-1]["rows"].append([a.get_text(), b.get_text(), i == 0])
    chapters = [c for c in chapters if c["rows"]]
    if not chapters:
        raise ValueError("Choose a Libris bilingual HTML edition.")
    return {
        "title": soup.title.get_text() if soup.title else path.stem,
        "langs": [a["lang"], b["lang"]],
        "chapters": chapters,
    }


def seconds(value: str) -> float:
    """Convert an EPUB clock value to seconds."""
    parts = value.rstrip("s").split(":")
    if value.endswith("ms"):
        result = float(value[:-2]) / 1000
    else:
        result = sum(float(x) * 60**i for i, x in enumerate(reversed(parts)))
    if not math.isfinite(result) or result < 0:
        raise ValueError("Invalid EPUB audio time")
    return result


def relative(base: str, href: str) -> str:
    """Resolve a link inside an EPUB, refusing paths that leave it."""
    url = urlsplit(href)
    path = posixpath.normpath(
        posixpath.join(posixpath.dirname(base), unquote(url.path))
    )
    if url.scheme or url.netloc or path.startswith(("/", "../")):
        raise ValueError("Expected an internal EPUB resource")
    return path


def overlays(path: Path, library: Path) -> Book | None:
    """Read the narrated fragments in spine order. Never extract archive paths."""
    with ZipFile(path) as z:
        container = ET.fromstring(z.read("META-INF/container.xml"))
        opf = container.find(".//{*}rootfile").get("full-path")
        package = ET.fromstring(z.read(opf))
        items = {x.get("id"): x for x in package.findall(".//{*}item")}
        chapters, tracks = [], {}
        for ref in package.findall(".//{*}itemref"):
            item = items[ref.get("idref")]
            if not item.get("media-overlay"):
                continue
            smil = relative(opf, items[item.get("media-overlay")].get("href"))
            document = relative(opf, item.get("href"))
            root = ET.fromstring(z.read(document))
            elements = {x.get("id"): x for x in root.iter() if x.get("id")}
            title = next(
                (
                    " ".join("".join(x.itertext()).split())
                    for x in root.iter()
                    if x.tag.split("}")[-1] in ("h1", "h2", "h3")
                ),
                Path(document).stem,
            )
            c = chapter(title)
            for pair in ET.fromstring(z.read(smil)).findall(".//{*}par"):
                text, audio = pair.find("{*}text"), pair.find("{*}audio")
                if text is None or audio is None:
                    continue
                href = text.attrib["src"]
                if relative(smil, href) != document:
                    continue
                node = elements.get(unquote(urlsplit(href).fragment))
                if node is None:
                    raise ValueError(f"Missing narrated EPUB fragment {href}")
                track = relative(smil, audio.attrib["src"])
                if track not in tracks:
                    ext = Path(track).suffix.lower()
                    if ext not in (
                        ".mp3",
                        ".mp4",
                        ".m4a",
                        ".ogg",
                        ".wav",
                        ".aac",
                        ".opus",
                    ):
                        raise ValueError(f"Unsupported audio format {ext}")
                    data = z.read(track)
                    name = hashlib.sha256(data).hexdigest() + ext
                    if not (library / name).exists():
                        (library / name).write_bytes(data)
                    tracks[track] = name
                start = seconds(audio.get("clipBegin", "0"))
                end = seconds(audio.attrib["clipEnd"])
                if end <= start:
                    raise ValueError("Invalid EPUB clip duration")
                c["rows"].append(
                    [
                        " ".join("".join(node.itertext()).split()),
                        "",
                        True,
                        [tracks[track], start, end],
                    ]
                )
            if c["rows"]:
                chapters.append(c)
        if chapters:
            return {
                "title": package.findtext(".//{*}title") or path.stem,
                "langs": [package.findtext(".//{*}language") or "en"],
                "chapters": chapters,
            }


def recover_chapters(chapters: Sequence[Chapter]) -> list[Chapter]:
    """Recover plain-text headings, including books imported before this fix."""
    result = []
    for original in chapters:
        rows = original["rows"]
        if (
            original.get("audio")
            or original.get("timings")
            or any(len(r) > 3 for r in rows)
        ):
            result.append(original)
            continue
        starts = [i for i, r in enumerate(rows) if not i or r[2]] + [len(rows)]
        blocks = [rows[a:b] for a, b in zip(starts, starts[1:])]
        texts = [" ".join(r[0] for r in group) for group in blocks]
        headings = {}
        for i, t in enumerate(texts):
            if (
                t.casefold() == "chapter"
                and i + 1 < len(texts)
                and re.fullmatch(r"\d{1,4}|[IVXLCDM]+", texts[i + 1])
            ):
                headings[i] = ("Chapter " + texts[i + 1], 2)
            elif re.fullmatch(r"chapter (?:\d{1,4}|[ivxlcdm]+)", t, re.IGNORECASE):
                headings[i] = (t, 1)
        # A lone reference is weak evidence, especially in a contents page.
        if len(headings) < 2 or len(blocks) < 3 * len(headings):
            result.append(original)
            continue
        front = set(texts[: min(headings)])
        current = chapter(original["title"])
        skip = 0
        for i, t in enumerate(texts):
            if i < skip:
                continue
            if i in headings:
                title, used = headings[i]
                # Promote a subtitle only if confirmed by the contents list.
                if (
                    i + used < len(texts)
                    and title.split()[-1] + " " + texts[i + used] in front
                ):
                    title += " · " + texts[i + used]
                    used += 1
            elif t.casefold() in (
                "prologue",
                "epilogue",
                "glossary",
                "appendix",
                "acknowledgments",
                "contents",
            ):
                title, used = t, 1
            elif t.startswith("GLOSSARY "):
                title, used = "Glossary", 0
            else:
                current["rows"].extend(blocks[i])
                continue
            if current["rows"]:
                result.append(current)
            skip = i + used
            current = chapter(title)
            if not used:
                current["rows"].extend(blocks[i])
        if current["rows"]:
            result.append(current)
    return result


def epub_blocks(path: Path) -> list[tuple[str, int]]:
    """Read straightforward XHTML in spine order, falling back for complex markup."""
    blocks = []
    with ZipFile(path) as archive:
        package_path = (
            ET.fromstring(archive.read("META-INF/container.xml"))
            .find(".//{*}rootfile")
            .get("full-path")
        )
        package = ET.fromstring(archive.read(package_path))
        items = {x.get("id"): x for x in package.findall(".//{*}item")}
        for ref in package.findall(".//{*}itemref"):
            if ref.get("linear") == "no":
                continue
            item = items[ref.get("idref")]
            doc = ET.fromstring(
                archive.read(relative(package_path, item.attrib["href"]))
            )
            body = doc.find(".//{*}body")
            if body is None:
                return []
            # Flush at block boundaries but keep adjacent inline text together.
            parts = []

            def flush(level: int) -> None:
                text = "".join(parts).strip()
                if text:
                    blocks.append((text, level))
                parts.clear()

            def visit(node: ET.Element, level: int = 0) -> None:
                name = node.tag.split("}")[-1].lower()
                if name in ("script", "style", "svg", "img"):
                    return
                if name == "br":
                    parts.append(" ")
                    return
                block = name in books.HEADINGS or name in (
                    "body",
                    "p",
                    "pre",
                    "div",
                    "section",
                    "article",
                    "aside",
                    "li",
                    "blockquote",
                    "dt",
                    "dd",
                    "figcaption",
                    "td",
                    "th",
                )
                if block:
                    flush(level)
                    level = books.HEADINGS.get(name, 0)
                parts.append(node.text or "")
                for child in node:
                    visit(child, level)
                    parts.append(child.tail or "")
                if block:
                    flush(level)

            visit(body)
    return blocks


def reading_blocks(path: Path) -> Iterator[tuple[str, int]]:
    """Yield text blocks, using the fast EPUB reader where it works."""
    if path.suffix.lower() == ".epub":
        try:
            blocks = epub_blocks(path)
        except (ET.ParseError, KeyError, ValueError, RecursionError):
            blocks = []
        if blocks:
            yield from blocks
            return
    yield from books._blocks(path)


def load_book(path: Path, source: str, target: str, library: Path) -> Book:
    """Read a file as a shelf book.

    Args:
        path: Book in one of the input formats or a Libris bilingual HTML file.
        source: Language of the text.
        target: Language for word lookup.
        library: Shelf folder that receives audio from narrated EPUBs.
    """
    if path.suffix.lower() in (".html", ".htm"):
        return bilingual(path)
    if path.suffix.lower() == ".epub":
        book = overlays(path, library)
        if book:
            book["lookup"] = target
            return book
    chapters = []
    # Reading and alignment use paragraphs. Only translation needs sentence pairs.
    for text, heading in reading_blocks(path):
        line = " ".join(text.split())
        if not line:
            continue
        if heading:
            chapters.append(chapter(line))
            continue
        if not chapters:
            chapters.append(chapter(path.stem))
        chapters[-1]["rows"].append([line, "", True])
    info = metadata(path)
    return {
        "title": info.title,
        "author": info.author,
        "paragraphRows": True,
        "langs": [source],
        "chapters": recover_chapters([c for c in chapters if c["rows"]]),
        "lookup": target,
    }


def attach(book: Book, manifest: Path, lang: str) -> None:
    """Link the recordings in a Book2Speech manifest to the chapters."""
    entries = json.loads(manifest.read_text(encoding="utf-8"))["chapters"]
    if len(entries) != len(book["chapters"]) or lang not in book["langs"]:
        raise ValueError(
            "Match the narration language and chapter count to this edition."
        )
    for c, entry in zip(book["chapters"], entries):
        track = (manifest.parent / entry["file"]).resolve(strict=True)
        if not track.is_relative_to(
            manifest.parent.resolve()
        ) or track.suffix.lower() not in (
            ".wav",
            ".mp3",
            ".ogg",
            ".m4a",
            ".opus",
            ".flac",
        ):
            raise ValueError("Expected local chapter audio inside the manifest folder")
        c.get("timings", {}).pop(lang, None)
        c["audio"][lang] = track.as_uri()


# Basic words that the Hungarian FreeDict lists leave out.
BASIC_HUNGARIAN = """you: te, ti, ön, maga|he: ő|she: ő|it: az, ez|we: mi|they: ők|me: engem, nekem|
him: őt, neki|her: őt, neki|us: minket, nekünk|them: őket, nekik|my: enyém|your: tied|his: övé|
their: övék|at: nál, nél, ban, ben|for: ért, nak, nek, számára|from: ból, ből, tól, től, ról, ről|
to: hoz, hez, höz, nak, nek|of: nak a, nek a, ról, ről|with: val, vel|in: ban, ben|on: on, en, ön, rajta|
into: ba, be|than: mint|when: amikor, mikor|who: aki, ki|which: amely, amelyik, melyik|
what: mi, mit, amit|where: hol, ahol|why: miért|how: hogyan, hogy|because: mert|though: bár, noha, habár|
although: bár, habár|anything: bármi, semmi|something: valami|nothing: semmi|everything: minden|
anyone: bárki, senki|someone: valaki|everyone: mindenki|no one: senki|another: másik, még egy|
few: kevés, néhány|once: egyszer, valaha|should: kellene|would: volna|hundred: száz|afraid: fél, ijedt|
cannot: nem tud, nem lehet|never: soha, sosem|without: nélkül, anélkül|together: össze, együtt|
not: nem, ne|from there: onnan|whereto: hova, hová|is not: nincs, sincs|existing: lévő"""


def dictionary(path: Path) -> dict[str, list[str]]:
    """Read headwords and translations from a FreeDict archive."""
    words: dict[str, list[str]] = {}
    with tarfile.open(path) as tar:
        member = next(x for x in tar if x.isfile() and x.name.endswith(".tei"))
        languages = Path(member.name).stem.split("-")
        hungarian = [lang == "hun" for lang in languages] if "hun" in languages else []
        for _, entry in ET.iterparse(tar.extractfile(member)):
            if entry.tag.split("}")[-1] != "entry":
                continue
            key = entry.findtext("{*}form/{*}orth")
            if key:
                key = key.strip()
                if hungarian:
                    key = _hungarian_entry(key, hungarian[0]).removeprefix("to ")
                values = words.setdefault(key.lower(), [])
                for q in entry.findall('.//{*}cit[@type="trans"]/{*}quote'):
                    value = "".join(q.itertext()).strip()
                    if hungarian:
                        value = _hungarian_entry(value, hungarian[-1])
                    if value and value not in values:
                        values.append(value)
            entry.clear()
    if hungarian:
        for line in BASIC_HUNGARIAN.split("|"):
            english, *others = (x.strip() for x in line.replace(":", ",").split(","))
            for other in others:
                key, value = (other, english) if hungarian[0] else (english, other)
                values = words.setdefault(key, [])
                if value not in values:
                    values.append(value)
        # These lists are unsorted. Common words are short and translate many
        # others, so "house" shows "ház" before "nézőtér".
        uses = Counter(value for values in words.values() for value in values)

        def rank(value: str) -> tuple[bool, float]:
            size = len(value.removeprefix("to "))
            return value.count(" ") > 1, -(uses[value] ** 0.5) / max(1, size) ** 2

        for values in words.values():
            values.sort(key=rank)
    return {k: v[: 12 if hungarian else 8] for k, v in words.items() if v}


def _hungarian_entry(text: str, hungarian: bool) -> str:
    """Repair a word from the Hungarian FreeDict lists.

    They write ő and ű in an old encoding, and list English forms together, as
    in "to begin, began, begun" or "wolf, wolves".
    """
    text = text.replace("`", "'")
    if hungarian:
        return text.translate(str.maketrans("ôûõũÔÛÕŨ", "őűőűŐŰŐŰ"))
    forms = re.fullmatch(r"((?:to )?[\w-]+)(?:, [\w/-]+){1,2}", text)
    return forms[1] if forms else text


def publish(
    library: Path,
    book: Book | None = None,
    dictionaries: dict[str, dict[str, list[str]]] | None = None,
) -> Path:
    """Add a book or word lists to the shelf and rebuild the reader page.

    Saving a book again keeps its earlier recordings and word times. An empty
    word list removes the installed one.

    Returns:
        The path of the reader page.
    """
    library.mkdir(parents=True, exist_ok=True)
    data = library / "library.json"
    shelf = (
        json.loads(data.read_text(encoding="utf-8"))
        if data.exists()
        else {"books": {}, "words": {}}
    )
    if book:
        if not book["chapters"]:
            raise ValueError("No readable chapters")
        key = hashlib.sha256(
            json.dumps(
                [
                    book["title"],
                    book["langs"],
                    [[r[:2] for r in c["rows"]] for c in book["chapters"]],
                ]
            ).encode()
        ).hexdigest()[:16]
        previous = shelf["books"].get(key)
        if previous:
            for current, old in zip(book["chapters"], previous["chapters"]):
                for lang, times in old.get("timings", {}).items():
                    if lang not in current["audio"]:
                        current.setdefault("timings", {})[lang] = times
                current["audio"] = {**old["audio"], **current["audio"]}
        shelf["books"][key] = book
        shelf["current"] = key
    for key, entries in (dictionaries or {}).items():
        if entries:
            shelf["words"][key] = entries
        else:
            shelf["words"].pop(key, None)
    return _write_shelf(library, shelf)


def remove(library: Path, key: str) -> None:
    """Take a book off the shelf. Source files and recordings stay on disk."""
    data = library / "library.json"
    shelf = json.loads(data.read_text(encoding="utf-8"))
    shelf["books"].pop(key, None)
    if shelf.get("current") == key:
        shelf["current"] = next(reversed(shelf["books"]), None)
    _write_shelf(library, shelf)


def set_meaning(library: Path, lang: str) -> None:
    """Choose the language of word meanings. Empty follows the book."""
    data = library / "library.json"
    if not data.exists():
        publish(library)
    shelf = json.loads(data.read_text(encoding="utf-8"))
    if shelf.get("meaning", "") != lang:
        shelf["meaning"] = lang
        # The reader drops its own older choice when this number changes.
        shelf["meaningChange"] = shelf.get("meaningChange", 0) + 1
        _write_shelf(library, shelf)


def _write_shelf(library: Path, shelf: dict[str, Any]) -> Path:
    """Save the shelf data and rebuild the reader page."""
    data = library / "library.json"
    payload = json.dumps(shelf, ensure_ascii=False, separators=(",", ":"))
    data.with_suffix(".tmp").write_text(payload, encoding="utf-8")
    data.with_suffix(".tmp").replace(data)
    return _write_index(library, payload)


ASSET_NAMES = (
    "reader.css",
    "words.js",
    "reader.js",
    "live.js",
    "files.js",
    "controls.js",
    "preferences.json",
    "voices.json",
)


def shelf_index(library: Path) -> Path:
    """Reuse the generated reader if neither the shelf nor the UI has changed."""
    index = library / "index.html"
    data = library / "library.json"
    if not data.exists():
        return publish(library)
    if index.is_file() and index.stat().st_size:
        updated = index.stat().st_mtime_ns
        if data.stat().st_mtime_ns <= updated and all(
            (ASSETS / asset).stat().st_mtime_ns <= updated
            for asset in ("index.html", *ASSET_NAMES)
        ):
            return index.resolve()
    return _write_index(library, data.read_text(encoding="utf-8"))


def _write_index(library: Path, payload: str) -> Path:
    """Build the self-contained reader page around the shelf data."""
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    for asset in ASSET_NAMES:
        html = html.replace("@" + asset, (ASSETS / asset).read_text(encoding="utf-8"))
    index = library / "index.html"
    temp = index.with_suffix(".html.tmp")
    temp.write_text(
        html.replace("@library", payload.replace("<", r"\u003c")), encoding="utf-8"
    )
    temp.replace(index)
    return index.resolve()


def prepare(
    path: Path | None = None,
    source: str = "en",
    target: str = "es",
    library: Path = LIBRARY,
    manifest: Path | None = None,
    narration: str | None = None,
    freedict: Path | None = None,
    model: str | None = None,
    device: str = "auto",
    weights: Path | None = None,
) -> Path:
    """Add the given material to the shelf and return the reader page.

    Args:
        path: Book to import.
        source: Language of the book.
        target: Language for translation and word lookup.
        library: Shelf folder.
        manifest: Book2Speech manifest with chapter recordings.
        narration: Language of those recordings. Defaults to the first one.
        freedict: Dictionary archive for this direction.
        model: Translate the book with this model.
        device: Device for the model.
        weights: Local model folder.
    """
    library.mkdir(parents=True, exist_ok=True)
    book = load_book(path, source, target, library) if path else None
    if model:
        from .catalog import translate

        if not book:
            raise ValueError("Choose a book to translate.")
        translate(
            book, target, model, device, weights, lambda text: print(text, flush=True)
        )
    if manifest:
        if not book:
            raise ValueError("Choose a book for the narration")
        attach(book, manifest, narration or book["langs"][0])
    if not book and not freedict:
        return shelf_index(library)
    words = {source + "-" + target: dictionary(freedict)} if freedict else {}
    return publish(library, book, words)
