"""Read prose and render editions from the same ordered translation pairs."""

import re
import shutil
import subprocess
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

import pysbd
from bs4 import BeautifulSoup

INPUTS = ["txt", "doc", "docx", "docs", "rtf", "epub", "mobi", "azw3", "pdf"]
OUTPUTS = ["epub", "html", "txt", "docx", "rtf"]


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
        raise RuntimeError(process.stderr.decode(errors="replace")[-1500:])
    return process.stdout


def paragraphs(path):
    fmt = path.suffix.lower()[1:]
    if fmt not in INPUTS:
        raise ValueError(f"Unsupported input. Choose from {', '.join(INPUTS)}")
    if fmt == "txt":
        yield from path.read_text(encoding="utf-8-sig").splitlines()
        return
    if fmt == "pdf":
        from pypdf import PdfReader

        with path.open("rb") as stream:
            for page in PdfReader(stream).pages:
                yield from re.split(r"\n\s*\n", page.extract_text() or "")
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
        for tag in soup.find_all(
            [
                "p",
                "h1",
                "h2",
                "h3",
                "h4",
                "h5",
                "h6",
                "li",
                "td",
                "th",
                "pre",
                "dt",
                "dd",
                "figcaption",
            ]
        ):
            if not tag.find(["p", "h1", "h2", "h3", "h4", "h5", "h6", "pre", "li"]):
                yield tag.get_text()


def sentences(path, source):
    lang = source if source in pysbd.languages.LANGUAGE_CODES else "en"
    splitter = pysbd.Segmenter(language=lang, clean=False)
    for paragraph in paragraphs(path):
        line = " ".join(paragraph.split())
        if line:
            yield from (s.strip() for s in splitter.segment(line) if s.strip())


CSS = """
body {max-width: 39em; margin: 3em auto; padding: 0 1em; color: #233339;
      font: 1.18em/1.55 Georgia, serif}
.pair {margin-bottom: 1.25em; break-inside: avoid; page-break-inside: avoid}
p {margin: 0 0 .25em}
.original {color: #476075; font-size: .92em; font-style: italic}
"""


def render(path, pairs, source, target, bilingual, title):
    fmt = path.suffix[1:]
    if fmt == "txt":
        rows = (f"{a}\n{b}" if bilingual else b for a, b in pairs)
        path.write_text("\n\n".join(rows) + "\n", encoding="utf-8")
        return
    body = []
    for original, translation in pairs:
        body.append('<div class="pair">')
        if bilingual:
            body.append(
                f'<p dir="auto"><span class="original" lang="{source}"><em>{escape(original)}</em></span></p>'
            )
        body.append(
            f'<p dir="auto"><span lang="{target}">{escape(translation)}</span></p></div>'
        )
    html = "".join(body)
    if fmt == "html":
        path.write_text(
            f'<!doctype html><html lang="{target}"><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{escape(title)}</title><style>{CSS}</style><body>{html}</body></html>",
            encoding="utf-8",
        )
    else:
        args = [converter("pandoc"), "-f", "html", "-o", path, "-M", f"lang={target}"]
        if fmt == "epub":
            css = path.with_suffix(".css")
            css.write_text(CSS, encoding="utf-8")
            args.extend(["--css", css, "-M", f"title={title}"])
        run(args, html.encode())
