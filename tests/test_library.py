import io
import json
import os
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

from libris import catalog, live, reader

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

CSV = """Text#,Type,Issued,Title,Language,Authors,Subjects,LoCC,Bookshelves
43,Text,2000,Jekyll and Hyde,en,"Stevenson, Robert",Fiction,,
99,Text,2000,Another novel,es,"Stevenson, Robert",Other,,
62627,Text,2000,El caso extraño del Doctor Jekyll,es,"Stevenson, Robert",Fiction,,
"""


class CatalogTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for obj, key in [(catalog, "CACHE"), (reader, "LIBRARY")]:
            p = patch.object(obj, key, self.root)
            p.start()
            self.addCleanup(p.stop)
        (self.root / "pg.csv").write_text(CSV, encoding="utf-8")
        self.book = {
            "title": "Test",
            "langs": ["en"],
            "chapters": [{"title": "One", "rows": [["Hello.", "", True]], "audio": {}}],
        }

    def test_related_and_ranking(self):
        entries = catalog.gutenberg()
        self.assertEqual(catalog.matches(entries, "es", "extrano")[0][0], "62627")
        self.assertEqual(catalog.related(entries, "es", entries[0])[0][0], "62627")
        self.assertEqual(
            catalog.recording_score(
                {"url_text_source": "https://www.gutenberg.org/etext/43"}, "", "43"
            ),
            2,
        )
        self.assertEqual(
            catalog.recording_score(
                {
                    "title": "Other",
                    "url_text_source": "https://www.gutenberg.org/ebooks/430",
                },
                "Jekyll",
                "43",
            ),
            0,
        )

    def test_recording_and_cache(self):
        def feed(host):
            return io.BytesIO(
                f'<rss><channel><item><title>A</title><enclosure url="https://{host}/a.mp3"/></item></channel></rss>'.encode()
            )

        with (
            patch.object(catalog, "request", return_value=feed("wrong.example")),
            self.assertRaises(ValueError),
        ):
            catalog.tracks(10)
        with patch.object(catalog, "request", return_value=feed("www.archive.org")):
            track = catalog.tracks(10)[0]
        self.assertEqual(track, ("A", "https://archive.org/a.mp3"))
        response = io.BytesIO(b"audio")
        response.headers = {"Content-Length": "5"}
        with patch.object(catalog, "request", return_value=response) as fetch:
            for _ in range(2):
                catalog.attach_recording(self.book, "en", [(0, track)], lambda m: None)
        fetch.assert_called_once()
        self.assertIn("en", self.book["chapters"][0]["audio"])

    def test_word_tools(self):
        path = self.root / "words.dat"
        path.write_text(
            "UTF-8\nbook|1\n(noun)|volume|publication (generic term)\n",
            encoding="utf-8",
        )
        self.assertEqual(catalog.wordlist(path), {"book": ["volume"]})
        path = self.root / "words.json"
        path.write_text('{"Book":"libro"}')
        self.assertEqual(catalog.wordlist(path), {"book": ["libro"]})
        reader.publish(self.root, dictionaries={"en-es": catalog.wordlist(path)})
        reader.publish(self.root, dictionaries={"en-es": {}})
        self.assertNotIn(
            "en-es", json.loads((self.root / "library.json").read_bytes())["words"]
        )

    def test_book2speech(self):
        def stub(cmd, **kwargs):
            folder = Path(cmd[cmd.index("--output") + 1])
            self.assertEqual(cmd[cmd.index("--language") + 1], "en")
            with wave.open(str(folder / "a.wav"), "wb") as w:
                w.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
                w.writeframes(bytes(48))
            (folder / "manifest.json").write_text(
                '{"chapters":[{"file":"a.wav"},{"file":"a.wav"}]}'
            )
            return catalog.subprocess.CompletedProcess(cmd, 0)

        with patch("libris.catalog.subprocess.run", side_effect=stub) as run:
            for _ in range(2):
                catalog.generate(
                    self.book, "en", "book2speech", "kokoro", "", lambda m: None
                )
        run.assert_called_once()
        with wave.open(str(next(self.root.rglob("chapter.wav"))), "rb") as f:
            self.assertEqual(f.getnframes(), 48)

    def test_kokoro_language_and_voice(self):
        class Started(Exception):
            pass

        for lang, voice, code, expected in (
            ("en", "", "a", None),
            ("en", "bf_emma", "b", "bf_emma"),
            ("es", "", "e", "ef_dora"),
            ("zh", "zm_yunxi", "z", "zm_yunxi"),
        ):
            with (
                self.subTest(lang=lang, voice=voice),
                patch("libris.catalog.subprocess.run", side_effect=Started) as run,
            ):
                book = {**self.book, "langs": [lang]}
                with self.assertRaises(Started):
                    catalog.generate(
                        book, lang, "book2speech", "kokoro", voice, lambda m: None
                    )
                cmd = run.call_args.args[0]
                self.assertEqual(cmd[cmd.index("--lang-code") + 1], code)
                actual = cmd[cmd.index("--voice") + 1] if "--voice" in cmd else None
                self.assertEqual(actual, expected)
        for engine in ("kokoro", "timed"):
            with self.assertRaisesRegex(ValueError, "OmniVoice"):
                catalog.generate(
                    {**self.book, "langs": ["hu"]},
                    "hu",
                    "book2speech",
                    engine,
                    "",
                    lambda m: None,
                )

    def test_timed_narration_in_spanish(self):
        self.book["langs"] = ["en", "es"]
        self.book["chapters"][0]["rows"] = [["Hello.", "Hola.", True]]

        def stub(args, **kwargs):
            _, _, source, target, *options = args
            self.assertEqual(json.loads(Path(source).read_bytes()), ["Hola."])
            self.assertEqual(options, ["ef_dora", "e"])
            Path(target).write_bytes(b"audio")
            Path(target).with_suffix(".json").write_text("[[0, 0, 0, 1]]")
            process = MagicMock()
            process.__enter__.return_value = process
            process.stdout = ["chunk 1 of 1\n"]
            process.wait.return_value = 0
            return process

        with (
            patch.object(catalog, "interpreter", return_value="python"),
            patch("libris.catalog.subprocess.Popen", side_effect=stub),
        ):
            catalog.generate(
                self.book, "es", "book2speech", "timed", "", lambda m: None
            )
        chapter = self.book["chapters"][0]
        self.assertEqual(list(chapter["audio"]), ["es"])
        self.assertEqual(chapter["timings"], {"es": [[0, 0, 0, 1]]})

    @patch(
        "libris.jobs.run", new=lambda job, progress, cancelled: job.execute(progress)
    )
    def test_desktop_results(self):
        from libris.gui import QApplication, Window
        from libris.library import Library, Mapping

        app = QApplication.instance() or QApplication([])
        window = Window()
        dialog = Library(window)

        def wait():
            deadline = time.monotonic() + 8
            while dialog.busy() and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.005)
            self.assertFalse(dialog.busy())

        dialog.query.setText("43")
        dialog.search()
        wait()
        self.assertEqual(dialog.editions[0].count(), 1)
        with patch.object(
            catalog,
            "recordings",
            return_value=[
                {
                    "id": "1",
                    "title": "Jekyll",
                    "num_sections": 1,
                    "totaltime": "1:00",
                    "language": "Spanish",
                }
            ],
        ):
            dialog.related(0)
            wait()
        self.assertIn("62627", dialog.editions[1].item(0).text())
        self.assertEqual(dialog.recordings[1].count(), 1)
        preview = Mapping(
            dialog, self.book["chapters"], [("Intro", "a"), ("One", "b")], "Attach"
        )
        preview.right.setValue(2)
        self.assertEqual(preview.mapping, [(0, ("One", "b"))])
        preview.close()
        dialog.close()
        window.close()

    def test_in_window_navigation_and_continuous_option(self):
        from libris.gui import QApplication, Window
        from libris.library import Mapping

        app = QApplication.instance() or QApplication([])
        window = Window()
        window.open_reader()
        self.assertEqual(window.pages.currentIndex(), 1)
        self.assertIs(window.library.window(), window)
        dialog = Mapping(
            window.library,
            self.book["chapters"],
            self.book["chapters"],
            "Pair chapters",
        )
        self.assertTrue(dialog.continuous.isChecked())
        self.assertIsNone(dialog.mapping)
        dialog.continuous.setChecked(False)
        self.assertEqual(dialog.mapping, [(0, self.book["chapters"][0])])
        dialog.close()
        window.show_translator()
        self.assertEqual(window.pages.currentIndex(), 0)
        window.close()
        app.processEvents()

    @patch(
        "libris.jobs.run", new=lambda job, progress, cancelled: job.execute(progress)
    )
    def test_export_book_dialog(self):
        from PySide6.QtWidgets import QMessageBox

        from libris.gui import QApplication, Window
        from libris.library import Library

        app = QApplication.instance() or QApplication([])
        window = Window()
        dialog = Library(window)
        self.addCleanup(window.close)
        self.addCleanup(dialog.close)

        def export(name, chosen="", answer=QMessageBox.StandardButton.No):
            with (
                patch(
                    "libris.library.QFileDialog.getSaveFileName",
                    return_value=(name and str(self.root / name), chosen),
                ) as save,
                patch(
                    "libris.library.QMessageBox.question", return_value=answer
                ) as question,
            ):
                dialog.export_book()
                deadline = time.monotonic() + 8
                while dialog.busy() and time.monotonic() < deadline:
                    app.processEvents()
                    time.sleep(0.005)
                self.assertFalse(dialog.busy())
            return save, question

        dialog.save(self.book)
        export("one.txt")[0].assert_not_called()
        self.assertIn("bilingual", dialog.status.text())
        self.book.update(title='Day / "Día": 1', langs=["en", "es"])
        self.book["chapters"][0]["rows"] = [["Hello.", "Hola.", True]]
        dialog.save(self.book)
        save, _ = export("")
        suggested = save.call_args.args[2]
        self.assertNotRegex(suggested, r'[\\/:*?"<>|]')
        self.assertIn("en-es", suggested)
        filters = save.call_args.args[3].split(";;")
        chosen = next(f for f in filters if "*.txt" in f)

        path = self.root / "Vol. 2.txt"
        export("Vol. 2", chosen)[1].assert_not_called()
        self.assertIn("Hello.\nHola.", path.read_text(encoding="utf-8"))
        self.assertIn(str(path), dialog.status.text())
        path.write_text("Old")
        export("Vol. 2", chosen)[1].assert_called_once()
        self.assertEqual(path.read_text(), "Old")
        export("Vol. 2", chosen, QMessageBox.StandardButton.Yes)
        self.assertIn("Hola.", path.read_text(encoding="utf-8"))
        # The file dialog has already asked about a complete name.
        path.write_text("Old")
        export("Vol. 2.txt", chosen)[1].assert_not_called()
        self.assertIn("Hola.", path.read_text(encoding="utf-8"))

    def test_voice_choices(self):
        from libris.gui import QApplication, Window
        from libris.library import Library

        app = QApplication.instance() or QApplication([])
        self.book["langs"] = ["es", "hu"]
        reader.publish(self.root, self.book)
        window = Window()
        dialog = Library(window)
        self.addCleanup(window.close)
        self.addCleanup(dialog.close)

        def offered():
            self.assertEqual(dialog.voice.currentText(), "")
            return [dialog.voice.itemText(i) for i in range(dialog.voice.count())]

        for lang, engine in (("hu", "omnivoice"), ("es", "timed")):
            dialog.side.setCurrentIndex(dialog.side.findData(lang))
            self.assertEqual(dialog.engine.currentData(), engine)
            self.assertEqual(offered(), list(live.VOICES.get(lang, ())))
        dialog.voice.setCurrentIndex(1)
        dialog.engine.setCurrentIndex(dialog.engine.findData("omnivoice"))
        self.assertEqual(offered(), [])
        dialog.voice.setEditText("calm narrator")
        self.assertEqual(dialog.voice.currentText(), "calm narrator")
        app.processEvents()
