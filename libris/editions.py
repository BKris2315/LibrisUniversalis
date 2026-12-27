"""Write paragraph-based books from shared sentence translations."""

import re
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

from .books import CALIBRE_OUTPUTS, converter, run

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


def joined(paragraph, translations, target):
    separator = "" if target in {"zh", "ja"} else " "
    return separator.join(translations[s] for s in paragraph.sentences)


def markup(paragraphs, translations, source, target, bilingual, *, line_breaks=False):
    def original(text):
        return f'<span class="original" lang="{source}"><em>{escape(text)}</em></span>'

    def translated(text):
        return f'<span lang="{target}">{escape(text)}</span>'

    for block in paragraphs:
        if block.heading:
            level = block.heading
            label = translated(joined(block, translations, target))
            if bilingual:
                label = original(block.sentences[0]) + "<br>" + label
            yield f"<h{level}>{label}</h{level}>"
        elif not bilingual:
            yield f'<p dir="auto">{translated(joined(block, translations, target))}</p>'
        elif line_breaks:
            # Keep each source paragraph intact in RTF, with manual breaks between rows.
            rows = "<br>".join(
                f"<em>{escape(s)}</em><br>{escape(translations[s])}"
                for s in block.sentences
            )
            yield f"<p>{rows}</p>"
        else:
            yield '<div class="paragraph">'
            for sentence in block.sentences:
                yield (
                    '<div class="pair">'
                    f'<p dir="auto">{original(sentence)}</p>'
                    f'<p dir="auto">{translated(translations[sentence])}</p></div>'
                )
            yield "</div>"


def word(path, paragraphs, translations, target, bilingual, metadata):
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, RGBColor

    doc = Document()
    doc.core_properties.title = metadata.title[:255]
    doc.core_properties.author = metadata.author[:255]
    normal = doc.styles["Normal"]
    normal.font.name = "Georgia"
    normal.font.size = Pt(11)
    normal.paragraph_format.line_spacing = 1.2
    normal.paragraph_format.space_after = Pt(12)
    for block in paragraphs:
        if block.heading:
            heading = doc.add_heading(level=block.heading)
            if bilingual:
                heading.add_run(block.sentences[0] + "\n").italic = True
            heading.add_run(joined(block, translations, target))
        elif bilingual:
            for index, sentence in enumerate(block.sentences):
                original = doc.add_paragraph()
                run_text = original.add_run(sentence)
                run_text.italic = True
                run_text.font.color.rgb = RGBColor.from_string("476075")
                original.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                original.paragraph_format.keep_with_next = True
                original.paragraph_format.space_after = Pt(0)
                translated = doc.add_paragraph(translations[sentence])
                translated.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                if index + 1 < len(block.sentences):
                    translated.paragraph_format.space_after = Pt(4)
        else:
            doc.add_paragraph(
                joined(block, translations, target)
            ).alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    doc.save(path)


def render(path, paragraphs, translations, source, target, bilingual, metadata):
    fmt = path.suffix[1:]
    if fmt == "txt":
        blocks = []
        for block in paragraphs:
            if bilingual:
                blocks.append(
                    "\n".join(f"{s}\n{translations[s]}" for s in block.sentences)
                )
            else:
                blocks.append(joined(block, translations, target))
        path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
        return
    if fmt == "docx":
        word(path, paragraphs, translations, target, bilingual, metadata)
        return
    html = "\n".join(
        markup(
            paragraphs,
            translations,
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
