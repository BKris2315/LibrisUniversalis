"""Public catalogues, chapter pairing and optional local narration."""

from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable, Collection, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from . import books, models, narrators, reader
from .core import Job
from .live import VOICES, accent, default_voice, interpreter
from .typedefs import Book, CatalogEntry, Chapter, Cue, Progress, Row

if TYPE_CHECKING:
    from .matching import Encoder

PG = "https://www.gutenberg.org"
LV = "https://librivox.org"
CACHE = reader.LIBRARY / "sources"
# Engines that record audiobooks as they read live, with their key there.
ENGINES = {"omnivoice": "omni", "zonos": "zonos", "higgs": "higgs"}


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


def _match(
    left: Sequence[Chapter],
    right: Sequence[Chapter],
    langs: Sequence[str],
    encoder: Encoder | None,
    progress: Progress,
) -> tuple[list[Chapter], int, int]:
    """Match the text of two editions and keep the chapters of the first.

    Returns:
        The chapters, the length of the matched text and the length of all text.
    """
    from bisect import bisect_right
    from itertools import accumulate, groupby

    from . import bitext

    sides, starts = [], []
    for chapters in (left, right):
        lines: list[str] = []
        first = []
        for c in chapters:
            first.append(len(lines))
            lines.extend(paragraphs(c))
        sides.append(bitext.split(lines))
        starts.append(first)
    x, y = sides
    if not x or not y:
        raise ValueError("Both editions need readable text.")

    def chapter(side: int, sentence: int) -> int:
        return bisect_right(starts[side], sides[side][sentence].paragraph) - 1

    lengths = [
        Counter(chapter(i, k) for k in range(len(s))) for i, s in enumerate(sides)
    ]
    borders = [
        dict(zip(accumulate(sizes.values(), initial=0), sizes.values()))
        for sizes in lengths
    ]
    links = []
    for a, b, c, d in bitext.match(
        x,
        y,
        encoder.embed if encoder else None,
        lambda n: progress(f"{n:.0%}"),
        (borders[0], borders[1]),
    ):
        # Recordings belong to a chapter, so its text must stay together.
        cuts = [k for k in range(a + 1, b) if chapter(0, k) != chapter(0, k - 1)]
        for start, stop in zip([a, *cuts], [*cuts, b]):
            links.append((start, stop, c, d))
            c = d
    firsts = list(accumulate((lengths[0][n] for n in range(len(left))), initial=0))
    groups: list[list[bitext.Link]] = [[] for _ in left]
    current = b = d = 0
    for whole, part in groupby(links, lambda x: x[1] > x[0] and x[3] > x[2]):
        run = list(part)
        if whole:
            for link in run:
                current = chapter(0, link[0])
                groups[current].append(link)
            _, b, _, d = run[-1]
            continue
        # Text found only in the second edition belongs to the chapter before it,
        # unless it opens the chapter there that continues after this run.
        after = run[-1][1], run[-1][3]
        opening = after[1]
        following = current
        if after[0] < len(x) and after[1] < len(y):
            following = chapter(0, after[0])
            there = chapter(1, after[1])
            if not d or chapter(1, d - 1) != there:
                opening = max(d, sum(lengths[1][n] for n in range(there)))
        places = {current: (b, d)}
        for i, j, k, m in run:
            if j > i:
                home = chapter(0, i)
            else:
                home = following if k >= opening else current
            p, q = places.get(home, (firsts[home], opening))
            link = (p, p, k, m) if i == j else (i, j, q, q)
            places[home] = link[1], link[3]
            groups[home].append(link)
    result = []
    matched = 0
    for original, group in zip(left, groups):
        if not group:
            continue
        rows: list[Row] = []
        paragraph = -1
        for a, b, c, d in bitext.rows(group, x, y):
            starting = b == a or x[a].paragraph != paragraph
            paragraph = x[b - 1].paragraph if b > a else paragraph
            row = [bitext.join(x[a:b]), bitext.join(y[c:d]), starting]
            rows.append(row)
            if row[0] and row[1]:
                matched += len(row[0]) + len(row[1])
        sources = [(0, original)]
        title = original["title"]
        # The other recording fits only if the same text forms a chapter there.
        c = min((k for _, _, k, m in group if m > k), default=0)
        d = max((m for _, _, k, m in group if m > k), default=0)
        if d > c:
            k = chapter(1, c)
            whole = c == 0 or chapter(1, c - 1) != k
            whole &= d == len(y) or chapter(1, d) != k
            if whole and chapter(1, d - 1) == k:
                sources.append((1, right[k]))
        # Name the chapter there that shares most of the text with this one.
        inside = Counter(
            chapter(1, n) for i, j, k, m in group if j > i for n in range(k, m)
        )
        if inside:
            k, count = inside.most_common(1)[0]
            if 2 * count > max(lengths[1][k], inside.total()):
                title += " / " + right[k]["title"]
        timings = {}
        audio: dict[str, str] = {}
        for side, source in sources:
            audio.update(source["audio"])
            cues = remap_times(source, rows, side, langs[side])
            if cues:
                timings[langs[side]] = cues
        result.append(
            {"title": title, "rows": rows, "audio": audio, "timings": timings}
        )
    total = sum(len(s.text) for side in sides for s in side)
    return result, min(matched, total), total


