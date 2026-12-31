"""Build a local, offline bookshelf for a browser."""

import hashlib
import json
import math
import posixpath
import re
import tarfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

from bs4 import BeautifulSoup

from .books import metadata, read_book

LIBRARY = Path.home() / ".libris" / "reader"
ASSETS = Path(__file__).with_name("reader_assets")


def chapter(title):
    return {"title": title, "rows": [], "audio": {}}


def bilingual(path):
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


def seconds(value):
    parts = value.rstrip("s").split(":")
    if value.endswith("ms"):
        result = float(value[:-2]) / 1000
    else:
        result = sum(float(x) * 60**i for i, x in enumerate(reversed(parts)))
    if not math.isfinite(result) or result < 0:
        raise ValueError("Invalid EPUB audio time")
    return result


def relative(base, href):
    url = urlsplit(href)
    path = posixpath.normpath(
        posixpath.join(posixpath.dirname(base), unquote(url.path))
    )
    if url.scheme or url.netloc or path.startswith(("/", "../")):
        raise ValueError("Expected an internal EPUB resource")
    return path


def overlays(path, library):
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


def recover_chapters(chapters):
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
            elif re.fullmatch(r"chapter (?:\d{1,4}|[ivxlcdm]+)", t, re.I):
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


def load_book(path, source, target, library):
    if path.suffix.lower() in (".html", ".htm"):
        return bilingual(path)
    if path.suffix.lower() == ".epub":
        book = overlays(path, library)
        if book:
            book["lookup"] = target
            return book
    chapters = []
    for p in read_book(path, source):
        if p.heading:
            chapters.append(chapter(p.sentences[0]))
            continue
        if not chapters:
            chapters.append(chapter(path.stem))
        chapters[-1]["rows"].extend([s, "", i == 0] for i, s in enumerate(p.sentences))
    info = metadata(path)
    return {
        "title": info.title,
        "author": info.author,
        "langs": [source],
        "chapters": recover_chapters([c for c in chapters if c["rows"]]),
        "lookup": target,
    }


def attach(book, manifest, lang):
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


def dictionary(path):
    words = {}
    with tarfile.open(path) as tar:
        f = tar.extractfile(
            next(x for x in tar if x.isfile() and x.name.endswith(".tei"))
        )
        for _, entry in ET.iterparse(f):
            if entry.tag.split("}")[-1] != "entry":
                continue
            key = entry.findtext("{*}form/{*}orth")
            if key:
                values = words.setdefault(key.strip().lower(), [])
                for q in entry.findall('.//{*}cit[@type="trans"]/{*}quote'):
                    value = "".join(q.itertext()).strip()
                    if value and value not in values and len(values) < 8:
                        values.append(value)
            entry.clear()
    return {k: v for k, v in words.items() if v}


def publish(library, book=None, dictionaries=None):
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
    payload = json.dumps(shelf, ensure_ascii=False, separators=(",", ":"))
    data.with_suffix(".tmp").write_text(payload, encoding="utf-8")
    data.with_suffix(".tmp").replace(data)
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    for asset in ["reader.css", "reader.js", "live.js", "files.js"]:
        html = html.replace("@" + asset, (ASSETS / asset).read_text(encoding="utf-8"))
    index = library / "index.html"
    index.write_text(
        html.replace("@library", payload.replace("<", r"\u003c")), encoding="utf-8"
    )
    return index.resolve()


def prepare(
    path=None,
    source="en",
    target="es",
    library=LIBRARY,
    manifest=None,
    narration=None,
    freedict=None,
    model=None,
    device="auto",
    weights=None,
):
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
    words = {source + "-" + target: dictionary(freedict)} if freedict else {}
    return publish(library, book, words)
