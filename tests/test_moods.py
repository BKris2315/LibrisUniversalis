import io
import json
import unittest
from unittest.mock import patch
from urllib.error import URLError

from libris import moods

TALK = "– Gyere ide azonnal!"


class MoodCase(unittest.TestCase):
    """Stand in for Ollama and for the clock."""

    def setUp(self):
        self.now, self.requests = 1000.0, []
        self.answer = {"mood": "sad"}
        for p in (
            patch.object(moods, "build_opener", lambda *handlers: self),
            patch.object(moods.time, "monotonic", lambda: self.now),
            patch.object(moods, "failed", 0.0),
        ):
            p.start()
            self.addCleanup(p.stop)
        moods.ask.cache_clear()
        self.addCleanup(moods.ask.cache_clear)

    def open(self, request, timeout):
        self.requests.append(json.loads(request.data))
        self.assertTrue(request.full_url.startswith("http://127.0.0.1:"))
        if isinstance(self.answer, Exception):
            raise self.answer
        message = {"message": {"content": json.dumps(self.answer)}}
        return io.BytesIO(json.dumps(message).encode())


class ChooseTests(MoodCase):
    def test_language_model_chooses_among_the_recordings(self):
        for _ in range(2):
            self.assertEqual(moods.choose("Sírt.", ["sad", "angry"]), "sad")
        (request,) = self.requests
        self.assertIn("Sírt.", request["messages"][0]["content"])
        self.assertEqual(
            set(request["format"]["properties"]["mood"]["enum"]),
            {"calm", "sad", "angry"},
        )
        # It may name a mood that the narrator has no recording for.
        self.assertEqual(moods.choose("Sírt.", ["angry"]), "calm")

    def test_nobody_is_asked_without_need_or_time(self):
        self.assertEqual(moods.choose(TALK, []), "calm")
        self.assertEqual(moods.choose("Sírt.", ["sad"], quick=True), "calm")
        self.assertEqual(moods.choose(TALK, ["sad", "dialogue"], True), "dialogue")
        self.assertEqual(self.requests, [])

    def test_ollama_is_left_alone_after_a_failure(self):
        available = ["sad", "dialogue"]
        for error in (URLError("refused"), TimeoutError(), {"other": "sad"}, []):
            with self.subTest(error=error):
                self.now += 2 * moods.RETRY
                self.requests, self.answer = [], error
                self.assertEqual(moods.choose(TALK, available), "dialogue")
                self.answer = {"mood": "sad"}
                self.now += moods.RETRY - 1
                self.assertEqual(moods.choose("Sírt.", available), "calm")
                self.assertEqual(len(self.requests), 1)
                self.now += 2
                self.assertEqual(moods.choose("Sírt.", available), "sad")
                moods.ask.cache_clear()


class TalkingTests(unittest.TestCase):
    def test_direct_speech(self):
        for text, expected in (
            (TALK, True),
            ("„Hol voltál?” „Sehol.”", True),
            ('"Where were you?" "Nowhere."', True),
            ("»Wo warst du?« »Nirgends.«", True),
            ("Az öreg – aki sokat látott – lassan bólintott.", False),
            ("Ő volt a „nagy” ember a faluban.", False),
            ("Esténként mesélni kezdett.", False),
            ("", False),
        ):
            with self.subTest(text=text):
                self.assertEqual(moods.talking(text), expected)

    def test_narration_after_a_spoken_line(self):
        self.assertFalse(
            moods.talking(
                "– Hol? – kérdezte Anna, miközben lassan az ablakhoz lépett, és"
                " kinézett a havas udvarra."
            )
        )
