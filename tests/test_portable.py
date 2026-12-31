import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from libris import portable, reader


class PortableTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        track = self.root / "one two.mp3"
        track.write_bytes(b"test recording")
        self.book = {
            "title": "Test",
            "langs": ["en"],
            "chapters": [
                {
                    "title": "First",
                    "rows": [["Hello", "", True, [track.name, 1, 2]]],
                    "audio": {"en": track.as_uri()},
                }
            ],
        }
        self.index = reader.publish(
            self.root, self.book, {"en-es": {"hello": ["hola"]}}
        )

    def test_self_contained_reader(self):
        html = self.index.read_text(encoding="utf-8")
        self.assertIn("Add files", html)
        self.assertIn("function drawFiles()", html)
        self.assertNotIn("@files.js", html)

    def test_pack(self):
        path = portable.export(self.root / "shelf.zip", self.root)
        with ZipFile(path) as archive:
            self.assertEqual(archive.namelist(), ["library.json", "audio/0.mp3"])
            self.assertEqual(archive.read("audio/0.mp3"), b"test recording")
            shelf = json.loads(archive.read("library.json"))
            self.assertEqual(shelf["words"]["en-es"]["hello"], ["hola"])
            chapter = shelf["books"][shelf["current"]]["chapters"][0]
            self.assertEqual(chapter["audio"]["en"], "audio/0.mp3")
            self.assertEqual(chapter["rows"][0][3][0], "audio/0.mp3")
        with self.assertRaises(FileExistsError):
            portable.export(path, self.root)
        with ZipFile(
            portable.export(self.root / "text.zip", self.root, audio=False)
        ) as archive:
            self.assertEqual(archive.namelist(), ["library.json"])
            self.assertNotIn(b"mp3", archive.read("library.json"))

    def test_launcher(self):
        with (
            patch("libris.reader.prepare", return_value=self.index),
            patch("libris.live.interpreter", return_value=None),
            patch("shutil.which", return_value="chrome"),
            patch("subprocess.Popen") as launch,
        ):
            portable.launch()
        launch.assert_called_once_with(
            ["chrome", "--app=" + self.index.as_uri() + "#library"]
        )
