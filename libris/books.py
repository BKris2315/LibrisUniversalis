"""Extract ordered paragraphs and heading levels from book files."""

import re
import shutil
import subprocess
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


def converter(name):
    if name == "pandoc":
        import pypandoc

        return pypandoc.get_pandoc_path()
    path = shutil.which(name)
    if path:
        return path
    raise RuntimeError(f"Install Calibre and put {name} on PATH for this format.")


def run(args, data=None):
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
    title: str
    author: str = ""


def metadata(path):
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


def pdf_blocks(pages):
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


def pdf_pages(path, pdf):
    # Some Chromium-generated PDFs have text only in nested form objects.
    sample = pdf.pages[: min(4, len(pdf.pages))]
    if any(
        not p.extract_text(
            extraction_mode="layout", layout_mode_strip_rotated=False
        ).strip()
        and p.extract_text().strip()
        for p in sample
    ):
        if tool := shutil.which("pdftotext"):
            data = subprocess.run(
                [tool, "-layout", "-enc", "UTF-8", str(path), "-"], capture_output=True
            )
            if data.returncode == 0 and data.stdout.strip():
                yield from data.stdout.decode("utf-8").split("\f")
                return
    for page in pdf.pages:
        text = page.extract_text(
            extraction_mode="layout", layout_mode_strip_rotated=False
        )
        yield text if text.strip() else page.extract_text()


def _blocks(path):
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
        from pypdf import PdfReader

        with path.open("rb") as stream:
            yield from pdf_blocks(pdf_pages(path, PdfReader(stream)))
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
    sentences: tuple[str, ...]
    heading: int = 0


def paragraphs(path):
    for text, _ in _blocks(path):
        yield text


def _sentences(text, splitter):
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


def read_book(path, source):
    lang = source if source in pysbd.languages.LANGUAGE_CODES else "en"
    splitter = pysbd.Segmenter(language=lang, clean=False)
    for text, heading in _blocks(path):
        line = " ".join(text.split())
        if line:
            sentences = (line,) if heading else tuple(_sentences(line, splitter))
            if sentences:
                yield Paragraph(sentences, heading)


def sentences(path, source):
    for paragraph in read_book(path, source):
        yield from paragraph.sentences
