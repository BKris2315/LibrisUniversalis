"""Build a local, offline bookshelf for a browser."""

import hashlib
import json
import math
import posixpath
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
    return {
        "title": metadata(path).title,
        "langs": [source],
        "chapters": [c for c in chapters if c["rows"]],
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
                current["audio"] = {**old["audio"], **current["audio"]}
        shelf["books"][key] = book
        shelf["current"] = key
    shelf["words"].update(dictionaries or {})
    payload = json.dumps(shelf, ensure_ascii=False, separators=(",", ":"))
    data.with_suffix(".tmp").write_text(payload, encoding="utf-8")
    data.with_suffix(".tmp").replace(data)
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    for asset in ["reader.css", "reader.js"]:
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
        from . import models
        from .core import Job

        if not book or len(book["langs"]) != 1:
            raise ValueError("Choose a single-language book to translate.")
        language = book["langs"][0].split("-")[0].lower()
        if language == target:
            raise ValueError("Choose a different target language.")
        if models.external(model) and (weights or device != "auto"):
            raise ValueError("Set weights and device in the local server.")
        job = Job(path, language, target, model, device, weights=weights)
        translate = (models.server if models.external(model) else models.transformer)(
            job
        )
        for i, c in enumerate(book["chapters"], 1):
            print(f"Translating chapter {i} of {len(book['chapters'])}", flush=True)
            for row in c["rows"]:
                row[1] = models.translate_full(row[0], translate)
        book["langs"] = [language, target]
        book["note"] = f"Translated with {model} · Tap a word for its meaning."
    if manifest:
        if not book:
            raise ValueError("Choose a book for the narration")
        attach(book, manifest, narration or book["langs"][0])
    words = {source + "-" + target: dictionary(freedict)} if freedict else {}
    return publish(library, book, words)
