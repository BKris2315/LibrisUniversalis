"""Public catalogues, chapter pairing and optional local narration."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import re
import shutil
import subprocess
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from . import books, models, reader
from .core import Job
from .live import VOICES, accent, default_voice, interpreter
from .typedefs import Book, CatalogEntry, Chapter, Cue, Progress, Row

PG = "https://www.gutenberg.org"
LV = "https://librivox.org"
CACHE = reader.LIBRARY / "sources"


def request(url: str) -> Any:
    """Open a catalogue address with a generic client name."""
    return urlopen(
        Request(url, headers={"User-Agent": "LibrisUniversalis/0.2 (desktop reader)"}),
        timeout=45,
    )


def download(
    url: str, path: Path, refresh: bool = False, checksum: str | None = None
) -> Path:
    """Download a file once and return its local path.

    Args:
        url: Source address.
        path: Destination. An existing file is reused.
        refresh: Fetch a new copy even if the file exists.
        checksum: Expected SHA-512 digest.

    Raises:
        ValueError: If the download is incomplete or the checksum differs.
    """
    if not path.exists() or refresh:
        path.parent.mkdir(parents=True, exist_ok=True)
        with (
            request(url) as stream,
            tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out,
        ):
            temp = Path(out.name)
            try:
                shutil.copyfileobj(stream, out)
                size = stream.headers.get("Content-Length")
                if not out.tell() or (size and out.tell() != int(size)):
                    raise ValueError("Incomplete download. Please retry.")
                out.close()
                if (
                    checksum
                    and hashlib.sha512(temp.read_bytes()).hexdigest() != checksum
                ):
                    raise ValueError("Download checksum mismatch")
                temp.replace(path)
            finally:
                out.close()
                temp.unlink(missing_ok=True)
    return path


def fold(text: str) -> str:
    """Lower the case and strip accents for comparison."""
    return "".join(
        c
        for c in unicodedata.normalize("NFKD", text.casefold())
        if not unicodedata.combining(c)
    )


def tokens(text: str) -> set[str]:
    """Return the distinctive words of a title or name."""
    return {
        w
        for w in re.findall(r"[^\W_]+", fold(text))
        if len(w) > 2
        and w
        not in {
            "the",
            "and",
            "for",
            "from",
            "del",
            "los",
            "las",
            "les",
            "des",
            "der",
            "die",
            "das",
            "und",
            "with",
            "volume",
            "book",
            "edition",
            "version",
        }
    }


def score(title: str, candidate: str) -> float:
    """Rate the overlap of two titles from 0 to 1."""
    a, b = tokens(title), tokens(candidate)
    return len(a & b) / max(1, len(a | b))


def related(
    catalogue: Sequence[CatalogEntry], lang: str, entry: CatalogEntry
) -> list[CatalogEntry]:
    """List books by the same author, most similar first."""
    surname = entry[2].split(",")[0].strip()
    candidates = matches(catalogue, lang, "", surname)
    subjects = set(entry[5].split("; ")) - {""}

    def rank(x: CatalogEntry) -> tuple[bool, float]:
        shared = subjects.intersection(x[5].split("; "))
        return (
            x[0] == entry[0],
            score(entry[1], x[1]) + len(shared) / max(1, len(subjects)),
        )

    return sorted(candidates, key=rank, reverse=True)


def recording_score(item: dict[str, Any], title: str, number: str) -> float:
    """Rate a LibriVox project. An exact Gutenberg source link scores 2."""
    if number and re.search(
        r"/(?:ebooks|etext|epub)/" + re.escape(number) + r"(?:/|$|[?#])",
        item.get("url_text_source") or "",
    ):
        return 2
    return score(title, item["title"])


def gutenberg(refresh: bool = False) -> list[CatalogEntry]:
    """Load the Gutenberg catalogue, downloading it on first use."""
    path = download(PG + "/cache/epub/feeds/pg_catalog.csv", CACHE / "pg.csv", refresh)
    with path.open(encoding="utf-8-sig", newline="") as f:
        return [
            (
                x["Text#"],
                x["Title"],
                x["Authors"],
                x["Language"],
                fold(x["Title"] + " " + x["Authors"]),
                x["Subjects"],
            )
            for x in csv.DictReader(f)
            if x["Type"] == "Text" and x["Text#"].isdigit()
        ]


def matches(
    catalogue: Sequence[CatalogEntry], lang: str, query: str, author: str = ""
) -> list[CatalogEntry]:
    """Filter the catalogue by language, title words or number, and surname."""
    words = re.findall(r"[^\W_]+", fold(query))
    surname = fold(author)
    return [
        x
        for x in catalogue
        if lang in x[3].split("; ")
        and (not surname or surname in fold(x[2]))
        and (x[0] == query if query.isdecimal() else all(w in x[4] for w in words))
    ]


def edition(entry: CatalogEntry, lang: str, target: str) -> Book:
    """Download a Gutenberg EPUB and read it as a shelf book."""
    number, title, authors, *_ = entry
    path = download(f"{PG}/ebooks/{number}.epub3.images", CACHE / f"{number}.epub")
    book = reader.load_book(path, lang, target, reader.LIBRARY)
    book.update(title=title, author=authors, gutenberg=number)
    return book


def recordings(query: str, author: bool = False) -> list[dict[str, Any]]:
    """Search LibriVox projects by title or author."""
    params = {"author" if author else "title": query, "format": "json", "limit": 500}
    try:
        with request(LV + "/api/feed/audiobooks?" + urlencode(params)) as f:
            data = json.load(f)
    except HTTPError as exc:
        if exc.code == 404 and b"Audiobooks could not be found" in exc.read():
            return []
        raise
    return data["books"]


def tracks(number: str | int) -> list[tuple[str | None, str]]:
    """Return the title and address of each track in a LibriVox project."""
    with request(f"{LV}/rss/{int(number)}") as f:
        root = ET.parse(f)
    result = []
    for item in root.findall(".//item"):
        link = item.find("enclosure").attrib["url"]
        url = urlsplit(link)
        if url.hostname not in (
            "www.archive.org",
            "archive.org",
        ) or not url.path.lower().endswith(".mp3"):
            raise ValueError("Expected a LibriVox MP3 hosted on Internet Archive.")
        result.append((item.findtext("title"), "https://archive.org" + url.path))
    if not result:
        raise ValueError("No audio tracks in this feed.")
    return result


def attach_recording(
    book: Book,
    lang: str,
    mapping: Sequence[tuple[int, tuple[str | None, str]]],
    progress: Progress,
) -> Book:
    """Download tracks and attach them to the given chapters."""
    if lang not in book["langs"]:
        raise ValueError("Select an edition in this language first.")
    for i, (chapter_index, (_, url)) in enumerate(mapping, 1):
        progress(f"Downloading recording {i} of {len(mapping)}")
        path = download(
            url, CACHE / "audio" / (hashlib.sha256(url.encode()).hexdigest() + ".mp3")
        )
        book["chapters"][chapter_index].get("timings", {}).pop(lang, None)
        book["chapters"][chapter_index]["audio"][lang] = path.resolve().as_uri()
    return book


def paragraphs(c: Chapter) -> list[str]:
    """Join the rows of a single-language chapter into paragraphs."""
    result = []
    for text, _, start, *_ in c["rows"]:
        if start or not result:
            result.append(text)
        else:
            result[-1] += " " + text
    return result


def remap_times(
    chapter: Chapter, rows: Sequence[Row], index: int, language: str
) -> list[Cue]:
    """Move word times from the original rows to newly grouped rows.

    Args:
        chapter: Chapter the times belong to.
        rows: New rows holding the same words.
        index: Column of this language in the new rows.
        language: Language of the recording.
    """
    from .timed_speech import WORD

    cues = chapter.get("timings", {}).get(language, [])
    if not cues:
        return []

    def positions(lines: Sequence[Row], column: int) -> list[tuple[int, int]]:
        return [
            (i, j)
            for i, row in enumerate(lines)
            for j in range(len(WORD.findall(row[column])))
        ]

    lookup = dict(zip(positions(chapter["rows"], 0), positions(rows, index)))
    return [
        [start, *lookup[i, j], end] for start, i, j, end in cues if (i, j) in lookup
    ]


def story_range(
    left: Sequence[Chapter], right: Sequence[Chapter]
) -> tuple[int, int, int]:
    """Suggest zero-based starts and a count, leaving manual overrides available."""

    def prologue(chapters: Sequence[Chapter]) -> int | None:
        return next(
            (
                i
                for i, c in enumerate(chapters)
                if re.search(r"\b(prologue|eloszo|prologo|prolog)\b", fold(c["title"]))
            ),
            None,
        )

    i, j = prologue(left), prologue(right)
    if i is None or j is None:
        return 0, 0, min(len(left), len(right))

    def length(chapters: Sequence[Chapter], start: int) -> int:
        for k, c in enumerate(chapters[start + 1 :], 1):
            if re.match(
                r"^(glossary|contents|table of contents|tartalomjegyzek|szoszedet|acknowledgments|about the author)\b",
                fold(c["title"]),
            ):
                return k
        return len(chapters) - start

    return i, j, min(length(left, i), length(right, j))


def _passages(book: Book) -> list[str]:
    """Return the text of a whole book in stretches of limited length."""
    # Bound even an entire book pasted into one paragraph. Keep short paragraphs intact.
    result = []
    for chapter in book["chapters"]:
        for paragraph in paragraphs(chapter):
            start = 0
            while len(paragraph) - start > 620:
                end = paragraph.rfind(" ", start + 310, start + 620)
                if end < 0:
                    end = start + 620
                result.append(paragraph[start:end])
                start = end + int(paragraph[end] == " ")
            if start < len(paragraph):
                result.append(paragraph[start:])
    return result


def continuous(
    a: Book, b: Book, semantic: bool = False, progress: Progress = lambda message: None
) -> Book:
    """Match overlapping windows of text independently of source chapter boundaries."""
    from bisect import bisect_left
    from itertools import accumulate

    if len(a["langs"]) != 1 or len(b["langs"]) != 1 or a["langs"] == b["langs"]:
        raise ValueError("Choose two single-language editions in different languages.")
    left, right = _passages(a), _passages(b)
    if not left or not right:
        raise ValueError("Both editions need readable text.")
    encoder = None
    if semantic:
        from .matching import Encoder

        progress("Loading multilingual MiniLM…")
        encoder = Encoder()
    x, y = [list(accumulate(map(len, side), initial=0)) for side in (left, right)]
    i = j = 0
    chapters = []
    # Only commit the leading part of each window. Lookahead lets the next
    # window start on a matched boundary instead of a fixed paragraph number.
    while i < len(left) and j < len(right):
        progress(f"Matching text · {100 * (i + j) // (len(left) + len(right))}%")

        def fraction(offset: int, lengths: Sequence[int]) -> float:
            return (
                lengths[min(offset + 96, len(lengths) - 1)] - lengths[offset]
            ) / max(1, lengths[-1] - lengths[offset])

        share = min(fraction(i, x), fraction(j, y))

        def window(offset: int, side: list[str], lengths: Sequence[int]) -> list[str]:
            if share >= 1:
                return side[offset:]
            end = bisect_left(
                lengths,
                lengths[offset] + share * (lengths[-1] - lengths[offset]),
                offset + 1,
            )
            return side[offset : min(end, len(side) - 1)]

        # Avoid exhausting one side before the other, even for extreme layouts.
        if min(len(left) - i, len(right) - j) == 1:
            x_part, y_part = left[i:], right[j:]
        else:
            x_part, y_part = window(i, left, x), window(j, right, y)

        def pack(items: list[str], limit: int) -> list[str]:
            if len(items) <= limit:
                return items
            stride = math.ceil(len(items) / limit)
            return [
                "\n\n".join(items[k : k + stride]) for k in range(0, len(items), stride)
            ]

        x_part, y_part = pack(x_part, 3 * len(y_part)), pack(y_part, 3 * len(x_part))
        rows = align(
            x_part, y_part, encoder.similarities(x_part, y_part) if encoder else None
        )
        if share < 1 and min(len(left) - i, len(right) - j) > 1:
            rows = rows[: max(1, len(rows) * 2 // 3)]
        i += sum(row[0].count("\n\n") + 1 for row in rows)
        j += sum(row[1].count("\n\n") + 1 for row in rows)
        chapters.append(
            {"title": f"Section {len(chapters) + 1}", "rows": rows, "audio": {}}
        )
    if i != len(left) or j != len(right):
        raise ValueError("Could not match the entire text.")
    return {
        "title": a["title"] + " / " + b["title"],
        "author": a.get("author", ""),
        "langs": a["langs"] + b["langs"],
        "chapters": chapters,
        "note": "Continuous text · approximate matches",
    }


def pair(
    a: Book,
    b: Book,
    mapping: Sequence[tuple[int, Chapter]] | None,
    semantic: bool = False,
    progress: Progress = lambda message: None,
) -> Book:
    """Combine two single-language editions into a bilingual book.

    Args:
        a: First edition.
        b: Second edition, in another language.
        mapping: Chapter index in ``a`` with the matching chapter of ``b``.
            Pass None to ignore chapters and match the continuous text.
        semantic: Compare meaning as well as paragraph length.
        progress: Receives status messages.

    Raises:
        ValueError: If the languages or paragraph counts do not fit.
    """
    if mapping is None:
        return continuous(a, b, semantic, progress)
    if len(a["langs"]) != 1 or len(b["langs"]) != 1 or a["langs"] == b["langs"]:
        raise ValueError("Choose two single-language editions in different languages.")
    # Check every selection before spending time running the encoder.
    pairs = []
    for i, right in mapping:
        left = a["chapters"][i]
        x, y = paragraphs(left), paragraphs(right)
        if (
            not x
            or not y
            or len(x) * len(y) > 200000
            or max(len(x), len(y)) > 3 * min(len(x), len(y))
        ):
            raise ValueError(
                f"Check match {len(pairs) + 1} before pairing. "
                f"Paragraph counts differ or exceed the alignment limit for “{left['title']}” ({len(x)}) and “{right['title']}” ({len(y)}). "
                "Adjust the chapter range or choose Match continuous text."
            )
        pairs.append((left, right, x, y))
    chapters = []
    encoder = None
    if semantic:
        from .matching import Encoder

        progress("Loading multilingual MiniLM…")
        encoder = Encoder()
    for left, right, x, y in pairs:
        progress(f"Pairing chapter {len(chapters) + 1} of {len(pairs)}")
        rows = align(x, y, encoder.similarities(x, y) if encoder else None)
        timings = {}
        for index, (original, lang) in enumerate(
            ((left, a["langs"][0]), (right, b["langs"][0]))
        ):
            cues = remap_times(original, rows, index, lang)
            if cues:
                timings[lang] = cues
        chapters.append(
            {
                "timings": timings,
                "title": left["title"] + " / " + right["title"],
                "rows": rows,
                "audio": {**left["audio"], **right["audio"]},
            }
        )
    return {
        "title": a["title"] + " / " + b["title"],
        "author": a.get("author", ""),
        "langs": a["langs"] + b["langs"],
        "chapters": chapters,
        "note": "Approximate paragraph matches · " + b["title"],
    }


def translate(
    book: Book,
    target: str,
    model: str,
    device: str,
    weights: Path | None,
    progress: Progress,
) -> Book:
    """Translate a single-language shelf book in place."""
    source = book["langs"][0].split("-")[0]
    if len(book["langs"]) != 1 or source == target:
        raise ValueError(
            "Select a single-language edition and a different translation language."
        )
    if models.external(model) and (weights or device != "auto"):
        raise ValueError("Set weights and device in the local server.")
    job = Job(Path("."), source, target, model, device, weights=weights)
    fn = (models.server if models.external(model) else models.transformer)(job)
    splitter = (
        books.sentence_splitter(source) if book.pop("paragraphRows", False) else None
    )
    for i, c in enumerate(book["chapters"], 1):
        if splitter:
            rows = []
            for line, _, start in c["rows"]:
                sentences = list(books._sentences(line, splitter)) or [line]
                rows.extend(
                    [sentence, "", start and j == 0]
                    for j, sentence in enumerate(sentences)
                )
            if source in c.get("timings", {}):
                c["timings"][source] = remap_times(c, rows, 0, source)
            c["rows"] = rows
        for j, row in enumerate(c["rows"], 1):
            progress(
                f"Translating chapter {i}/{len(book['chapters'])} · {j}/{len(c['rows'])}"
            )
            row[1] = models.translate_full(row[0], fn)
    book.update(langs=[source, target], note=f"Translated with {model}")
    return book


def timed_chapter(
    chapter: Chapter,
    side: int,
    lang: str,
    voice: str,
    program: str,
    folder: Path,
    progress: Progress,
) -> None:
    """Invoke the Book2Speech installation without loading torch in the GUI."""
    lines = [row[side] for row in chapter["rows"]]
    key = hashlib.sha256(json.dumps([lines, voice, "timed-en-v1"]).encode()).hexdigest()
    output = folder / key
    output.mkdir(exist_ok=True)
    target = output / ("chapter.mp3" if shutil.which("ffmpeg") else "chapter.wav")
    cues = target.with_suffix(".json")
    if not target.is_file() or not cues.is_file():
        source = output / "lines.json"
        source.write_text(json.dumps(lines, ensure_ascii=False), encoding="utf-8")
        python = interpreter(program)
        if not python:
            raise ValueError(
                "Select the Book2Speech executable in its Python environment."
            )
        args = [
            python,
            str(Path(__file__).with_name("timed_speech.py")),
            str(source),
            str(target),
            voice,
            accent(lang, voice),
        ]
        log = output / "speech.log"
        with (
            log.open("w") as err,
            subprocess.Popen(
                args, stdout=subprocess.PIPE, stderr=err, text=True
            ) as process,
        ):
            try:
                for line in process.stdout:
                    if line.startswith("chunk "):
                        progress(line.strip())
            except InterruptedError:
                process.terminate()
                raise
            if process.wait():
                raise RuntimeError(
                    f"Timed Kokoro failed. Check the Book2Speech Python environment and {log}"
                )
    chapter["audio"][lang] = target.as_uri()
    chapter.setdefault("timings", {})[lang] = json.loads(cues.read_bytes())


def generate(
    book: Book,
    lang: str,
    program: str,
    engine: str,
    voice: str,
    progress: Progress,
    selected: Collection[int] | None = None,
) -> Book:
    """Narrate chapters with Book2Speech and attach the recordings.

    Args:
        book: Shelf book, changed in place.
        lang: Language to read aloud.
        program: Book2Speech command. Empty searches PATH.
        engine: ``timed`` for Kokoro with word times, ``kokoro`` or ``omnivoice``.
        voice: Kokoro voice ID or OmniVoice style. Empty uses the default.
        progress: Receives status messages.
        selected: Zero-based chapters to narrate. None means all.
    """
    if lang not in book["langs"]:
        raise ValueError("Add the text in this language first.")
    if not program and not shutil.which("book2speech"):
        raise ValueError(
            "Book2Speech CLI not found. Use Browse to choose the book2speech executable."
        )
    side = book["langs"].index(lang)
    if engine in ("timed", "kokoro") and lang not in VOICES:
        raise ValueError("Choose OmniVoice for this language.")
    if engine == "kokoro" and lang != "en" and not voice:
        # Book2Speech would fall back to its English voice.
        voice = default_voice(lang)
    folder = reader.LIBRARY / "narration"
    folder.mkdir(parents=True, exist_ok=True)
    for i, c in enumerate(book["chapters"], 1):
        if selected is not None and i - 1 not in selected:
            continue
        progress(
            f"Generating {lang.upper()} audio · chapter {i}/{len(book['chapters'])}"
        )
        c.get("timings", {}).pop(lang, None)
        if engine == "timed":
            timed_chapter(
                c,
                side,
                lang,
                voice or default_voice(lang),
                program,
                folder,
                lambda msg: progress(f"Chapter {i} · {msg}"),
            )
            continue
        text = "\n\n".join(r[side] for r in c["rows"])
        key = hashlib.sha256(
            json.dumps([text, engine, lang, voice]).encode()
        ).hexdigest()
        output = folder / key
        output.mkdir(exist_ok=True)
        target = output / "chapter.wav"
        if not target.exists():
            source = output / "chapter.txt"
            source.write_text(text, encoding="utf-8")
            cmd = [
                program or "book2speech",
                str(source),
                "--engine",
                engine,
                "--language",
                lang,
                "--output",
                str(output),
                "--format",
                "wav",
                "--flexible-chunks",
                "--max-chars",
                "450",
            ]
            if engine == "kokoro":
                cmd.extend(["--lang-code", accent(lang, voice)])
                if voice:
                    cmd.extend(["--voice", voice])
            elif voice:
                cmd.extend(["--style", voice])
            with (output / "speech.log").open("w") as log:
                run = subprocess.run(
                    cmd, check=False, stdout=log, stderr=subprocess.STDOUT
                )
            if run.returncode:
                raise RuntimeError(f"Book2Speech failed. See {output / 'speech.log'}")
            manifest = max(
                output.rglob("manifest.json"), key=lambda p: p.stat().st_mtime
            )
            entries = json.loads(manifest.read_text(encoding="utf-8"))["chapters"]
            import wave

            temp = target.with_suffix(".tmp")
            with wave.open(str(temp), "wb") as out:
                for n, entry in enumerate(entries):
                    with wave.open(str(manifest.parent / entry["file"]), "rb") as part:
                        if not n:
                            out.setparams(part.getparams())
                        if out.getparams()[:3] != part.getparams()[:3]:
                            raise ValueError("Incompatible chapter audio")
                        while data := part.readframes(65536):
                            out.writeframes(data)
            temp.replace(target)
        c["audio"][lang] = target.as_uri()
    return book


def freedict(source: str, target: str) -> Path:
    """Download the FreeDict source archive for a language direction."""
    name = "-".join(models.LANGUAGES[x][1][:3] for x in (source, target))
    with request("https://freedict.org/freedict-database.json") as f:
        db = json.load(f)
    release = next(
        (
            r
            for d in db
            if d.get("name") == name
            for r in d["releases"]
            if r["platform"] == "src"
        ),
        None,
    )
    if not release:
        raise ValueError(f"No FreeDict source for {name}. Choose a local dictionary.")
    if urlsplit(release["URL"]).hostname != "download.freedict.org":
        raise ValueError("Unexpected FreeDict mirror")
    return download(
        release["URL"],
        CACHE / (release["checksum"] + ".tar.xz"),
        checksum=release["checksum"],
    )


def wordlist(path: Path) -> dict[str, list[str]]:
    """Read a JSON, MyThes or FreeDict word list."""
    if path.suffix == ".json":
        entries = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(entries, dict):
            raise ValueError("Expected a JSON object of headwords")
        result = {}
        for word, values in entries.items():
            if isinstance(values, str):
                values = [values]
            if not isinstance(values, list) or not all(
                isinstance(v, str) for v in values
            ):
                raise ValueError("Expected a string or list of strings for each word")
            result[word.lower()] = values
        return result
    if path.suffix != ".dat":
        return reader.dictionary(path)
    entries = {}
    with path.open("rb") as f:
        encoding = f.readline().decode("ascii").strip()
        for line in f:
            word, count = line.decode(encoding).strip().rsplit("|", 1)
            values = []
            for _ in range(int(count)):
                values.extend(
                    v
                    for v in next(f).decode(encoding).strip().split("|")[1:]
                    if v and "(" not in v
                )
            if values:
                entries[word.lower()] = list(dict.fromkeys(values))[:12]
    return entries


GROUPS = [(1, 1), (1, 2), (2, 1), (1, 3), (3, 1)]


def align(
    a: Sequence[str],
    b: Sequence[str],
    similarities: Mapping[tuple[int, int], Any] | None = None,
) -> list[Row]:
    """Minimum-cost monotonic paragraph groups, retaining every paragraph."""
    ratio = sum(map(len, b)) / sum(map(len, a))
    costs: dict[tuple[int, int], float] = {(0, 0): 0}
    steps = {}
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            for m, n in GROUPS:
                prev = (i - m, j - n)
                if prev not in costs:
                    continue
                x = sum(map(len, a[i - m : i])) * ratio
                y = sum(map(len, b[j - n : j]))
                distance = (x - y) ** 2 / max(1, x + y)
                if similarities is not None:
                    similarity = float(similarities[m, n][prev])
                    distance = 0.12 * distance + 25 * (m + n) * (1 - similarity)
                cost = costs[prev] + distance + 14 * (m + n - 2)
                if cost < costs.get((i, j), math.inf):
                    costs[i, j] = cost
                    steps[i, j] = prev
    rows = []
    i, j = len(a), len(b)
    while i or j:
        u, v = steps[i, j]
        rows.append(["\n\n".join(a[u:i]), "\n\n".join(b[v:j]), True])
        i, j = u, v
    return rows[::-1]
