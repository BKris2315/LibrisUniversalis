import json
import os
import shutil
import unittest
from importlib.util import find_spec
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from zipfile import ZipFile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bs4 import BeautifulSoup

from libris import books, models
from libris.core import Job, confirm_outputs, convert, output_paths

HAS_MODELS = find_spec("torch") and find_spec("transformers")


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
            if fmt in books.CALIBRE_OUTPUTS:
                continue
            with self.subTest(fmt=fmt):
                single, dual = convert(Job(self.book, "en", "es", fmt=fmt))

                def read(path):
                    if path.suffix == ".html":
                        return " ".join(
                            BeautifulSoup(
                                path.read_text(encoding="utf-8"), "html.parser"
                            )
                            .body.get_text(" ")
                            .split()
                        )
                    return " ".join(" ".join(books.paragraphs(path)).split())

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
    def test_paragraph_layout(self, loader):
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        loader.return_value = str.upper
        self.book.write_text(
            "Good morning.\nWelcome!\n\nGood morning.", encoding="utf-8"
        )
        single, dual = convert(Job(self.book, "en", "es", fmt="html"))
        html = BeautifulSoup(single.read_text(encoding="utf-8"), "html.parser")
        self.assertEqual(
            [p.text for p in html.select("p")],
            ["GOOD MORNING. WELCOME!", "GOOD MORNING."],
        )
        self.assertIn("text-align: justify", html.style.string)
        html = BeautifulSoup(dual.read_text(encoding="utf-8"), "html.parser")
        self.assertEqual(
            [len(p.select(".pair")) for p in html.select(".paragraph")], [2, 1]
        )
        self.assertEqual(
            [p.text for p in html.select(".paragraph")[0].select("p")],
            ["Good morning.", "GOOD MORNING.", "Welcome!", "WELCOME!"],
        )

        _, dual = convert(Job(self.book, "en", "es", fmt="txt"))
        self.assertEqual(
            dual.read_text(encoding="utf-8"),
            "Good morning.\nGOOD MORNING.\nWelcome!\nWELCOME!\n\nGood morning.\nGOOD MORNING.\n",
        )
        single, dual = convert(Job(self.book, "en", "es", fmt="docx"))
        self.assertEqual(len(Document(single).paragraphs), 2)
        ps = Document(dual).paragraphs
        self.assertEqual(ps[0].alignment, WD_ALIGN_PARAGRAPH.JUSTIFY)
        self.assertTrue(ps[0].paragraph_format.keep_with_next)
        self.assertIsNotNone(ps[1].paragraph_format.space_after)
        self.assertIsNone(ps[3].paragraph_format.space_after)

    @patch("libris.models.transformer")
    def test_rtf_punctuation(self, loader):
        text = "“Here’s the answer”—she said."
        self.book.write_text(text, encoding="utf-8")
        loader.return_value = str.upper
        single, _ = convert(Job(self.book, "en", "es", fmt="rtf"))
        self.assertEqual(" ".join(books.paragraphs(single)).strip(), text.upper())

    def test_dialogue_keeps_quotes_and_paragraph(self):
        speech = "“Keep the letter. I will visit Mr. Smith tomorrow. Will you wait?”"
        self.book.write_text(speech, encoding="utf-8")
        blocks = list(books.read_book(self.book, "en"))
        self.assertEqual(len(blocks), 1)
        self.assertEqual(len(blocks[0].sentences), 3)
        self.assertEqual(" ".join(blocks[0].sentences), speech)

    @patch("libris.models.transformer")
    def test_chapter_headings(self, loader):
        from docx import Document

        document = Document()
        document.add_heading("Part one", level=1)
        document.add_paragraph("One. Two.")
        document.add_heading("A & B", level=2)
        document.add_paragraph("Three.")
        source = self.book.with_suffix(".docx")
        document.save(source)
        loader.return_value = str.upper
        single, dual = convert(Job(source, "en", "es", fmt="html"))
        self.assertEqual(
            BeautifulSoup(single.read_text(), "html.parser").h2.text, "A & B"
        )
        page = BeautifulSoup(dual.read_text(), "html.parser")
        self.assertEqual(page.h1.get_text(" "), "Part one PART ONE")
        self.assertEqual(len(page.select(".paragraph")), 2)
        self.assertEqual(len(page.select(".pair")), 3)

    @patch("libris.models.transformer")
    def test_epub_book_structure(self, loader):
        source = self.book.with_suffix(".epub")
        books.run(
            [
                books.converter("pandoc"),
                "-f",
                "html",
                "-o",
                source,
                "-M",
                "title=Night train",
                "-M",
                "author=A. Writer",
            ],
            b"<h1>Departure</h1><p>Hello. Goodbye.</p><h1>Arrival</h1><p>Home.</p>",
        )
        loader.return_value = str.upper
        single, dual = convert(Job(source, "en", "es"))
        for path in (single, dual):
            self.assertEqual(
                books.metadata(path), books.Metadata("Night train", "A. Writer")
            )
            with ZipFile(path) as archive:
                chapters = [
                    BeautifulSoup(archive.read(p).decode(), "html.parser")
                    for p in archive.namelist()
                    if "/ch" in p and p.endswith(".xhtml")
                ]
                self.assertEqual(len(chapters), 2)
                self.assertIn("DEPARTURE", chapters[0].h1.text)
                self.assertIn("ARRIVAL", chapters[1].h1.text)
                if path == dual:
                    self.assertEqual(len(chapters[0].select(".paragraph .pair")), 2)
                else:
                    self.assertEqual(chapters[0].p.text, "HELLO. GOODBYE.")

    @patch("libris.books.shutil.which", return_value=None)
    @patch("libris.models.transformer")
    def test_missing_converter_before_translation(self, loader, _which):
        for fmt in ("pdf", "azw3", "mobi"):
            with self.assertRaisesRegex(RuntimeError, "Calibre"):
                convert(Job(self.book, "en", "es", fmt=fmt))
        loader.assert_not_called()

    @unittest.skipUnless(shutil.which("ebook-convert"), "Requires Calibre")
    @patch("libris.models.transformer")
    def test_calibre_exports(self, loader):
        loader.return_value = {
            "Good morning.": "Buenos días.",
            "Welcome!": "¡Bienvenido!",
        }.__getitem__
        for fmt in books.CALIBRE_OUTPUTS:
            with self.subTest(fmt=fmt):
                single, dual = convert(Job(self.book, "en", "es", fmt=fmt))
                for path, bilingual in ((single, False), (dual, True)):
                    content = " ".join(" ".join(books.paragraphs(path)).split())
                    self.assertIn("Buenos días.", content)
                    self.assertEqual("Good morning." in content, bilingual)
                    if bilingual:
                        self.assertIn(
                            "Good morning. Buenos días. Welcome! ¡Bienvenido!", content
                        )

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
            single.read_text(encoding="utf-8"), "Hola. Bienvenido.\n\nHola.\n"
        )
        with self.assertRaises(FileExistsError):
            convert(job)

    @patch("libris.models.transformer")
    def test_confirmation_only_covers_listed_files(self, load):
        job = Job(self.book, "en", "es", fmt="txt")
        first, second = output_paths(job)
        first.write_text("Old translation")
        approved = confirm_outputs(job, lambda paths: paths == (first,))

        def translate(line):
            second.write_text("Another job")
            return "Hola."

        load.return_value = translate
        with self.assertRaises(FileExistsError):
            convert(approved)
        self.assertEqual(first.read_text(), "Old translation")
        self.assertEqual(second.read_text(), "Another job")

    @patch("libris.models.transformer")
    @patch(
        "libris.jobs.run", new=lambda job, progress, cancelled: job.execute(progress)
    )
    def test_overwrite_dialog(self, load):
        from PySide6.QtCore import QSettings, QTimer

        from libris.gui import QApplication, Window

        app = QApplication.instance() or QApplication([])
        window = Window(
            QSettings(str(self.book.with_suffix(".ini")), QSettings.Format.IniFormat)
        )
        window.path.setText(str(self.book))
        window.formats.button(books.OUTPUTS.index("txt")).click()
        first, second = output_paths(Job(self.book, "en", "es", fmt="txt"))
        first.write_text("Old translation")
        messages = []

        def answer(accept):
            dialog = app.activeModalWidget()
            messages.append(dialog.informativeText())
            if accept:
                next(
                    button
                    for button in dialog.buttons()
                    if button.text() == "Overwrite"
                ).click()
            else:
                dialog.defaultButton().click()

        QTimer.singleShot(0, lambda: answer(False))
        window.start.click()
        self.assertIn(first.name, messages[0])
        self.assertNotIn(second.name, messages[0])
        self.assertIsNone(window.worker)
        load.assert_not_called()
        self.assertEqual(first.read_text(), "Old translation")
        self.assertFalse(second.exists())
        second.write_text("Old bilingual")
        load.return_value = lambda line: "Hola."
        QTimer.singleShot(0, lambda: answer(True))
        window.start.click()
        self.assertTrue(window.worker.wait(10000))
        app.processEvents()
        for path in (first, second):
            self.assertIn(path.name, messages[1])
            self.assertIn("Hola.", path.read_text())
        window.close()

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
    def test_ollama_diagnostics(self, opener):
        translate = models.server(Job(self.book, "en", "es", model="gemma-4b"))
        client = opener.return_value
        for error, expected in [
            (URLError(ConnectionRefusedError("refused")), "ollama serve"),
            (URLError(TimeoutError()), "timed out"),
            (
                HTTPError("local", 500, "memory", {}, BytesIO(b"out of memory")),
                "out of memory",
            ),
            (
                HTTPError(
                    "local",
                    404,
                    "missing",
                    {},
                    BytesIO(b'{"error":{"message":"model not found"}}'),
                ),
                "ollama pull translategemma:4b",
            ),
        ]:
            with self.subTest(expected=expected):
                client.open.side_effect = error
                with self.assertRaises(RuntimeError) as raised:
                    translate("Hello")
                self.assertIn(expected, str(raised.exception))
                if not expected.startswith("ollama pull"):
                    self.assertNotIn("ollama pull", str(raised.exception))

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

    def assert_no_gpu_memory(self, call, *args):
        import torch

        with self.assertRaises(RuntimeError) as raised:
            call(*args)
        # OutOfMemoryError is itself a RuntimeError, so check the message.
        message = str(raised.exception)
        self.assertTrue(
            message.startswith("Not enough free GPU memory for nllb-600m"), message
        )
        for hint in ("CPU", "smaller model", "ollama stop MODEL"):
            self.assertIn(hint, message)
        self.assertNotIn("Tried to allocate", message)
        self.assertIsInstance(raised.exception.__cause__, torch.cuda.OutOfMemoryError)

    @unittest.skipUnless(HAS_MODELS, "Requires model support")
    @patch("torch.cuda.is_available", return_value=True)
    @patch("transformers.AutoTokenizer")
    @patch("transformers.AutoModelForSeq2SeqLM")
    def test_gpu_memory_on_load(self, loader, _tokenizer, _cuda):
        import torch

        job = Job(self.book, "en", "es", model="nllb-600m", device="cuda")
        load = loader.from_pretrained
        for name, step in (("weights", load), ("device", load.return_value.to)):
            with self.subTest(step=name):
                step.side_effect = torch.cuda.OutOfMemoryError("Tried to allocate")
                self.assert_no_gpu_memory(models.transformer, job)
                step.side_effect = None

    @unittest.skipUnless(HAS_MODELS, "Requires model support")
    @patch("torch.cuda.is_available", return_value=True)
    @patch("transformers.AutoTokenizer")
    @patch("transformers.AutoModelForSeq2SeqLM")
    def test_gpu_memory_on_generate(self, loader, tokenizer, _cuda):
        import torch
        from transformers import BatchEncoding

        tokens = BatchEncoding({"input_ids": torch.ones((1, 3), dtype=torch.long)})
        tokenizer.from_pretrained.return_value.return_value.to.return_value = tokens
        model = loader.from_pretrained.return_value.to.return_value.eval.return_value
        model.generate.side_effect = torch.cuda.OutOfMemoryError("Tried to allocate")
        translate = models.transformer(
            Job(self.book, "en", "es", model="nllb-600m", device="cuda")
        )
        self.assert_no_gpu_memory(translate, "Hello")

    @patch("libris.models.transformer")
    @patch(
        "libris.jobs.run", new=lambda job, progress, cancelled: job.execute(progress)
    )
    def test_gui(self, load):
        from libris.gui import QApplication, Window

        app = QApplication.instance() or QApplication([])
        from PySide6.QtCore import QSettings

        settings = QSettings(
            str(self.book.with_suffix(".ini")), QSettings.Format.IniFormat
        )
        window = Window(settings)
        self.assertEqual(window.modes.checkedButton().text(), "DARK")
        window.modes.buttons()[0].click()
        self.assertEqual(settings.value("theme"), "light")
        second = Window(settings)
        self.assertEqual(second.modes.checkedButton().text(), "LIGHT")
        second.close()
        window.modes.buttons()[1].click()
        self.assertEqual(settings.value("theme"), "dark")
        window.path.setText(str(self.book))
        for fmt in ("pdf", "mobi", "azw3"):
            window.formats.button(books.OUTPUTS.index(fmt)).click()
            self.assertEqual(window.format_code(), fmt)
            self.assertIn("Calibre", window.format_hint.text())
        window.formats.button(books.OUTPUTS.index("txt")).click()
        load.return_value = lambda line: "Hola."
        window.start.click()
        self.assertTrue(window.worker.wait(10000))
        app.processEvents()
        self.assertIsNone(window.worker.error)
        self.assertTrue(window.worker.paths[1].is_file())
        self.assertTrue(window.form.isEnabled())
        window.close()
