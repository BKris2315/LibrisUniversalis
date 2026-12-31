import io
import json
import os
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from libris import catalog, reader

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
