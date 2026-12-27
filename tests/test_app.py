import json
import os
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from libris import books, models
from libris.core import Job, convert


class BookTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.book = Path(folder.name) / "test.txt"
        self.book.write_text("Good morning. Welcome!\nGood morning.", encoding="utf-8")

    @patch("libris.models.transformer")
    def test_formats(self, loader):
        loader.return_value = {
            "Good morning.": "Buenos días.",
            "Welcome!": "¡Bienvenido!",
        }.__getitem__
        for fmt in books.OUTPUTS:
            with self.subTest(fmt=fmt):
                single, dual = convert(Job(self.book, "en", "es", fmt=fmt))

                def read(path):
                    if path.suffix == ".html":
                        return books.BeautifulSoup(
                            path.read_text(encoding="utf-8"), "html.parser"
                        ).get_text(" ")
                    return " ".join(filter(None, books.paragraphs(path)))

                self.assertNotIn("Good morning", read(single))
                self.assertIn("Buenos días. ¡Bienvenido! Buenos días.", read(single))
                self.assertIn(
                    "Good morning. Buenos días. Welcome! ¡Bienvenido!", read(dual)
                )
                if fmt == "epub":
                    with ZipFile(dual) as archive:
                        content = b"".join(
                            archive.read(p)
                            for p in archive.namelist()
                            if p.endswith(".xhtml")
                        )
                        self.assertEqual(content.count(b'class="pair"'), 3)
                        self.assertIn(b'lang="en"', content)
                if fmt == "docx":
                    alias = dual.with_suffix(".docs")
                    alias.write_bytes(dual.read_bytes())
                    self.assertIn("Welcome!", list(books.paragraphs(alias)))

    @patch("libris.models.transformer")
    def test_resume_and_existing_files(self, load):
        job = Job(self.book, "en", "es", fmt="txt", resume=True)
        load.return_value.side_effect = ["Hola.", InterruptedError()]
        with self.assertRaises(InterruptedError):
            convert(job)
        self.assertFalse(self.book.with_suffix(".es.txt").exists())
        load.return_value.side_effect = ["Bienvenido."]
        single, _ = convert(job)
        self.assertEqual(
            single.read_text(encoding="utf-8"), "Hola.\n\nBienvenido.\n\nHola.\n"
        )
        with self.assertRaises(FileExistsError):
            convert(job)

    def test_invalid_input(self):
        with self.assertRaises(ValueError):
            convert(Job(self.book, "en", "en"))
        self.book.write_text(" ")
        with self.assertRaisesRegex(ValueError, "OCR"):
            convert(Job(self.book, "es", "en"))

    def test_long_text(self):
        text = "a" * 2500
        self.assertEqual(
            models.translate_full(text, str.upper).replace(" ", ""), text.upper()
        )

    @patch("libris.models.build_opener")
    def test_local_requests(self, opener):
        for model, port in (("gemma-4b", 11434), ("hy-mt3", 8080)):
            client = opener.return_value
            client.open.return_value = BytesIO(
                b'{"choices":[{"message":{"content":"Hola"}}]}'
            )
            translate = models.server(Job(self.book, "en", "es", model=model))
            self.assertEqual(translate("Hello"), "Hola")
            request = client.open.call_args.args[0]
            self.assertEqual(request.host, f"127.0.0.1:{port}")
            self.assertIn("Spanish", json.loads(request.data)["messages"][0]["content"])

    @patch("libris.models.transformer")
    def test_gui(self, load):
        from libris.gui import QApplication, Window

        app = QApplication.instance() or QApplication([])
        window = Window()
        window.path.setText(str(self.book))
        window.fmt.setCurrentIndex(window.fmt.findData("txt"))
        load.return_value = lambda line: "Hola."
        window.start.click()
        self.assertTrue(window.worker.wait(10000))
        app.processEvents()
        self.assertIsNone(window.worker.error)
        self.assertTrue(window.worker.paths[1].is_file())
        self.assertTrue(window.form.isEnabled())
        window.close()
