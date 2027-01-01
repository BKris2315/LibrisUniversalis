import inspect
import io
import json
import os
import re
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from types import ModuleType
from unittest.mock import MagicMock, patch
from urllib.parse import urlsplit
from urllib.request import url2pathname

import numpy as np

from libris import catalog, engines, narrators, timed_speech
from tests.test_engines import modules
from tests.test_library import LibraryCase, WindowCase


def frames(path):
    """Return the samples of a WAV file."""
    with wave.open(str(path), "rb") as f:
        return np.frombuffer(f.readframes(f.getnframes()), "<i2").tolist()


class VoiceCase(unittest.TestCase):
    """Keep narrators in a temporary folder."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.voices = self.root / "voices"
        p = patch.dict(os.environ, BOOK2SPEECH_VOICES=str(self.voices))
        p.start()
        self.addCleanup(p.stop)


class FolderTests(unittest.TestCase):
    def test_same_folder_as_book2speech(self):
        for platform, env, expected in (
            ("linux", {"BOOK2SPEECH_VOICES": "/v", "BOOK2SPEECH_DATA": "/d"}, "/v"),
            ("win32", {"BOOK2SPEECH_DATA": "/d", "APPDATA": "/a"}, "/d/voices"),
            ("win32", {"APPDATA": "/a"}, "/a/book2speech/voices"),
            ("win32", {}, "/h/AppData/Roaming/book2speech/voices"),
            ("darwin", {}, "/h/Library/Application Support/book2speech/voices"),
            ("linux", {"XDG_DATA_HOME": "/x"}, "/x/book2speech/voices"),
            ("linux", {}, "/h/.local/share/book2speech/voices"),
        ):
            with (
                self.subTest(platform=platform, env=env),
                patch.dict(os.environ, env, clear=True),
                patch.object(Path, "home", return_value=Path("/h")),
                patch.object(sys, "platform", platform),
            ):
                self.assertEqual(narrators.folder(), Path(expected))


class KeepTests(VoiceCase):
    def test_save_replace_and_remove(self):
        self.assertEqual(narrators.saved(), {})
        clip = self.root / "take.wav"
        for name, sound in (("zoli", "a"), ("Dr. Ágh", "b"), ("Béla", "c")):
            clip.write_text(sound)
            narrators.save(name, clip, " Jó estét! \n", "hu")
        (self.voices / "No words.wav").touch()
        self.assertEqual(list(narrators.saved()), ["Béla", "Dr. Ágh", "zoli"])
        saved = narrators.saved()["Dr. Ágh"]
        self.assertEqual(saved.read_text(), "b")
        self.assertEqual(
            saved.with_suffix(".txt").read_text(encoding="utf-8"), "Jó estét!"
        )
        self.assertEqual(narrators.language(saved), "hu")

        clip.write_text("new")
        narrators.save("Dr. Ágh", clip, "Guten Abend!", "de")
        self.assertEqual((saved.read_text(), narrators.language(saved)), ("new", "de"))
        for _ in range(2):
            narrators.remove("Dr. Ágh")
        self.assertEqual(list(narrators.saved()), ["Béla", "zoli"])
        self.assertEqual([p for p in self.voices.iterdir() if "Ágh" in p.name], [])

    def test_moods_belong_to_their_narrator(self):
        clip = self.root / "take.wav"

        def save(sound, mood=""):
            clip.write_text(sound)
            narrators.save("Ági", clip, f" {sound} words ", "hu", mood)

        save("calm")
        for sound in ("old", "sad"):
            save(sound, "sad")
        save("angry", "angry")
        self.assertEqual(list(narrators.saved()), ["Ági"])
        self.assertEqual(narrators.saved()["Ági"].read_text(), "calm")
        found = narrators.recordings("Ági")
        self.assertEqual(
            {mood: path.read_text() for mood, path in found.items()},
            {"angry": "angry", "sad": "sad"},
        )
        self.assertEqual(found["sad"].with_suffix(".txt").read_text(), "sad words")
        self.assertEqual(narrators.recordings("Béla"), {})
        # The moods of the old voice do not suit another person.
        save("new")
        self.assertEqual(narrators.recordings("Ági"), {})
        save("sad", "sad")
        narrators.remove("Ági")
        save("newer")
        self.assertEqual(narrators.recordings("Ági"), {})

    def test_unknown_language(self):
        clip = self.root / "a.wav"
        clip.with_suffix(".txt").write_text("Szia!")
        self.assertEqual(narrators.language(clip), "")
        for content in ("", "{", "[]", "{}", '{"lang": "hu"}', '{"text": "Szia!"}'):
            clip.with_suffix(".json").write_text(content)
            self.assertEqual(narrators.language(clip), "", content)

    def test_narrator_replaced_by_book2speech(self):
        clip = self.root / "take.wav"
        clip.write_text("ours")
        narrators.save("Ági", clip, "Jó estét!", "hu")
        saved = narrators.saved()["Ági"]
        # Book2Speech writes these two files and leaves the third as it is.
        saved.write_text("theirs")
        saved.with_suffix(".txt").write_text("Good evening!", encoding="utf-8")
        self.assertEqual(narrators.language(saved), "")
        self.assertEqual(list(narrators.saved()), ["Ági"])
        narrators.save("Ági", clip, "Jó estét!", "hu")
        self.assertEqual(narrators.language(saved), "hu")

    def test_clean(self):
        for name, expected in (
            (" Szabó Gyula ", "Szabó Gyula"),
            ("../a\\b:c*?\n", "abc"),
            ("Dr. Ágh", "Dr. Ágh"),
            ("...", ""),
            # Windows drops a space at the end of a file name, and the audio page
            # strips the name that it sends.
            ("Anna .", "Anna"),
            (". .", ""),
        ):
            with self.subTest(name=name):
                self.assertEqual(narrators.clean(name), expected)


class AskTests(VoiceCase):
    """Run the real script under this Python, with a stand-in for Book2Speech."""

    REFERENCE = """