def pair(
    a: Book,
    b: Book,
    mapping: Sequence[tuple[int, Chapter]] | None = None,
    semantic: bool = False,
    progress: Progress = lambda message: None,
) -> Book:
    """Combine two single-language editions into a bilingual book.

    Sentences are matched in order, so the editions may break paragraphs and mark
    dialogue differently. All text of both editions is kept.

    Args:
        a: First edition. The result follows its chapters and paragraphs.
        b: Second edition, in another language.
        mapping: Chapter index in ``a`` with the matching chapter of ``b``.
            Pass None to match the whole text.
        semantic: Compare meaning as well as names and length.
        progress: Receives status messages.

    Raises:
        ValueError: If the languages do not fit or an edition has no text.
    """
    if len(a["langs"]) != 1 or len(b["langs"]) != 1 or a["langs"] == b["langs"]:
        raise ValueError("Choose two single-language editions in different languages.")
    parts = [(a["chapters"], b["chapters"])]
    if mapping is not None:
        parts = [([a["chapters"][i]], [right]) for i, right in mapping]
    # Check every selection before spending time running the encoder.
    for n, sides in enumerate(parts, 1):
        if not all(any(row[0].strip() for c in s for row in c["rows"]) for s in sides):
            raise ValueError(
                f"Match {n} has a chapter without text. Choose other chapters."
                if mapping
                else "Both editions need readable text."
            )
    encoder = None
    if semantic:
        from .matching import Encoder

        progress("Loading multilingual MiniLM…")
        encoder = Encoder()
    chapters = []
    matched = total = 0
    langs = a["langs"] + b["langs"]
    for n, (left, right) in enumerate(parts, 1):
        label = f"Matching chapter {n} of {len(parts)}" if mapping else "Matching text"
        progress(label)
        found, good, size = _match(
            left, right, langs, encoder, lambda share: progress(f"{label} · {share}")
        )
        chapters.extend(found)
        matched += good
        total += size
    return {
        "title": a["title"] + " / " + b["title"],
        "author": a.get("author", ""),
        "langs": langs,
        "chapters": chapters,
        "note": f"{matched / max(1, total):.0%} of the text matched · " + b["title"],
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


def primary_first(book: Book, lang: str) -> Book:
    """Swap the columns of a bilingual book so that ``lang`` comes first.

    Books with synchronized EPUB audio stay as they are, because the audio clips
    belong to the first column.
    """
    rows = [row for c in book["chapters"] for row in c["rows"]]
    if book["langs"][0].split("-")[0] != lang and not any(len(r) > 3 for r in rows):
        book["langs"].reverse()
        for r in rows:
            r[0], r[1] = r[1], r[0]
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


def spoken_chapters(
    chapters: Sequence[tuple[int, Chapter]],
    side: int,
    lang: str,
    engine: str,
    voice: str,
    program: str,
    folder: Path,
    progress: Progress,
    finished: Callable[[], object],
) -> None:
    """Record chapters in one go with one of the engines for live reading.

    Args:
        chapters: Each with its number.
        side: Which text of each row to read.
        lang: The language of this text.
        engine: A key of ``ENGINES``.
        voice: As in ``generate``.
        program: Book2Speech command.
        folder: Where recordings are kept.
        progress: Receives status messages.
        finished: Called after each chapter has its recording.
    """
    clips: list[Path] = []
    if voice.startswith("@"):
        clip = narrators.saved().get(voice[1:])
        if not clip:
            raise ValueError(f"There is no narrator called {voice[1:]}.")
        clips = [clip, *narrators.recordings(voice[1:]).values()]
    waiting = []

    def attach(chapter: Chapter, target: Path) -> None:
        cues = json.loads(target.with_suffix(".json").read_bytes())
        chapter["audio"][lang] = target.as_uri()
        chapter.setdefault("timings", {})[lang] = cues
        finished()

    for number, chapter in chapters:
        lines = [row[side] for row in chapter["rows"]]
        parts: list[Any] = [lines, engine, lang, voice, "spoken-v1"]
        if clips:
            # They may be recorded again.
            parts.append([p.stat().st_mtime_ns for p in clips])
        key = hashlib.sha256(json.dumps(parts).encode()).hexdigest()
        output = folder / key
        output.mkdir(exist_ok=True)
        target = output / ("chapter.mp3" if shutil.which("ffmpeg") else "chapter.wav")
        if target.is_file() and target.with_suffix(".json").is_file():
            attach(chapter, target)
        else:
            waiting.append((number, chapter, target, lines))
    if not waiting:
        return
    # Too long for a command line.
    source = waiting[0][2].with_name("lines.json")
    work = [(str(target), lines) for _, _, target, lines in waiting]
    source.write_text(json.dumps(work, ensure_ascii=False), encoding="utf-8")
    request = {
        "action": "record",
        "engine": ENGINES[engine],
        "voice": voice,
        "lang": lang.split("-")[0],
        "source": str(source),
    }

    def chapter_finished() -> None:
        _, chapter, target, _ = waiting.pop(0)
        attach(chapter, target)

    narrators.ask(
        program,
        request,
        lambda text: progress(f"Chapter {waiting[0][0]} · {text}"),
        chapter_finished,
    )


def generate(
    book: Book,
    lang: str,
    program: str,
    engine: str,
    voice: str,
    progress: Progress,
    selected: Collection[int] | None = None,
    finished: Callable[[], object] = lambda: None,
) -> Book:
    """Narrate chapters with Book2Speech and attach the recordings.

    Args:
        book: Shelf book, changed in place.
        lang: Language to read aloud.
        program: Book2Speech command. Empty searches PATH.
        engine: ``timed`` for Kokoro with word times, ``kokoro`` or a key of
            ``ENGINES``.
        voice: Kokoro voice ID, OmniVoice style, name of a voice that comes with
            the engine, or ``@`` and the name of a saved narrator. Empty uses
            the default.
        progress: Receives status messages.
        selected: Zero-based chapters to narrate. None means all.
        finished: Called after each chapter has its recording.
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
    chapters = [
        (i, c)
        for i, c in enumerate(book["chapters"], 1)
        if selected is None or i - 1 in selected
    ]
    if engine in ENGINES:
        progress(f"Generating {lang.upper()} audio…")
        spoken_chapters(
            chapters, side, lang, engine, voice, program, folder, progress, finished
        )
        return book
    for i, c in chapters:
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
            finished()
            continue
        text = "\n\n".join(r[side] for r in c["rows"])
        parts = [text, engine, lang, voice]
        key = hashlib.sha256(json.dumps(parts).encode()).hexdigest()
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
                "--lang-code",
                accent(lang, voice),
            ]
            if voice:
                cmd.extend(["--voice", voice])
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
        finished()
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
