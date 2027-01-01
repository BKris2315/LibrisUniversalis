import json
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from libris import jobs, narrators
from tests.test_library import LibraryCase


def blocking(progress):
    progress("ready")
    time.sleep(20)


class ProcessTests(unittest.TestCase):
    def test_cancel_during_blocking_call(self):
        messages = []
        then = time.monotonic()
        with self.assertRaises(InterruptedError):
            jobs.run(
                jobs.Work(blocking, report=True),
                messages.append,
                lambda: bool(messages),
            )
        self.assertEqual(messages, ["ready"])
        self.assertLess(time.monotonic() - then, 10)

    def test_result(self):
        self.assertEqual(jobs.run(jobs.Work(sum, [1, 2]), print, lambda: False), 3)


class NarrateTests(LibraryCase):
    def test_shelf_holds_each_finished_chapter(self):
        self.book["chapters"] = [
            {"title": text, "rows": [[text, "", True]], "audio": {}}
            for text in ("One.", "Two.", "Three.")
        ]

        def shelf():
            """Return which chapters have a recording on the disk."""
            data = json.loads((self.root / "library.json").read_bytes())
            (book,) = data["books"].values()
            return ["en" in chapter["audio"] for chapter in book["chapters"]]

        def ask(program, request, progress, finished):
            (first, _), (_, lines) = json.loads(Path(request["source"]).read_bytes())
            self.assertEqual(lines, ["Three."])
            Path(first).write_bytes(b"audio")
            Path(first).with_suffix(".json").write_text("[[0, 0, 0, 1]]")
            finished()
            self.assertEqual(shelf(), [True, False, False])
            raise RuntimeError("Broken")

        with (
            patch.object(narrators, "ask", side_effect=ask) as asked,
            self.assertRaisesRegex(RuntimeError, "^Broken$"),
        ):
            jobs.narrate(
                self.book, "en", "book2speech", "higgs", "", [0, 2], lambda m: None
            )
        asked.assert_called_once()
        self.assertEqual(shelf(), [True, False, False])
