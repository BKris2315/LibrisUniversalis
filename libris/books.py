"""Extract ordered paragraphs and heading levels from book files."""

from __future__ import annotations

import re
import shutil
import subprocess
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

import pysbd
from bs4 import BeautifulSoup

INPUTS = ["txt", "doc", "docx", "docs", "rtf", "epub", "mobi", "azw3", "pdf"]
CALIBRE_OUTPUTS = ("pdf", "mobi", "azw3")
OUTPUTS = ["epub", "html", "txt", "docx", "rtf", *CALIBRE_OUTPUTS]


def converter(name: str) -> str:
    """Return the path of Pandoc or an installed Calibre tool."""
    if name == "pandoc":
        import pypandoc

        return pypandoc.get_pandoc_path()
    path = shutil.which(name)
    if path:
        return path
    raise RuntimeError(f"Install Calibre and put {name} on PATH for this format.")


def run(args: Sequence[str | Path], data: bytes | None = None) -> bytes:
    """Run a converter and return its output.

    Raises:
        RuntimeError: With the end of the error output if the command fails.
    """
    process = subprocess.run(args, input=data, capture_output=True, check=False)
    if process.returncode:
        raise RuntimeError(
            (process.stderr or process.stdout).decode(errors="replace")[-1500:]
            or f"{args[0]} failed with exit code {process.returncode}"
        )
    return process.stdout


HEADINGS = {f"h{level}": level for level in range(1, 7)}


@dataclass(frozen=True)
class Metadata:
    """Title and author of a book."""

    title: str
    author: str = ""


def metadata(path: Path) -> Metadata:
    """Read title and author from an EPUB, or use the file name."""
    if path.suffix.lower() == ".epub":
        with ZipFile(path) as archive:
            for name in archive.namelist():
                if not name.lower().endswith(".opf"):
                    continue
                try:
                    package = ElementTree.fromstring(archive.read(name))
                except ElementTree.ParseError:
                    continue
                title = package.findtext(".//{*}metadata/{*}title")
                author = package.findtext(".//{*}metadata/{*}creator")
                if title or author:
                    return Metadata(title or path.stem, author or "")
    return Metadata(path.stem)


def pdf_blocks(pages: Iterable[str]) -> Iterator[tuple[str, int]]:
    """Recognize chapter headings at page starts and rejoin wrapped lines."""
    pending = []
    for page in pages:
        lines = [line.rstrip() for line in page.splitlines() if line.strip()]
        if not lines:
            continue
        i = int(
            bool(re.fullmatch(r"[IVXLCDM]+\.\s*kötet", lines[0].strip(), re.IGNORECASE))
        )
        if len(lines) > i and re.fullmatch(
            r"(?:[\w.-]+ fejezet|előszó|tartalomjegyzék|chapter [\w.-]+|prologue|epilogue)",
            lines[i].strip(),
            re.IGNORECASE,
        ):
            if pending:
                yield " ".join(pending), 0
                pending = []
            i += 1
            if (
                len(lines) > i
                and lines[i].strip().isupper()
                and len(lines[i].strip()) < 90
            ):
                i += 1
            yield " · ".join(x.strip() for x in lines[:i]), 1
            lines = lines[i:]
        for line in lines:
            text = line.strip()
            if pending and (
                line.startswith("  ")
                or text.startswith(("– ", "— "))
                or pending[-1].endswith((".", "!", "?", "”"))
            ):
                yield " ".join(pending), 0
                pending = []
            pending.append(text)
    if pending:
        yield " ".join(pending), 0


def pdf_pages(path: Path) -> Iterator[str]:
    """Yield the text of each page, preferring Poppler over pypdf."""
    # Poppler extracts the entire document in one native pass.
    if tool := shutil.which("pdftotext"):
        try:
            data = subprocess.run(
                [tool, "-layout", "-enc", "UTF-8", str(path.resolve()), "-"],
                capture_output=True,
            )
            if data.returncode == 0 and data.stdout.strip():
                yield from data.stdout.decode("utf-8").split("\f")
                return
        except (OSError, UnicodeDecodeError):
            pass
    from pypdf import PdfReader

    with path.open("rb") as stream:
        for page in PdfReader(stream).pages:
            text = page.extract_text(
                extraction_mode="layout", layout_mode_strip_rotated=False
            )
            yield text if text.strip() else page.extract_text()