import os
import numpy as np

class VoiceReference:
    @classmethod
    def from_path(cls, path, transcript=""):
        self = cls()
        self.name = path.name
        return self

    def decode(self):
        print("noise")
        os.write(1, b"more noise\\n")
        if self.name == "bad.mp3":
            raise ValueError("Túl rövid…")
        if self.name == "crash.mp3":
            os._exit(1)
        return np.array([0, 0.5]), 8000
"""

    def setUp(self):
        super().setUp()
        package = self.root / "src"
        package.mkdir()
        (package / "__init__.py").touch()
        (package / "reference.py").write_text(self.REFERENCE, encoding="utf-8")
        for p in (
            patch.dict(os.environ, PYTHONPATH=str(self.root)),
            patch("libris.live.interpreter", return_value=sys.executable),
        ):
            p.start()
            self.addCleanup(p.stop)

    def copy(self, name):
        messages = []
        request = {"action": "copy", "clip": name, "out": str(self.root)}
        return narrators.ask("", request, messages.append), messages

    def test_answer(self):
        path, messages = self.copy("good.mp3")
        self.assertEqual(frames(path), [0, 16383])
        self.assertEqual(messages, ["Checking the recording…"])

    def test_failures(self):
        for name, message in (
            ("bad.mp3", "^Túl rövid…$"),
            ("crash.mp3", "stopped unexpectedly"),
        ):
            with self.subTest(name=name):
                with self.assertRaisesRegex(RuntimeError, message):
                    self.copy(name)
        with (
            patch("libris.live.interpreter", return_value=None),
            self.assertRaisesRegex(RuntimeError, "not found"),
        ):
            self.copy("good.mp3")

    def test_finished_parts(self):
        script, events = self.root / "worker.py", []
        sent = ["progress", "a"], ["finished", ""], ["progress", "b"], ["finished", ""]
        script.write_text(
            "\n".join(
                f"print({json.dumps({'narrator': message})!r})"
                for message in (*sent, ["result", None])
            )
        )
        with patch.object(narrators, "__file__", str(script)):
            answer = narrators.ask(
                "", {}, events.append, lambda: events.append("finished")
            )
        self.assertIsNone(answer)
        self.assertEqual(events, ["a", "finished", "b", "finished"])

    def test_engines_can_be_imported_by_the_script(self):
        # An unknown engine ends the request before any model is loaded.
        request = dict(engine="none", name="A", text="", lang="hu", out="")
        with self.assertRaisesRegex(RuntimeError, "^'none'$"):
            narrators.ask("", {"action": "hear", **request}, lambda text: None)


class FakeEngine:
    label = "Omni"

    def __init__(self, downloading):
        self.waits = ["1 GB left"] * 2
        self.downloading = downloading
        self.calls, self.ready = [], True
        self.seconds = [1, 5, 20]

    def installed(self):
        return self.ready

    @property
    def model(self):
        if self.waits:
            raise self.downloading(self.waits.pop())
        return "model"

    def built_in(self):
        return {"female": {}, "male": {}}

    def design(self, *args):
        self.calls.append(args)
        seconds = self.seconds[len(self.calls) - 1]
        return np.full(round(seconds * 100), len(self.calls) / 10), 100

    def speak(self, text, voice, lang, quick, gone):
        self.calls.append((text, voice, lang))
        return np.array([2.0, -2.0]), 8000

    def read(self, texts, voice, lang):
        self.calls.append((list(texts), voice, lang))
        for i in range(1, len(texts) + 1):
            yield np.full(100, i / 10), 100


class WorkerTests(VoiceCase):
    def setUp(self):
        super().setUp()
        downloading = type("Downloading", (Exception,), {})
        self.engine = FakeEngine(downloading)
        engines, torch = ModuleType("engines"), ModuleType("torch")
        engines.Downloading, engines.SAVED = downloading, "@"
        engines.ENGINES = {"omni": self.engine}
        engines.LISTENER = self.listener = MagicMock()
        torch.manual_seed = self.seed = MagicMock()
        for p in (
            patch.dict(
                sys.modules, engines=engines, torch=torch, timed_speech=timed_speech
            ),
            patch.object(narrators.time, "sleep"),
        ):
            p.start()
            self.addCleanup(p.stop)

    def request(self, **request):
        """Return the answer, its kind and the messages before it."""
        kinds = {"progress"}
        if request["action"] == "record":
            kinds.add("finished")
        else:
            request["out"] = str(self.root)
        with patch.object(sys, "stdout", io.StringIO()) as out:
            narrators.main(request)
        lines = [json.loads(line)["narrator"] for line in out.getvalue().splitlines()]
        kind, answer = lines.pop()
        self.assertLessEqual({k for k, _ in lines}, kinds)
        return kind, answer, [text or k for k, text in lines]

    def test_design(self):
        kind, paths, messages = self.request(
            action="design", style="male", speed=0.85, text="Mese.", lang="hu"
        )
        self.assertEqual(kind, "result")
        # Each take is a different person in a file of its own.
        self.assertEqual(
            [frames(p) for p in paths], [[3276] * 100, [6553] * 500, [9830] * 2000]
        )
        self.assertEqual(self.engine.calls, [("Mese.", "male", "hu", 0.85)] * 3)
        self.assertEqual(self.seed.call_count, 3)
        self.assertEqual(messages.count("1 GB left"), 2)

    def test_take_that_no_engine_would_accept(self):
        for seconds in (25, 20.1, 0.9):
            with self.subTest(seconds=seconds):
                self.engine.calls, self.engine.seconds = [], [5, seconds]
                kind, text, _ = self.request(
                    action="design", style="male", speed=1, text="Mese.", lang="hu"
                )
                self.assertEqual(kind, "error")
                self.assertIn("1 to 20 seconds", text)

    def test_hear(self):
        request = dict(action="hear", engine="omni", name="Ági", text="Szia.")
        kind, path, _ = self.request(**request, lang="hu")
        self.assertEqual((kind, frames(path)), ("result", [32767, -32767]))
        self.assertEqual(self.engine.calls, [("Szia.", "@Ági", "hu")])
        self.engine.ready = False
        kind, text, _ = self.request(**request, lang="hu")
        self.assertEqual(kind, "error")
        self.assertIn("Omni is not installed", text)

    def chapters(self):
        """Stand in for Book2Speech. Return a request and the audio files."""

        class Writer:
            def __init__(self):
                self.parts = []

            def append(self, data, rate):
                self.parts.append(data[0])
                return len(self.parts) - 1, len(self.parts)

            def export(self, path):
                path.write_text(json.dumps(self.parts))

            def close(self):
                pass

        fakes = modules(
            src={},
            src__audio={"ChapterWriter": Writer},
            src__chaptering={
                "split_for_tts": lambda text, size, flexible: re.findall(
                    r"[^ .][^.]+\.", text
                )
            },
        )
        fakes.start()
        self.addCleanup(fakes.stop)
        targets = [self.root / f"{name}.wav" for name in "abc"]
        lines = ["Egy kettő.", "Három."], ["Négy."], ["Öt. Hat", "hét."]
        source = self.root / "lines.json"
        work = [(str(target), part) for target, part in zip(targets, lines)]
        source.write_text(json.dumps(work), encoding="utf-8")
        return dict(engine="omni", lang="hu", source=str(source)), targets

    def test_record(self):
        request, targets = self.chapters()
        request["action"] = "record"
        self.listener.prepare.side_effect = RuntimeError("no network")
        # Without a voice the first one serves.
        kind, answer, messages = self.request(**request, voice="")
        self.assertEqual((kind, answer), ("result", None))
        texts = ["Egy kettő.", "Három.", "Négy.", "Öt.", "Hat hét."]
        self.assertEqual(self.engine.calls, [(texts, "female", "hu")])
        self.assertEqual(
            [json.loads(target.read_bytes()) for target in targets],
            [[0.1, 0.2], [0.3], [0.4, 0.5]],
        )
        for target, places in zip(
            targets,
            (
                [[0, 0], [0, 1], [1, 0]],
                [[0, 0]],
                [[0, 0], [0, 1], [1, 0]],
            ),
        ):
            times = json.loads(target.with_suffix(".json").read_bytes())
            self.assertEqual([t[1:3] for t in times], places)
            # The time starts again with each chapter.
            self.assertEqual(times[0][0], 0)
            self.assertEqual(times[-1][3], len(json.loads(target.read_bytes())))
        self.assertEqual(
            messages[-8:],
            [
                "chunk 1 of 2",
                "chunk 2 of 2",
                "finished",
                "chunk 1 of 1",
                "finished",
                "chunk 1 of 2",
                "chunk 2 of 2",
                "finished",
            ],
        )
        self.assertTrue(any("without it" in text for text in messages))
        self.request(**request, voice="@Ági")
        self.assertEqual(self.engine.calls[-1][1], "@Ági")
        self.engine.ready = False
        self.assertEqual(self.request(**request, voice="")[0], "error")

    def test_chapter_is_finished_when_its_files_exist(self):
        request, targets = self.chapters()
        finished = []

        def report(text, kind="progress"):
            files = [
                t for t in targets if t.exists() and t.with_suffix(".json").exists()
            ]
            if kind == "finished":
                finished.append(files)
            elif text.startswith("chunk"):
                self.assertEqual(len(files), len(finished))

        self.assertIsNone(narrators.record(report, voice="", **request))
        self.assertEqual(finished, [targets[:1], targets[:2], targets])

    def test_kokoro_records_one_chapter(self):
        target = self.chapters()[1][0]
        source = self.root / "chapter.json"
        source.write_text(json.dumps(["Egy kettő.", "Három."]), encoding="utf-8")

        def speech(pipeline, text, voice, speed):
            words = text.strip(".").split()
            marks = [(word, i / 4, (i + 1) / 4) for i, word in enumerate(words)]
            return np.full(100, len(words) / 10), marks

        def load(voice, lang_code):
            self.assertEqual((voice, lang_code), ("ef_dora", "e"))
            return MagicMock()

        with (
            modules(
                src__tts_engines={"KokoroEngine": load},
                torch={
                    "set_num_threads": lambda count: None,
                    "get_num_threads": lambda: 8,
                },
            ),
            patch.object(timed_speech, "speech", speech),
            patch.object(sys, "stdout", io.StringIO()) as out,
        ):
            timed_speech.main(str(source), str(target), "ef_dora", "e")
        self.assertEqual(out.getvalue().splitlines(), ["chunk 1 of 2", "chunk 2 of 2"])
        self.assertEqual(json.loads(target.read_bytes()), [0.2, 0.1])
        self.assertEqual(
            json.loads(target.with_suffix(".json").read_bytes()),
            [[0, 0, 0, 0.25], [0.25, 0, 1, 0.5], [1, 1, 0, 1.25]],
        )

    def test_errors(self):
        for error, message in (
            (RuntimeError("CUDA Out of memory. Tried 2 GB"), "too little free memory"),
            (ValueError("Broken"), "Broken"),
            (KeyError(), "KeyError"),
        ):
            with (
                self.subTest(error=error),
                patch.object(self.engine, "speak", side_effect=error),
            ):
                kind, text, _ = self.request(
                    action="hear", engine="omni", name="A", text="", lang="hu"
                )
                self.assertEqual(kind, "error")
                self.assertIn(message, text)


class AudiobookTests(LibraryCase):
    def setUp(self):
        super().setUp()
        self.clip = self.root / "take.wav"
        self.clip.write_text("first")
        self.broken = None
        narrators.save("Ági", self.clip, "- Jó estét!", "hu")

    def ask(self, program, request, progress, finished):
        """Stand in for the speech models and check the form of the request."""
        arguments = dict(request)
        action = narrators.ACTIONS[arguments.pop("action")]
        inspect.signature(action).bind(progress, **arguments)
        self.assertIn(request["engine"], engines.ENGINES)
        chapters = json.loads(Path(request["source"]).read_bytes())
        self.requests.append((request, [lines for _, lines in chapters]))
        progress("loading")
        for target, lines in chapters:
            if lines == self.broken:
                raise RuntimeError("Broken")
            progress("chunk 1 of 1")
            Path(target).write_text(lines[0])
            times = [[0, 0, 0, len(lines[0])]]
            Path(target).with_suffix(".json").write_text(json.dumps(times))
            finished()

    def narrate(self, voice="", engine="omnivoice", lang="en", selected=None):
        """Return the request to the speech models, or None if the audio existed."""
        self.requests, self.messages, self.finished = [], [], []

        def finished():
            self.finished.append([bool(c["audio"]) for c in self.book["chapters"]])

        with (
            patch.object(narrators, "ask", self.ask),
            patch.object(catalog.subprocess, "run", side_effect=AssertionError),
        ):
            catalog.generate(
                self.book,
                lang,
                "book2speech",
                engine,
                voice,
                self.messages.append,
                selected,
                finished,
            )
        self.assertLessEqual(len(self.requests), 1)
        return self.requests[0][0] if self.requests else None

    def audio(self, lang="en"):
        return self.book["chapters"][0]["audio"][lang]

    def split(self, *texts):
        """Give the book a chapter for each of these texts."""
        self.book["chapters"] = [
            {"title": text, "rows": [[text, "", True]], "audio": {}} for text in texts
        ]

    def check_audio(self, *texts):
        """Each of the first chapters has its own recording, and no other has one."""
        for i, chapter in enumerate(self.book["chapters"]):
            if i >= len(texts):
                self.assertEqual(chapter["audio"], {})
                self.assertEqual(chapter.get("timings", {}), {})
                continue
            path = Path(url2pathname(urlsplit(chapter["audio"]["en"]).path))
            self.assertEqual(path.read_text(), texts[i])
            self.assertEqual(chapter["timings"]["en"], [[0, 0, 0, len(texts[i])]])

    def test_saved_narrator(self):
        self.assertEqual(self.narrate("@Ági")["voice"], "@Ági")
        known = {self.audio()}
        self.assertIsNone(self.narrate("@Ági"))
        # The chapter is read again with a new recording, also for a mood.
        for mood in ("", "sad"):
            narrators.save("Ági", self.clip, "Szia!", "hu", mood)
            os.utime(narrators.saved()["Ági"], (1, 1))
            self.assertIsNotNone(self.narrate("@Ági"))
            self.assertNotIn(self.audio(), known)
            known.add(self.audio())
        with self.assertRaisesRegex(ValueError, "no narrator called Nobody"):
            self.narrate("@Nobody")

    def test_engines_record_with_word_times(self):
        self.book["langs"] = ["en", "pt-br"]
        self.book["chapters"][0]["rows"] = [["Hello.", "Hello.", True]]
        files = set()
        for engine, key in catalog.ENGINES.items():
            for voice in ("", "male, elderly"):
                with self.subTest(engine=engine, voice=voice):
                    request = self.narrate(voice, engine)
                    self.assertEqual(
                        [request[k] for k in ("engine", "voice", "lang")],
                        [key, voice, "en"],
                    )
                    timings = self.book["chapters"][0]["timings"]
                    self.assertEqual(timings["en"], [[0, 0, 0, 6]])
                    self.assertIsNone(self.narrate(voice, engine))
                    files.add(self.audio())
        self.assertEqual(len(files), 2 * len(catalog.ENGINES))
        self.assertEqual(self.narrate(lang="pt-br")["lang"], "pt")

    def test_missing_chapters_are_one_request(self):
        texts = "One.", "Two two.", "Three.", "Four four."
        self.split(*texts)
        self.narrate(selected={1})
        self.assertEqual([lines for _, lines in self.requests], [[["Two two."]]])
        self.assertEqual(self.finished, [[False, True, False, False]])
        self.split(*texts)  # Only the files are left.
        self.narrate()
        self.assertEqual(
            [lines for _, lines in self.requests],
            [[["One."], ["Three."], ["Four four."]]],
        )
        self.assertEqual(
            self.messages[1:],
            [
                "Chapter 1 · loading",
                *(f"Chapter {number} · chunk 1 of 1" for number in (1, 3, 4)),
            ],
        )
        # The recorded one needs no waiting.
        self.assertEqual(
            self.finished,
            [
                [False, True, False, False],
                [True, True, False, False],
                [True, True, True, False],
                [True] * 4,
            ],
        )
        self.check_audio(*texts)
        self.assertIsNone(self.narrate())
        self.assertEqual(len(self.finished), 4)

    def test_finished_chapters_are_kept_after_a_failure(self):
        texts = "One.", "Two two.", "Three."
        self.split(*texts)
        self.broken = ["Two two."]
        with self.assertRaisesRegex(RuntimeError, "^Broken$"):
            self.narrate()
        self.assertEqual(self.finished, [[True, False, False]])
        self.check_audio("One.")
        self.broken = None
        self.narrate()
        self.assertEqual(
            [lines for _, lines in self.requests], [[["Two two."], ["Three."]]]
        )
        self.check_audio(*texts)


class PageTests(WindowCase):
    def setUp(self):
        from libris.page_narrators import NarratorsPage

        super().setUp()
        self.page = self.dialog.narrators
        self.addCleanup(lambda: self.page.scratch and self.page.scratch.cleanup())
        self.requests, self.failure = [], None
        for p in (
            patch.object(narrators, "ask", self.answer),
            patch.object(NarratorsPage, "play"),
        ):
            self.play = p.start()
            self.addCleanup(p.stop)

    def answer(self, program, request, progress):
        """Stand in for the speech models and check the form of the request."""
        arguments = dict(request)
        action = arguments.pop("action")
        inspect.signature(narrators.ACTIONS[action]).bind(progress, **arguments)
        self.requests.append(request)
        if self.failure:
            raise RuntimeError(self.failure)
        names = {"design": ["take1", "take2", "take3"]}.get(action, [action])
        paths = [Path(request["out"]) / f"{name}.wav" for name in names]
        for path in paths:
            path.write_text(f"{path.stem} {len(self.requests)}")
        return [str(p) for p in paths] if action == "design" else str(paths[0])

    def language(self, code):
        self.page.lang.setCurrentIndex(self.page.lang.findData(code))

    def keep(self, name, lang, text="Words."):
        clip = self.root / "clip.wav"
        clip.write_text(name)
        narrators.save(name, clip, text, lang)
        if not lang:
            (narrators.folder() / f"{name}.json").unlink()

    def choose(self, path):
        with patch(
            "libris.page_narrators.QFileDialog.getOpenFileName",
            return_value=(path, ""),
        ):
            self.page.choose()
        self.wait()

    def question(self, answer):
        from PySide6.QtWidgets import QMessageBox

        return patch(
            "libris.page_narrators.QMessageBox.question",
            return_value=QMessageBox.StandardButton[answer],
        )

    def test_design_and_save(self):
        page, audio = self.page, self.dialog.audio
        self.book["langs"] = ["hu"]
        self.dialog.save(self.book)
        self.language("hu")
        for name, text in (
            ("Voice", "Woman"),
            ("Pitch", "Deep"),
            ("Pace", "Slow"),
        ):
            page.style[name].setCurrentText(text)
        page.text.setPlainText(" Jó estét! ")
        page.name.setText("Ági")
        page.create()
        self.wait()
        (request,) = self.requests
        self.assertEqual(
            [request[k] for k in ("action", "style", "text", "lang")],
            ["design", "female, low pitch", "Jó estét!", "hu"],
        )
        self.assertLess(request["speed"], 1)
        self.assertFalse(page.keep.isEnabled())
        page.plays[2].click()
        self.assertEqual(self.play.call_args.args[0].name, "take3.wav")
        self.assertTrue(page.keep.isEnabled())
        # The take keeps the words and language it was made with.
        page.text.setPlainText("Something else")
        self.language("de")
        page.keep.click()
        clip = narrators.saved()["Ági"]
        self.assertEqual(clip.read_text(), "take3 1")
        self.assertEqual(narrators.language(clip), "hu")
        self.assertEqual(
            clip.with_suffix(".txt").read_text(encoding="utf-8"), "Jó estét!"
        )
        self.assertEqual(page.list.currentItem().text(), "Ági\nHungarian")
        self.assertEqual(audio.engine.currentData(), "omnivoice")
        self.assertEqual(audio.voice.itemText(0), "@Ági")
        self.assertEqual(audio.voice.currentText(), "")

    def test_failed_design_leaves_nothing_to_save(self):
        page = self.page
        page.text.setPlainText("Hola.")
        page.name.setText("Ana")
        page.create()
        self.wait()
        page.plays[0].click()
        self.assertTrue(page.keep.isEnabled())
        self.failure = "No memory"
        page.create()
        self.wait()
        self.assertEqual(self.dialog.status.text(), "No memory")
        self.assertFalse(page.keep.isEnabled())
        self.assertFalse(page.plays[0].isEnabled())
        page.text.clear()
        page.create()
        self.assertEqual(len(self.requests), 2)
        self.assertIn("Write one or two", self.dialog.status.text())

    def test_sample_text(self):
        page, samples = self.page, narrators.SAMPLES
        self.language("hu")
        self.assertEqual(page.text.toPlainText(), samples["hu"])
        page.copy.click()
        self.assertEqual(page.text.toPlainText(), "")
        page.text.setPlainText("Spoken words")
        self.language("de")
        self.assertEqual(page.text.toPlainText(), "Spoken words")
        page.design.click()
        self.assertEqual(page.text.toPlainText(), samples["de"])
        page.text.setPlainText("My own text")
        self.language("fr")
        self.assertEqual(page.text.toPlainText(), "My own text")
        page.copy.click()
        self.assertEqual(page.text.toPlainText(), "Spoken words")

    def test_copy_a_recording(self):
        page = self.page
        page.copy.click()
        self.language("hu")
        page.name.setText("Apa")
        self.choose("")
        self.assertEqual(self.requests, [])
        self.choose("/music/apa.mp3")
        self.assertEqual(self.requests[0]["clip"], "/music/apa.mp3")
        self.assertEqual(page.file.text(), "apa.mp3")
        self.play.assert_called_once()
        page.save()
        self.assertIn("Write down the words", self.dialog.status.text())
        self.assertEqual(narrators.saved(), {})
        page.text.setPlainText("Szia, Apa vagyok.")
        page.save()
        clip = narrators.saved()["Apa"]
        self.assertEqual((clip.read_text(), narrators.language(clip)), ("copy 1", "hu"))

        # Another recording under the same name needs an answer first.
        self.choose("/music/other.mp3")
        page.name.setText("Apa")
        for answer, content in (("No", "copy 1"), ("Yes", "copy 2")):
            with self.question(answer) as question:
                page.save()
            question.assert_called_once()
            self.assertEqual(clip.read_text(), content)

        self.failure = "Too short"
        page.name.setText("Apa")
        self.choose("/music/short.mp3")
        self.assertEqual(self.dialog.status.text(), "Too short")
        self.assertFalse(page.keep.isEnabled())

    def test_record_a_mood(self):
        page = self.page
        self.keep("Ági", "hu")
        self.language("hu")
        page.copy.click()
        self.choose("/music/sad.mp3")
        page.text.setPlainText("Jaj nekem.")

        def save(mood, answer=None):
            """Save under this mood. Return the question, if there was one."""
            page.mood.setCurrentIndex(page.mood.findData(mood))
            page.name.setText("Ági")
            self.assertTrue(page.keep.isEnabled())
            with self.question(answer or "No") as question:
                page.save()
            self.assertEqual(question.called, answer is not None)
            return question.call_args.args[2] if answer else ""

        # A mood needs a narrator to belong to.
        page.mood.setCurrentIndex(page.mood.findData("sad"))
        page.name.setText("Béla")
        self.assertFalse(page.keep.isEnabled())
        page.mood.setCurrentIndex(0)
        self.assertTrue(page.keep.isEnabled())

        save("sad")
        sad = narrators.recordings("Ági")["sad"]
        self.assertEqual(sad.read_text(), "copy 1")
        self.assertEqual(narrators.saved()["Ági"].read_text(), "Ági")
        self.assertEqual(page.list.currentItem().text(), "Ági\nHungarian · sad")
        self.assertEqual(page.mood.currentIndex(), 0)
        self.choose("/music/other.mp3")
        for answer, content in (("No", "copy 1"), ("Yes", "copy 2")):
            self.assertIn("sad recording", save("sad", answer))
            self.assertEqual(sad.read_text(), content)
        # A new main recording is another voice.
        self.assertIn("other moods", save("", "Yes"))
        self.assertEqual(narrators.recordings("Ági"), {})
        self.assertEqual(page.list.currentItem().text(), "Ági\nHungarian")

    def test_audiobook_engines_offer_the_narrators(self):
        self.keep("Ági", "hu")
        audio = self.dialog.audio
        for engine in catalog.ENGINES:
            with self.subTest(engine=engine):
                audio.engine.setCurrentIndex(audio.engine.findData(engine))
                self.assertEqual(audio.engine.currentData(), engine)
                self.assertEqual(audio.voice.itemText(0), "@Ági")

    def test_hear_a_narrator(self):
        page = self.page
        self.keep("Ági", "hu")
        self.keep("Old", "", "Viejas palabras.")
        page.engine.setCurrentIndex(page.engine.findData("zonos"))
        for name, text, lang in (
            ("Ági", narrators.SAMPLES["hu"], "hu"),
            # Without a known language the primary one has to do.
            ("Old", "Viejas palabras.", "es"),
        ):
            with self.subTest(name=name):
                page.reload(name)
                page.read()
                self.wait()
                request = self.requests[-1]
                self.assertEqual(
                    [request[k] for k in ("action", "engine", "name", "text", "lang")],
                    ["hear", "zonos", name, text, lang],
                )
                self.assertEqual(self.play.call_args.args[0].name, "hear.wav")
        self.assertIn("Language unknown", page.list.currentItem().text())
        page.listen.click()
        self.assertEqual(self.play.call_args.args[0], narrators.saved()["Old"])

    def test_remove(self):
        page = self.page
        self.assertFalse(page.delete.isEnabled())
        for name in ("A", "B"):
            self.keep(name, "hu")
        page.reload("B")
        self.assertTrue(page.delete.isEnabled())
        for answer, left in (("No", ["A", "B"]), ("Yes", ["A"]), ("Yes", [])):
            with self.question(answer):
                page.delete.click()
            self.assertEqual(list(narrators.saved()), left)
            self.assertEqual(page.list.count(), len(left))
        for b in (page.listen, page.delete, page.hear):
            self.assertFalse(b.isEnabled())
