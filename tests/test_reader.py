import json
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from libris.reader import dictionary, prepare, seconds, set_meaning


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

    def test_demo_book_keeps_all_text(self):
        from tools import jekyll

        def fetch(path, url, checksum=None):
            releases = [{"platform": "src", "URL": "", "checksum": ""}]
            names = ("eng-spa", "spa-eng")
            path.write_text(
                json.dumps([{"name": n, "releases": releases} for n in names])
            )
            return path

        a, b = ["One came.", "Two went. Three stayed."], ["Uno.", "Dos.", "Tres."]
        with (
            patch.object(jekyll, "fetch", fetch),
            patch.object(jekyll, "dictionary", return_value={}),
            patch.object(jekyll, "texts", return_value=[(("One", a), ("Uno", b))]),
        ):
            jekyll.install(self.root, self.root, False)
        rows = self.book()["chapters"][0]["rows"]
        for i, original in enumerate([a, b]):
            text = " ".join(r[i] for r in rows if r[i])
            self.assertEqual(text.split(), " ".join(original).split())

    def test_native_epub_spine_and_deferred_sentences(self):
        from libris import catalog, reader

        path = self.root / "simple.epub"
        with ZipFile(path, "w") as z:
            z.writestr(
                "META-INF/container.xml",
                '<container><rootfile full-path="Book/content.opf"/></container>',
            )
            z.writestr(
                "Book/content.opf",
                """<package><manifest>
                <item id="b" href="b.xhtml"/><item id="a" href="a.xhtml"/>
                </manifest><spine><itemref idref="a"/><itemref idref="b"/></spine></package>""",
            )
            z.writestr(
                "Book/a.xhtml",
                '<html xmlns="http://www.w3.org/1999/xhtml"><body><h1>One</h1><p>Hello <em>world</em>.<br/>Good morning.</p></body></html>',
            )
            z.writestr(
                "Book/b.xhtml",
                "<html><body><blockquote>Another <span>line</span>.</blockquote></body></html>",
            )
        with (
            patch("libris.books._blocks", side_effect=AssertionError),
            patch("libris.books.sentence_splitter", side_effect=AssertionError),
        ):
            b = reader.load_book(path, "en", "es", self.root)
        c = b["chapters"][0]
        self.assertEqual(c["title"], "One")
        self.assertEqual(
            [r[0] for r in c["rows"]], ["Hello world. Good morning.", "Another line."]
        )
        c["timings"] = {"en": [[1, 0, 2, 2]]}
        with patch("libris.models.transformer", return_value=lambda line: "Hola"):
            catalog.translate(b, "es", "opus", "cpu", None, lambda text: None)
        self.assertEqual([r[2] for r in c["rows"]], [True, False, True])
        self.assertEqual(c["timings"]["en"], [[1, 1, 0, 2]])

    def test_pdf_native_and_fallback(self):
        from libris import books

        path = self.root / "test.pdf"
        path.touch()
        with (
            patch("libris.books.shutil.which", return_value="/bin/pdftotext"),
            patch("libris.books.subprocess.run") as run,
            patch("pypdf.PdfReader") as fallback,
        ):
            run.return_value.returncode = 0
            run.return_value.stdout = b"First.\fLast."
            self.assertEqual(list(books.pdf_pages(path)), ["First.", "Last."])
            fallback.assert_not_called()
            run.return_value.stdout = b" "
            fallback.return_value.pages = []
            self.assertEqual(list(books.pdf_pages(path)), [])
            fallback.assert_called_once()

    def test_index_reuse_and_refresh(self):
        from libris import reader

        text = self.root / "sample.txt"
        text.write_text("A page.")
        index = prepare(text, library=self.root)
        with patch("libris.reader._write_index", side_effect=AssertionError):
            self.assertEqual(reader.shelf_index(self.root), index)
        index.unlink()
        self.assertIn(
            "A page.", reader.shelf_index(self.root).read_text(encoding="utf-8")
        )


class DictionaryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def archive(self, name, entries):
        """Write a FreeDict archive and read it back."""
        from xml.sax.saxutils import escape

        text = "".join(
            f"<entry><form><orth>{escape(head)}</orth></form><sense>"
            + "".join(
                f'<cit type="trans"><quote>{escape(x)}</quote></cit>' for x in meanings
            )
            + "</sense></entry>"
            for head, meanings in entries
        )
        source = self.root / f"{name}.tei"
        source.write_text(
            f'<TEI xmlns="http://www.tei-c.org/ns/1.0">{text}</TEI>', encoding="utf-8"
        )
        path = self.root / f"{name}.tar.xz"
        with tarfile.open(path, "w:xz") as tar:
            tar.add(source, f"{name}/{name}.tei")
        return dictionary(path)

    def test_english_to_hungarian(self):
        words = self.archive(
            "eng-hun",
            [
                ("House", ["nézõtér", "ház", "ház"]),
                ("home", ["ház"]),
                ("to begin, began, begun", ["elkezd"]),
                ("wolf, wolves", ["farkas"]),
                ("fire", ["tûz"]),
                ("many", [f"jelentés{i}" for i in range(20)]),
                ("empty", []),
            ],
        )
        # The common translation comes first, and old accents are repaired.
        self.assertEqual(words["house"], ["ház", "nézőtér"])
        self.assertEqual(words["begin"], ["elkezd"])
        self.assertEqual(words["wolf"], ["farkas"])
        self.assertEqual(words["fire"], ["tűz"])
        self.assertEqual(len(words["many"]), 12)
        self.assertNotIn("empty", words)
        self.assertIn("te", words["you"])

    def test_hungarian_to_english(self):
        words = self.archive(
            "hun-eng",
            [("tûz", ["fire"]), ("Kezd", ["to begin, began, begun"]), ("te", ["thou"])],
        )
        self.assertEqual(words["tűz"], ["fire"])
        self.assertEqual(words["kezd"], ["to begin"])
        self.assertCountEqual(words["te"], ["thou", "you"])

    def test_other_languages_stay_as_they_are(self):
        meanings = [f"larga traducción {i}" for i in range(9)] + ["a"]
        words = self.archive(
            "eng-fra", [("House", meanings), ("to be, been", ["hôtel", "sûr"])]
        )
        self.assertEqual(
            words, {"house": meanings[:8], "to be, been": ["hôtel", "sûr"]}
        )

    def test_meaning_language(self):
        def shelf():
            return json.loads((self.root / "library.json").read_bytes())

        set_meaning(self.root, "")
        self.assertEqual(shelf().get("meaning", ""), "")
        text = self.root / "sample.txt"
        text.write_text("A page.")
        prepare(text, library=self.root)
        books = shelf()["books"]
        set_meaning(self.root, "hu")
        self.assertEqual((shelf()["meaning"], shelf()["books"]), ("hu", books))
        self.assertIn(
            '"meaning":"hu"', (self.root / "index.html").read_text(encoding="utf-8")
        )
        prepare(text, library=self.root)
        self.assertEqual(shelf()["meaning"], "hu")
