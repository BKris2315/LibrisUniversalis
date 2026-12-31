import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from libris.reader import prepare, seconds
from tools.jekyll import align


class ReaderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def book(self):
        shelf = json.loads((self.root / "library.json").read_text(encoding="utf-8"))
        return shelf["books"][shelf["current"]]

    def test_html_and_manifest(self):
        html = (
            Path(__file__).resolve().parents[1] / "examples/story.en-es.bilingual.html"
        )
        manifest = self.root / "manifest.json"
        track = self.root / "one.mp3"
        track.write_bytes(b"placeholder")
        manifest.write_text(json.dumps({"chapters": [{"file": "one.mp3"}]}))
        prepare(html, library=self.root, manifest=manifest, narration="es")
        prepare(html, library=self.root)
        c = self.book()["chapters"][0]
        self.assertEqual(self.book()["langs"], ["en", "es"])
        self.assertEqual(c["audio"]["es"], track.as_uri())
        self.assertEqual([x[2] for x in c["rows"]], [True, False, True])
        manifest.write_text('{"chapters":[]}')
        with self.assertRaises(ValueError):
            prepare(html, library=self.root, manifest=manifest)

    def test_text_safety(self):
        path = self.root / "example.txt"
        path.write_text("A </script><script>alert(1)</script> book.")
        output = prepare(path, library=self.root)
        self.assertNotIn("<script>alert", output.read_text(encoding="utf-8"))
        self.assertEqual(self.book()["lookup"], "es")

    def test_media_overlays(self):
        path = self.root / "guided.epub"
        with ZipFile(path, "w") as z:
            z.writestr(
                "META-INF/container.xml",
                '<container xmlns="urn:container"><rootfiles><rootfile full-path="Book/content.opf"/></rootfiles></container>',
            )
            z.writestr(
                "Book/content.opf",
                """<package xmlns="urn:opf">
            <metadata><title>Guided</title><language>es</language></metadata>
            <manifest><item id="text" href="Text/one.xhtml" media-overlay="sync"/>
            <item id="sync" href="Sync/one.smil"/></manifest>
            <spine><itemref idref="text"/></spine></package>""",
            )
            z.writestr(
                "Book/Text/one.xhtml",
                '<html xmlns="urn:xhtml"><body><h1>Uno</h1><p><span id="s1">El <i>sol</i>.</span><span id="s2">Fin.</span></p></body></html>',
            )
            z.writestr(
                "Book/Sync/one.smil",
                """<smil xmlns="urn:smil"><body><seq>
            <par><text src="../Text/one.xhtml#s1"/><audio src="../a%201.mp3" clipBegin="0:00:01.5" clipEnd="2s"/></par>
            <par><text src="../Text/one.xhtml#s2"/><audio src="../a%201.mp3" clipBegin="2s" clipEnd="3100ms"/></par>
            </seq></body></smil>""",
            )
            z.writestr("Book/a 1.mp3", b"example")
        prepare(path, target="en", library=self.root)
        rows = self.book()["chapters"][0]["rows"]
        self.assertEqual(rows[0][0], "El sol.")
        self.assertEqual(rows[0][3][1:], [1.5, 2])
        self.assertEqual(rows[1][3][1:], [2, 3.1])
        self.assertEqual((self.root / rows[0][3][0]).read_bytes(), b"example")
        self.assertEqual(self.book()["lookup"], "en")
        with patch("libris.models.transformer", return_value=lambda text: "Translated"):
            prepare(path, target="en", model="opus", library=self.root)
        translated = self.book()["chapters"][0]["rows"]
        self.assertEqual(translated[0][1], "Translated")
        self.assertEqual(translated[0][3], rows[0][3])
        with self.assertRaises(ValueError):
            seconds("NaN")

    def test_paragraph_alignment(self):
        a, b = ["one", "two three"], ["uno", "dos", "tres"]
        rows = align(a, b)
        for i, original in enumerate([a, b]):
            self.assertEqual("\n\n".join(r[i] for r in rows), "\n\n".join(original))