def _blocks(path: Path) -> Iterator[tuple[str, int]]:
    """Yield text blocks with their heading level, 0 for body text."""
    fmt = path.suffix.lower()[1:]
    if fmt not in INPUTS:
        raise ValueError(f"Unsupported input. Choose from {', '.join(INPUTS)}")
    if fmt == "txt":
        text = path.read_text(encoding="utf-8-sig").strip()
        # A blank line separates paragraphs in hard-wrapped plain text.
        chunks = re.split(r"\n[ \t]*\n+", text)
        for part in chunks if len(chunks) > 1 else text.splitlines():
            yield part, 0
        return
    if fmt == "pdf":
        yield from pdf_blocks(pdf_pages(path))
        return
    with TemporaryDirectory() as folder:
        if fmt in ("azw3", "mobi"):
            epub = Path(folder) / "book.epub"
            run([converter("ebook-convert"), path, epub])
            path, fmt = epub, "epub"
        if fmt == "doc":
            # Use a private LibreOffice profile so an open GUI cannot intercept conversion.
            office = shutil.which("soffice") or shutil.which("libreoffice")
            if not office:
                raise RuntimeError(
                    "Install LibreOffice and put soffice on PATH for DOC."
                )
            run(
                [
                    office,
                    "-env:UserInstallation=" + (Path(folder) / "profile").as_uri(),
                    "--headless",
                    "--convert-to",
                    "docx",
                    "--outdir",
                    folder,
                    path,
                ]
            )
            path, fmt = Path(folder) / (path.stem + ".docx"), "docx"
        html = run(
            [
                converter("pandoc"),
                "-f",
                "docx" if fmt == "docs" else fmt,
                "-t",
                "html",
                "--wrap=none",
                path,
            ]
        )
        soup = BeautifulSoup(html.decode(), "html.parser")
        for br in soup.find_all("br"):
            br.replace_with(" ")
        elements = ["p", *HEADINGS, "li", "td", "th", "pre", "dt", "dd", "figcaption"]
        for tag in soup.find_all(elements):
            if not tag.find(["p", *HEADINGS, "pre", "li"]):
                yield tag.get_text(), HEADINGS.get(tag.name, 0)


@dataclass(frozen=True)
class Paragraph:
    """Sentences of one paragraph and its heading level, 0 for body text."""

    sentences: tuple[str, ...]
    heading: int = 0


def paragraphs(path: Path) -> Iterator[str]:
    """Yield the text blocks of a book without heading levels."""
    for text, _ in _blocks(path):
        yield text


def _sentences(text: str, splitter: pysbd.Segmenter) -> Iterator[str]:
    """Split a paragraph, including the contents of long quotations."""
    for part in splitter.segment(text):
        sentence = part.strip()
        if not sentence:
            continue
        # A quotation may contain a full speech. pySBD protects the entire
        # quoted span, so segment its contents and restore the outer marks.
        if len(sentence) > 2 and sentence[0] + sentence[-1] in (
            "“”",
            "«»",
            '""',
            "‘’",
            "「」",
            "『』",
            "„“",
        ):
            inner = [s.strip() for s in splitter.segment(sentence[1:-1]) if s.strip()]
            if len(inner) > 1:
                inner[0] = sentence[0] + inner[0]
                inner[-1] += sentence[-1]
                yield from inner
                continue
        yield sentence


def sentence_splitter(source: str) -> pysbd.Segmenter:
    """Return a splitter for a language, using English rules as a fallback."""
    lang = source if source in pysbd.languages.LANGUAGE_CODES else "en"
    return pysbd.Segmenter(language=lang, clean=False)


def read_book(path: Path, source: str) -> Iterator[Paragraph]:
    """Yield the paragraphs of a book split into sentences."""
    splitter = sentence_splitter(source)
    for text, heading in _blocks(path):
        line = " ".join(text.split())
        if line:
            sentences = (line,) if heading else tuple(_sentences(line, splitter))
            if sentences:
                yield Paragraph(sentences, heading)


def sentences(path: Path, source: str) -> Iterator[str]:
    """Yield every sentence of a book in order."""
    for paragraph in read_book(path, source):
        yield from paragraph.sentences
