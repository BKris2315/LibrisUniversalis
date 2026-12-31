"""Write single-language and bilingual editions from translated passages."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from .books import CALIBRE_OUTPUTS, OUTPUTS, Metadata, converter, run

CSS = """
body {font-family: Georgia, serif; line-height: 1.48}
h1,h2,h3,h4,h5,h6 {text-align: left; line-height: 1.25; break-after: avoid;
                    margin: 1.6em 0 .9em}
h1 {font-size: 1.55em}
p {margin: 0 0 .9em; text-align: justify; text-indent: 0; orphans: 2; widows: 2}
.paragraph {margin: 0 0 1.45em}
.pair {margin: 0 0 .45em; break-inside: avoid; page-break-inside: avoid}
.pair p {margin: 0; text-align: justify}
.original {color: #476075; font-size: .94em; font-style: italic}
"""
SCREEN = """
body {max-width: 39em; margin: 2.5em auto; padding: 0 1.1em; color: #233339;
      background: #fffefb; font-size: 1.18em}
@media print {body {margin: 0; font-size: 11pt} h1 {break-before: page}}
"""


@dataclass(frozen=True)
class Passage:
    """One source paragraph as (original, translation) pairs, or a heading."""

    pairs: tuple[tuple[str, str], ...]
    heading: int = 0


def joined(passage: Passage, target: str) -> str:
    """Rejoin the translated side of a passage into running text."""
    separator = "" if target in {"zh", "ja"} else " "
    return separator.join(translated for _, translated in passage.pairs)


def heading_lines(passage: Passage, target: str, bilingual: bool) -> tuple[str, str]:
    """Return the original and translated heading; either may be empty."""
    return passage.pairs[0][0] if bilingual else "", joined(passage, target)


def inline(text: str) -> str:
    """Escape text and keep the breaks between paragraphs merged by pairing.

    The newlines around ``<br>`` let the reader recover the exact text on import.
    """
    return re.sub(r"\n(\n+)", r"\n<br>\1", escape(text))


def markup(
    passages: Iterable[Passage],
    source: str,
    target: str,
    bilingual: bool,
    *,
    line_breaks: bool = False,
) -> Iterator[str]:
    """Yield HTML blocks for an edition.

    Set ``line_breaks`` for formats that need each source paragraph kept as one
    paragraph with manual breaks between its rows.
    """

    def original(text: str) -> str:
        return f'<span class="original" lang="{source}"><em>{inline(text)}</em></span>'

    def translated(text: str) -> str:
        return f'<span lang="{target}">{inline(text)}</span>'

    for block in passages:
        if block.heading:
            first, second = heading_lines(block, target, bilingual)
            label = "<br>".join(
                part
                for part in (first and original(first), second and translated(second))
                if part
            )
            yield f"<h{block.heading}>{label}</h{block.heading}>"
        elif not bilingual:
            yield f'<p dir="auto">{translated(joined(block, target))}</p>'
        elif line_breaks:
            # Keep each source paragraph intact in RTF, with manual breaks between rows.
            rows = "<br>".join(
                part
                for a, b in block.pairs
                for part in (a and f"<em>{inline(a)}</em>", inline(b))
                if part
            )
            yield f"<p>{rows}</p>"
        else:
            yield '<div class="paragraph">'
            for a, b in block.pairs:
                yield (
                    '<div class="pair">'
                    f'<p dir="auto">{original(a)}</p>'
                    f'<p dir="auto">{translated(b)}</p></div>'
                )
            yield "</div>"


def word(
    path: Path,
    passages: Iterable[Passage],
    target: str,
    bilingual: bool,
    metadata: Metadata,
) -> None:
    """Write an edition as DOCX."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml import OxmlElement
    from docx.shared import Pt, RGBColor
    from docx.text.paragraph import Paragraph as WordParagraph

    doc = Document()
    doc.core_properties.title = metadata.title[:255]
    doc.core_properties.author = metadata.author[:255]
    normal = doc.styles["Normal"]
    normal.font.name = "Georgia"
    normal.font.size = Pt(11)
    normal.paragraph_format.line_spacing = 1.2
    normal.paragraph_format.space_after = Pt(12)
    body_end = doc.sections[-1]._sectPr

    def add(text: str = "") -> WordParagraph:
        # doc.add_paragraph() searches the whole document each time, which takes
        # minutes for a long bilingual book.
        element = OxmlElement("w:p")
        body_end.addprevious(element)
        paragraph = WordParagraph(element, doc)
        if text:
            paragraph.add_run(text)
        return paragraph

    for block in passages:
        if block.heading:
            first, second = heading_lines(block, target, bilingual)
            level = block.heading
            heading = add()
            heading.style = doc.styles[f"Heading {level}"]
            if first:
                heading.add_run(first + ("\n" if second else "")).italic = True
            heading.add_run(second)
        elif bilingual:
            for index, (source_text, translation) in enumerate(block.pairs):
                # Real paragraphs avoid stretched lines at breaks in justified text.
                for part in source_text.split("\n\n") if source_text else ():
                    original = add()
                    run_text = original.add_run(part)
                    run_text.italic = True
                    run_text.font.color.rgb = RGBColor.from_string("476075")
                    original.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                    original.paragraph_format.keep_with_next = True
                    original.paragraph_format.space_after = Pt(0)
                parts = translation.split("\n\n") if translation else []
                for n, part in enumerate(parts, 1):
                    translated = add(part)
                    translated.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                    if n < len(parts):
                        translated.paragraph_format.space_after = Pt(0)
                    elif index + 1 < len(block.pairs):
                        translated.paragraph_format.space_after = Pt(4)
        else:
            add(joined(block, target)).alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    doc.save(str(path))


def plain(passages: Iterable[Passage], target: str, bilingual: bool) -> str:
    """Return an edition as text with a blank line between source paragraphs."""
    blocks = []
    for block in passages:
        if bilingual:
            lines = [line for pair in block.pairs for line in pair if line]
            blocks.append("\n".join(lines).replace("\n\n", "\n"))
        else:
            blocks.append(joined(block, target))
    return "\n\n".join(blocks) + "\n"


def shelf_passages(book: dict[str, Any]) -> Iterator[Passage]:
    """Convert a bilingual shelf book, keeping each row's own translation."""
    for chapter in book["chapters"]:
        yield Passage(((chapter["title"], ""),), 1)
        pairs: list[tuple[str, str]] = []
        for original, translation, starts_paragraph, *_ in chapter["rows"]:
            if starts_paragraph and pairs:
                yield Passage(tuple(pairs))
                pairs = []
            pairs.append((original, translation))
        if pairs:
            yield Passage(tuple(pairs))


def export_book(book: dict[str, Any], path: Path) -> Path:
    """Write a paired or translated shelf book as one bilingual file.

    An existing file is replaced only after the new edition is complete.

    Raises:
        ValueError: If the book has one language or the format is unknown.
    """
    if len(book["langs"]) != 2:
        raise ValueError("Choose a bilingual book. Pair or translate this one first.")
    if path.suffix[1:] not in OUTPUTS:
        raise ValueError(f"Unknown output format: {path.suffix or path.name}")
    source, target = book["langs"]
    with TemporaryDirectory(dir=path.parent) as temp:
        draft = Path(temp) / path.name
        render(
            draft,
            list(shelf_passages(book)),
            source,
            target,
            True,
            Metadata(book["title"], book.get("author", "")),
        )
        draft.replace(path)
    return path


def render(
    path: Path,
    passages: Iterable[Passage],
    source: str,
    target: str,
    bilingual: bool,
    metadata: Metadata,
) -> None:
    """Write one edition in the format given by the suffix of ``path``."""
    fmt = path.suffix[1:]
    if fmt == "txt":
        path.write_text(plain(passages, target, bilingual), encoding="utf-8")
        return
    if fmt == "docx":
        word(path, passages, target, bilingual, metadata)
        return
    html = "\n".join(
        markup(
            passages,
            source,
            target,
            bilingual,
            line_breaks=fmt == "rtf",
        )
    )
    if fmt == "html":
        path.write_text(
            f'<!doctype html><html lang="{target}"><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<meta name="author" content="{escape(metadata.author)}">'
            f"<title>{escape(metadata.title)}</title><style>{CSS}{SCREEN}</style><body>{html}</body></html>",
            encoding="utf-8",
            newline="\n",  # Windows line endings would change text on import.
        )
        return
    pandoc = [converter("pandoc"), "-f", "html", "-M", f"lang={target}"]
    if fmt == "rtf":
        rtf = run([*pandoc, "--standalone", "-t", "rtf"], html.encode())
        # Delimit Unicode controls before the ASCII punctuation fallback.
        # Without the space Pandoc may drop the letter following a curly quote.
        rtf = re.sub(rb"""(\\u-?\d+)(?=["'-])""", rb"\1 ", rtf)
        path.write_bytes(rtf.replace(b"\\pard \\ql ", b"\\pard \\qj "))
        return
    if metadata.author:
        pandoc.extend(["-M", f"author={metadata.author}"])
    with TemporaryDirectory() as temp:
        css = Path(temp) / "book.css"
        css.write_text(CSS, encoding="utf-8")
        epub = path if fmt == "epub" else Path(temp) / "book.epub"
        run(
            [*pandoc, "--css", css, "-M", f"title={metadata.title}", "-o", epub],
            html.encode(),
        )
        if fmt in CALIBRE_OUTPUTS:
            args = [converter("ebook-convert"), epub, path, "--disable-font-rescaling"]
            if fmt == "pdf":
                args.extend(
                    [
                        "--paper-size",
                        "a5",
                        "--pdf-page-numbers",
                        "--pdf-no-cover",
                        "--pdf-default-font-size",
                        "15",
                        "--pdf-standard-font",
                        "serif",
                    ]
                )
                for side in ("left", "right", "top", "bottom"):
                    args.extend([f"--pdf-page-margin-{side}", "42"])
            run(args)
