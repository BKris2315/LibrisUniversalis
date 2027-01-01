import base64
import http.client
import io
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import wave
from importlib.util import find_spec
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from libris import live, reader, timed_speech

SAMPLES = {
    "en": "Don’t stop: it's 3.5 km, isn't it?",
    "es": "¿Qué pasó? ¡El niño corrió!",
    "fr": "L’été, c'est aujourd'hui.",
    "hi": "हिन्दी में किताब पढ़ना अच्छा है।",
}


class SpeechCase(unittest.TestCase):
    """Keep narration in a temporary cache and serve it from a thread."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.patch(live, "SPEECH", self.root / "speech")
        voices = patch.dict(os.environ, BOOK2SPEECH_VOICES=str(self.root / "voices"))
        voices.start()
        self.addCleanup(voices.stop)

    def patch(self, target, name, value):
        patcher = patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def serve(self):
        server = live.SpeechServer(("127.0.0.1", 0), live.SpeechHandler)
        server.key = "test-key"
        server.used = 0
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server

    def post(self, server, path, data=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", server.server_port, 5)
        self.addCleanup(connection.close)
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        connection.request(
            "POST",
            path,
            body if data is not None else None,
            {"Origin": "null", "X-Libris-Key": server.key, **headers},
        )
        response = connection.getresponse()
        return response.status, response.read()


class CacheTests(SpeechCase):
    def test_voices(self):
        codes = dict(en="a", es="e", fr="f", hi="h", it="i", ja="j", pt="p", zh="z")
        self.assertEqual({lang: live.accent(lang) for lang in live.VOICES}, codes)
        self.assertEqual(live.accent("en", "bf_emma"), "b")
        self.assertEqual(live.accent("en", "am_adam"), "a")
        for lang, voices in live.VOICES.items():
            self.assertIn(live.default_voice(lang), voices)
            allowed = {"a", "b"} if lang == "en" else {codes[lang]}
            self.assertLessEqual({voice[0] for voice in voices}, allowed)

    def test_least_recently_used_is_dropped(self):
        self.patch(live, "SPEECH_LIMIT", 30)
        for age, text in enumerate(("a", "b", "c")):
            live.store(text, "ef_dora", b"x" * 10)
            os.utime(live.cache_file(text, "ef_dora"), (age + 1, age + 1))
        self.assertEqual(live.recall("a", "ef_dora"), b"x" * 10)
        live.store("d", "ef_dora", b"x" * 10)
        kept = [t for t in "abcd" if live.recall(t, "ef_dora")]
        self.assertEqual(kept, ["a", "c", "d"])

    def test_passage_is_spoken_once_per_voice(self):
        spoken = []

        def narrate(text, voice, lang, quick, gone):
            spoken.append(voice)
            return voice.encode()

        self.patch(live, "narrate", narrate)
        for voice in ("ef_dora", "em_alex", "ef_dora"):
            self.assertEqual(live.passage("Hola", voice), voice.encode())
        self.assertEqual(spoken, ["ef_dora", "em_alex"])
        # Stored passages stay available while the model is busy with another.
        result = []
        with live.LOCK:
            thread = threading.Thread(
                target=lambda: result.append(live.passage("Hola", "ef_dora")),
                daemon=True,
            )
            thread.start()
            thread.join(2)
            self.assertEqual(result, [b"ef_dora"])

    def test_parallel_requests_share_one_synthesis(self):
        spoken = []
        self.patch(live, "narrate", lambda *args: spoken.append(args) or b"speech")
        results = []
        with live.LOCK:
            threads = [
                threading.Thread(
                    target=lambda: results.append(live.passage("Hola", "ef_dora"))
                )
                for _ in range(3)
            ]
            for thread in threads:
                thread.start()
        for thread in threads:
            thread.join(5)
        self.assertEqual(results, [b"speech"] * 3)
        self.assertEqual(len(spoken), 1)

    def test_failures(self):
        with (
            patch.object(live, "narrate", side_effect=RuntimeError("busy")),
            self.assertRaises(RuntimeError),
        ):
            live.passage("Hola", "ef_dora")
        self.assertIsNone(live.recall("Hola", "ef_dora"))
        (self.root / "file").touch()
        self.patch(live, "SPEECH", self.root / "file" / "speech")
        with patch.object(live, "narrate", return_value=b"speech"):
            self.assertEqual(live.passage("Hola", "ef_dora"), b"speech")


class ServerTests(SpeechCase):
    def test_requests(self):
        server = self.serve()
        with patch.object(live, "narrate", return_value=b"{}") as narrate:
            for headers in (
                {"Origin": "https://example.org"},
                {"Host": "example.org"},
                {"X-Libris-Key": "guess"},
            ):
                with self.subTest(headers=headers):
                    self.assertEqual(self.post(server, "/ping", **headers)[0], 403)
            self.assertEqual(self.post(server, "/other")[0], 403)
            self.assertEqual(server.used, 0)
            self.assertEqual(self.post(server, "/ping"), (204, b""))
            self.assertGreater(server.used, 0)
            for data in (
                b"{",
                [],
                {"text": "Hola"},
                {"text": "", "voice": "ef_dora"},
                {"text": "x" * 501, "voice": "ef_dora"},
                {"text": "Hola", "voice": "../ef_dora"},
                {"text": "Hola", "voice": ["ef_dora"]},
                *(
                    {"text": "Hola", "voice": "ef_dora", **extra}
                    for extra in (
                        {"next": None},
                        {"next": 5},
                        {"next": "Adiós"},
                        {"next": {"Adiós": 1}},
                        {"next": ["Adiós", ""]},
                        {"next": ["Adiós", 5]},
                        {"next": ["x" * 501]},
                        {"next": ["Adiós"] * 20},
                        {"rate": None},
                        {"rate": "fast"},
                        {"more": "x" * 65536},
                    )
                ),
            ):
                with self.subTest(data=data):
                    self.assertEqual(self.post(server, "/speak", data)[0], 400)
            narrate.assert_not_called()
            data = {"text": "Hola", "voice": "ef_dora", "lang": "es", "quick": True}
            self.assertEqual(self.post(server, "/speak", data), (200, b"{}"))
            narrate.assert_called_once()
            self.assertEqual(
                narrate.call_args.args[:4], ("Hola", "ef_dora", "es", True)
            )
            # The longest request, of which Kokoro needs only the first passage.
            data |= {"next": ["本" * 500] * 19, "rate": 1.5}
            self.assertEqual(self.post(server, "/speak", data)[0], 200)
            narrate.assert_called_once()
            narrate.side_effect = RuntimeError(live.EXTRAS["j"])
            status, body = self.post(
                server, "/speak", {"text": "本", "voice": "jf_alpha"}
            )
            self.assertEqual(status, 500)
            self.assertIn("misaki[ja]", json.loads(body)["error"])

    def test_standalone_worker(self):
        started = []
        # The worker looks for installed engines, but not in the real home folder.
        home = dict.fromkeys(("HOME", "USERPROFILE", "HF_HOME"), str(self.root))
        with (
            patch.object(live, "interpreter", return_value=sys.executable),
            patch.dict(os.environ, home),
        ):
            url = live.reader_url(
                self.root / "index.html", "read", on_start=started.append
            )
        self.addCleanup(started[0].wait)
        self.addCleanup(started[0].kill)
        fragment, _, session = url.partition("#")[2].partition("&live=")
        self.assertEqual(fragment, "read")
        port, key, *_ = session.split(".")
        worker = SimpleNamespace(server_port=int(port), key=key)
        self.assertEqual(self.post(worker, "/ping"), (204, b""))
        self.assertIsNone(started[0].poll())


class WordTimeTests(unittest.TestCase):
    def test_words_keep_combining_marks(self):
        self.assertEqual(
            timed_speech.WORD.findall(SAMPLES["hi"]),
            ["हिन्दी", "में", "किताब", "पढ़ना", "अच्छा", "है"],
        )
        self.assertEqual(
            timed_speech.pointers(["है में"], [("है", 0, 1), ("में", 1, 2)]),
            [[0, 0, 0, 1], [1, 0, 1, 2]],
        )

    def test_pieces(self):
        # One Chinese or Japanese character takes several of the 510 phonemes.
        for code, limit, text in (
            ("e", 510, "palabra " * 200),
            ("e", 510, "Una frase, con pausa. " * 60),
            ("h", 510, "किताब पढ़ना। " * 90),
            ("e", 510, "x" * 1200),
            ("e", 510, "Uno.\n\n" + "dos " * 300 + "\nTres."),
            ("z", 510 // 5, "他说，今天天气很好。" * 40),
            ("j", 510 // 5, "本" * 400),
        ):
            with self.subTest(code=code, text=text[:12]):
                parts = timed_speech.pieces(text, code)
                self.assertLessEqual(max(map(len, parts)), limit)
                self.assertTrue(all(part.strip() for part in parts))
                self.assertEqual("".join("".join(parts).split()), "".join(text.split()))
        parts = timed_speech.pieces("Una frase, con pausa. " * 60, "e")
        self.assertTrue(all(part[-1] in ",." for part in parts))
        self.assertEqual(timed_speech.pieces(" \n ", "e"), [])

    def test_estimate_words(self):
        # Every phoneme lasts one second, after one second of lead-in.
        for text, phonemes, expected in (
            ("uno dos", "ab cde", [("uno", 1, 3), ("dos", 4, 7)]),
            # Three sounds for two words are shared by length. The next clause
            # has one sound per word and is not affected.
            (
                "12 ab, fin.",
                "aaa bbb cc, ff.",
                [("12", 1, 6), ("ab", 6, 11), ("fin", 13, 15)],
            ),
            ("a b c", "x", [("a", 1, 2), ("b", 1, 2), ("c", 1, 2)]),
            ("...", "...", []),
        ):
            with self.subTest(text=text):
                durations = [timed_speech.FRAMES_PER_SECOND] * (len(phonemes) + 2)
                self.assertEqual(
                    timed_speech.estimate_words(text, phonemes, durations), expected
                )
        self.assertEqual(timed_speech.estimate_words("uno", "ab", [40, 40, 40]), [])

    @unittest.skipUnless(find_spec("numpy"), "NumPy is not installed")
    def test_speech_across_results(self):
        import numpy as np

        def result(text, phonemes, seconds, tokens=None):
            return SimpleNamespace(
                graphemes=text,
                phonemes=phonemes,
                tokens=tokens,
                pred_dur=np.full(len(phonemes.replace("#", "")) + 2, 40),
                audio=seconds and np.ones(seconds * timed_speech.RATE),
            )

        class Pipeline:
            lang_code = "e"
            model = SimpleNamespace(vocab=dict.fromkeys("abcd "))
            results = [
                # "#" is not in the vocabulary, so it has no duration.
                result("uno dos", "ab# cd", 7),
                result("nada", "", None),
                result("tres", "ab", 4),
                result(
                    "Four five",
                    "",
                    2,
                    [
                        SimpleNamespace(text="Four", start_ts=0.5, end_ts=1),
                        SimpleNamespace(text="five", start_ts=None, end_ts=None),
                    ],
                ),
            ]

            def __call__(self, texts, voice, speed):
                return iter(self.results)

        pipeline = Pipeline()
        samples, marks = timed_speech.speech(pipeline, "uno dos tres", "ef_dora")
        self.assertEqual(len(samples), 13 * timed_speech.RATE)
        self.assertEqual(
            marks,
            [("uno", 1, 3), ("dos", 4, 6), ("tres", 8, 10), ("Four", 11.5, 12)],
        )
        pipeline.results = []
        samples, marks = timed_speech.speech(pipeline, "* * *", "ef_dora")
        self.assertGreater(len(samples), 0)
        self.assertFalse(samples.any())
        self.assertEqual(marks, [])


def narration(seconds):
    """Return silence in the worker's format, with its first word marked."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        out.writeframes(bytes(2 * int(8000 * seconds)))
    audio = base64.b64encode(buffer.getvalue()).decode("ascii")
    return json.dumps({"audio": audio, "words": [[0, 0, 0, 60]]}).encode()


@unittest.skipUnless(
    find_spec("playwright") and shutil.which("google-chrome"),
    "Optional Chrome/Playwright smoke test",
)
class PlaybackTests(SpeechCase):
    def setUp(self):
        super().setUp()
        self.spoken = []
        self.seconds = 0.1
        self.durations = {}
        self.failures = {}
        self.held = {}
        self.requests = []
        self.download = ""
        # Only Kokoro, whatever is installed on this computer.
        self.patch(live, "ENGINES", {})

        def narrate(text, voice, lang, quick, gone):
            self.spoken.append(text)
            self.requests.append((text, voice, lang, quick))
            if self.download:
                raise live.Downloading(self.download)
            if text in self.held:
                self.held[text].wait(10)
            if self.failures.get(text):
                self.failures[text] -= 1
                raise RuntimeError("Synthesis failed")
            return narration(self.durations.get(text, self.seconds))

        self.patch(live, "narrate", narrate)

    def open(self, *counts):
        """Open a Hungarian and Spanish book and return its page and passages."""
        from playwright.sync_api import sync_playwright

        chapters = [
            dict(
                reader.chapter(f"Chapter {c}"),
                rows=[
                    [
                        *(" ".join(f"{x}{c}q{i}q{n}" for n in range(30)) for x in "sp"),
                        True,
                    ]
                    for i in range(count)
                ],
            )
            for c, count in enumerate(counts)
        ]
        book = {"title": "Test", "langs": ["hu", "es"], "chapters": chapters}
        index = reader.publish(self.root, book)
        server = self.serve()
        playwright = sync_playwright().start()
        self.addCleanup(playwright.stop)
        browser = playwright.chromium.launch(
            executable_path=shutil.which("google-chrome"),
            args=["--autoplay-policy=no-user-gesture-required"],
        )
        self.addCleanup(browser.close)
        page = browser.new_page()
        page.set_default_timeout(10000)
        self.errors = []
        page.on("pageerror", lambda error: self.errors.append(str(error)))
        session = f"{server.server_port}.{server.key}"
        if offer := live.offer():
            session += "." + offer
        page.goto(f"{index.as_uri()}#x&live={session}")
        page.wait_for_selector(".word")
        page.evaluate("""() => {
          window.played=[];
          const play=HTMLMediaElement.prototype.play;
          HTMLMediaElement.prototype.play=function() {
            played.push(liveJob.blocks[liveJob.index].text.trim());
            return play.call(this);
          };
        }""")
        passages = page.evaluate(
            "book.chapters.map(c => passages(1,0,c.rows).map(b => b.text.trim()))"
        )
        for chapter, texts in zip(chapters, passages):
            self.assertEqual(" ".join(texts), " ".join(r[1] for r in chapter["rows"]))
        return page, passages

    def test_voices_and_prefetch(self):
        self.seconds = 60
        page, (first, second) = self.open(16, 12)
        self.assertNotIn("test-key", page.url)
        self.assertEqual(page.input_value("#language"), "es")
        options = "options => options.map(o => o.value)"
        self.assertEqual(page.input_value("#voice"), "live:1")
        self.assertEqual(
            page.eval_on_selector_all("#preset option", options),
            list(live.VOICES["es"]),
        )
        for lang, text in SAMPLES.items():
            with self.subTest(lang=lang):
                self.assertEqual(
                    page.evaluate("text => wordAt(text,text.length)+1", text),
                    len(timed_speech.WORD.findall(text)),
                )
        page.click("#speak")
        page.wait_for_function("liveJob?.ready[1] && !liveJob.filling")
        # Ten passages wait behind the first one, which is still playing.
        self.assertGreater(len(first), 11)
        self.assertEqual(self.spoken, first[:11])
        self.assertEqual({r[1:3] for r in self.requests}, {("ef_dora", "es")})
        self.assertEqual(page.evaluate("played"), first[:1])
        # Near the end of a chapter, the next one is prepared as well.
        page.evaluate("jump(15,true)")
        page.wait_for_function("liveJob?.ready[1] && !liveJob.filling")
        last = page.evaluate("passages(1,15).map(b => b.text.trim())")
        self.assertEqual(self.spoken[11:], [*last, *second][:11])
        self.assertEqual(page.evaluate("position.chapter"), 0)
        page.select_option("#language", "hu")
        voices = page.eval_on_selector_all("#voice option", options)
        self.assertFalse([v for v in voices if v.startswith("live:")])
        self.assertEqual(self.errors, [])

    def cut(self, page, *rows, several=False):
        """Return the passages of a text, and check that no word is lost."""
        blocks = page.evaluate(
            "([rows,several]) => passages(0,0,rows,several)",
            [[[row, "", True] for row in rows], several],
        )
        words = [timed_speech.WORD.findall(row) for row in rows]
        self.assertEqual(
            [pair for block in blocks for pair in block["map"]],
            [[i, n] for i, row in enumerate(words) for n in range(len(row))],
        )
        for block in blocks:
            self.assertEqual(
                timed_speech.WORD.findall(block["text"]),
                [words[i][n] for i, n in block["map"]],
            )
        texts = [block["text"].strip() for block in blocks]
        self.assertEqual(" ".join(texts).split(), " ".join(rows).split())
        self.assertLessEqual(max(map(len, texts)), 500)
        return texts

    def test_passages_end_with_sentences(self):
        page, _ = self.open(1)
        sentences = [
            "Dr. Kovács a 3. fejezet végén elaludt a nagy karosszékben.",
            "– Hol? – kérdezte Anna, és körülnézett a sötét szobában.",
            "„Nem tudom” – felelte a férfi, aki az ablaknál állt.",
            "„Gyere ide!” – kiáltotta valaki odakintről.",
            "Ugyan… Miért mennék?",
        ]
        ends = tuple(s[-12:] for s in sentences) + ("Ugyan…",)
        for rows in ([" ".join(sentences * 8)], sentences * 8):
            texts = self.cut(page, *rows)
            self.assertGreater(len(texts), 5)
            self.assertEqual([t for t in texts if not t.endswith(ends)], [])
            self.assertLess(len(texts[0]), 150)
        # Long sentences are cut after a comma, and only without one at a word.
        clause = "elindult a hegyek felé az úton"
        first, *_ = self.cut(page, f"{clause}, " * 30 + "este.")
        self.assertGreater(len(first), 250)
        self.assertTrue(first.endswith("úton,"), first)
        self.assertEqual(len(self.cut(page, f"{clause} " * 8 + "este.")), 1)
        self.assertGreater(len(self.cut(page, f"{clause} " * 30 + "este.")), 1)
        self.assertEqual(self.errors, [])

    def test_numbers_are_not_cut(self):
        page, _ = self.open(1)
        for number in ("3,5", "10:30"):
            with self.subTest(number=number):
                text = "szó " * 74 + f"akkor {number} után " + "szó " * 40 + "este."
                self.cut(page, text)

    def test_playback_continues_after_errors_and_chapters(self):
        page, (first, second) = self.open(5, 4)
        # Both attempts for the fourth passage fail while the third is playing,
        # so it needs another request on arrival. The second passage recovers
        # on its second attempt.
        self.failures = {first[1]: 1, first[3]: 2}
        self.durations = {first[2]: 2}
        page.click("#speak")
        page.wait_for_function("position.chapter===1 && !liveJob", timeout=20000)
        self.assertEqual(page.evaluate("played"), first + second)
        self.assertEqual(self.spoken.count(first[3]), 3)
        self.assertEqual(self.spoken.count(second[0]), 1)
        self.assertEqual(page.evaluate("position.row"), 3)
        self.assertEqual(page.inner_text("#speak"), "▶ Play")
        self.assertEqual(page.inner_text("#status"), "")
        self.assertEqual(self.errors, [])

    def test_playback_survives_arrival_during_failing_prefetch(self):
        page, (first, second) = self.open(5, 2)
        self.failures = {first[3]: 2}
        self.durations = {first[3]: 1}
        arrived = self.held[first[3]] = threading.Event()
        page.click("#speak")
        # The prefetch fails only after playback has caught up with it.
        page.wait_for_function("liveJob?.index===3 && liveJob.waiting")
        self.assertEqual(self.spoken.count(first[3]), 1)
        arrived.set()
        # The fresh request succeeds, and prefetching goes on while it plays.
        page.wait_for_function("liveJob?.index===3 && liveJob.ready[4]")
        page.wait_for_function("position.chapter===1 && !liveJob")
        self.assertEqual(page.evaluate("played"), first + second)
        self.assertEqual(self.spoken.count(first[3]), 3)
        self.assertEqual(page.inner_text("#status"), "")
        self.assertEqual(self.errors, [])

    def test_engines_beside_kokoro(self):
        from tests.test_engines import FakeEngine

        omni = FakeEngine("omni", ready=False, female="", ősz="")
        zonos = FakeEngine(
            "zonos", languages=["es", "hu"], Savannah="en", Ginevra="it", Ági="hu"
        )
        german = FakeEngine("german", languages=["de"])
        self.patch(live, "ENGINES", {e.key: e for e in (omni, zonos, german)})
        self.seconds, self.download = 60, "Downloading the voice"
        page, _ = self.open(16)
        self.assertRegex(page.url, "#x$")
        first = page.evaluate("passages(0,0).map(b => b.text.trim())")

        def groups():
            return page.eval_on_selector_all(
                "#preset optgroup",
                "groups => groups.map(g => [g.label,[...g.children].map(o => o.value)])",
            )

        # Kokoro does not speak Hungarian, and native voices come first.
        self.assertEqual(page.input_value("#language"), "hu")
        self.assertEqual(page.inner_text("#voice option:checked"), "Live voice")
        offered = [
            ["Omni · 1 GB download", ["omni:female", "omni:ősz"]],
            ["Zonos", ["zonos:Ági", "zonos:Savannah", "zonos:Ginevra"]],
        ]
        self.assertEqual(groups(), offered)
        self.assertIn("downloads 1 GB", page.inner_text("#status"))

        # Poll without delay. Waiting must not use up the two attempts.
        page.evaluate("""() => {
          const timer=setTimeout;
          window.setTimeout=(f,ms)=>timer(f,ms===500 ? 20 : ms);
        }""")
        page.click("#speak")
        page.wait_for_function(
            "document.querySelector('#status').textContent==='Downloading the voice'"
        )
        while len(self.requests) < 4:
            page.wait_for_timeout(10)
        self.assertEqual(page.evaluate("played"), [])
        self.download = ""
        page.wait_for_function("liveJob?.ready[1] && !liveJob.filling")
        self.assertRegex(page.inner_text("#status"), r"^Omni · 1 / \d+$")

        def quick(voice):
            """Return the passages that were requested in a hurry."""
            calls = [r for r in self.requests if r[1] == voice][-11:]
            self.assertEqual([r[0] for r in calls], first[:11])
            self.assertEqual({r[2] for r in calls}, {"hu"})
            hurry = [r[3] for r in calls]
            self.assertEqual(hurry, sorted(hurry, reverse=True))
            return first[: sum(hurry)]

        # Speed matters until about 20 seconds are ready, at 15 letters each.
        length = len(" ".join(quick("omni:female")[:-1]))
        self.assertTrue(200 < length < 400, length)
        page.select_option("#preset", "zonos:Ági")
        page.select_option("#rate", "2")
        page.click("#speak")
        page.wait_for_function("liveJob?.ready[1] && !liveJob.filling")
        self.assertRegex(page.inner_text("#status"), "^Zonos · ")
        self.assertGreater(len(" ".join(quick("zonos:Ági")[:-1])), length)
        page.reload()
        page.wait_for_selector(".word")
        self.assertEqual(page.evaluate("state.presets.hu"), "zonos:Ági")
        self.assertEqual(self.errors, [])

    def offer_several(self):
        """Offer an engine that speaks passages at once. Keep what the page asks."""
        from tests.test_engines import FakeEngine

        engine = FakeEngine("chorus")
        engine.several = True
        self.patch(live, "ENGINES", {"chorus": engine})
        self.waits = {}

        def passage(texts, voice, lang, quick, silent, rate, gone):
            self.requests.append((texts, quick, silent, rate))
            self.assertEqual((voice, lang), ("chorus:any", "hu"))
            if texts[0] in self.waits:
                raise live.Later(self.waits[texts[0]])
            return narration(self.durations.get(texts[0], self.seconds))

        self.patch(live.QUEUE, "passage", passage)

    def more_requests(self, page):
        """Let the page ask a few more times."""
        count = len(self.requests) + 5
        for _ in range(500):
            if len(self.requests) >= count:
                return
            page.wait_for_timeout(10)
        self.fail("The page has stopped asking")

    def test_engine_that_speaks_several_passages_at_once(self):
        self.offer_several()
        self.seconds = 60
        page, _ = self.open(16, 12)
        # Sentences, so that the passages can grow.
        page.evaluate("""() => {
          for(const c of book.chapters) for(const row of c.rows)
            row[0]=row[0].toUpperCase().replace(/([49]) /g,"$1. ");
        }""")
        several = "passages(0,0,c.rows,true).map(b => b.text.trim())"
        first, second = page.evaluate(f"book.chapters.map(c => {several})")
        last = page.evaluate("passages(0,15,chapter.rows,true).map(b => b.text.trim())")
        for start, queue, rate in (
            ("$('#speak').click()", first, 1),
            # Near the end of a chapter, the next one belongs to it as well.
            ("jump(15,true)", [*last, *second], 1.5),
        ):
            with self.subTest(start):
                self.requests.clear()
                page.select_option("#rate", str(rate))
                page.evaluate(start)
                page.wait_for_function("liveJob?.ready[1] && !liveJob.filling")
                texts, quick, silent, rates = zip(*self.requests)
                # Each request names all that should be ready behind the first one.
                self.assertEqual(list(texts), [queue[i:11] for i in range(11)])
                self.assertEqual(silent, (True,) + (False,) * 10)
                self.assertEqual(set(rates), {rate})
                self.assertEqual(list(quick), sorted(quick, reverse=True))
                # Speed matters until a minute is ready, at 15 letters a second.
                hurry = sum(quick)
                before, after = (
                    len(" ".join(queue[:count])) for count in (hurry - 1, hurry)
                )
                self.assertLess(before, 900 * rate)
                self.assertGreaterEqual(after, 900 * rate)
        self.assertEqual(self.errors, [])

    def test_passages_grow_slower_if_spoken_at_once(self):
        page, _ = self.open(1)
        row = "Anna elindult a hegyek felé. " * 200
        usual, several = (
            [len(text) for text in self.cut(page, row, several=x)]
            for x in (False, True)
        )
        self.assertLess(several[0], 150)
        self.assertEqual(several[:9], sorted(several[:9]))
        for small, large in zip(several[1:8], usual[1:]):
            self.assertLess(small, large)
        self.assertEqual(max(several), max(usual))

    def test_wait_is_only_mentioned_while_nothing_plays(self):
        self.offer_several()
        page, _ = self.open(2)
        first, second = page.evaluate(
            "passages(0,0,chapter.rows,true).map(b => b.text.trim())"
        )[:2]
        self.waits = {first: "First later", second: "Second later"}
        self.durations = {first: 1.5}
        page.evaluate("""() => {
          const timer=setTimeout;
          window.setTimeout=(f,ms)=>timer(f,ms===500 ? 20 : ms);
        }""")
        says = "text => document.querySelector('#status').textContent===text"
        page.click("#speak")
        page.wait_for_function(says, arg="First later")
        self.assertEqual(page.evaluate("played"), [])
        del self.waits[first]
        page.wait_for_function("played.length && !liveJob.waiting")
        self.more_requests(page)
        self.assertRegex(page.inner_text("#status"), r"^Chorus · 1 / \d+$")
        # Playback arrives at the second passage and has to stop.
        page.wait_for_function(says, arg="Second later")
        self.more_requests(page)
        self.assertEqual(page.evaluate("liveJob.index"), 1)
        silent = [request[2] for request in self.requests if request[0][0] == second]
        self.assertEqual(silent, sorted(silent))
        self.assertEqual(set(silent), {False, True})
        del self.waits[second]
        page.wait_for_function("played.length>=2")
        self.assertEqual(page.evaluate("played.slice(0,2)"), [first, second])
        self.assertEqual(self.errors, [])

    def test_kokoro_comes_first_in_its_languages(self):
        from tests.test_engines import FakeEngine

        self.patch(live, "ENGINES", {"omni": FakeEngine("omni")})
        page, _ = self.open(2)
        page.select_option("#language", "es")
        labels = "groups => groups.map(g => g.label)"
        self.assertEqual(
            page.eval_on_selector_all("#preset optgroup", labels), ["Kokoro", "Omni"]
        )
        self.assertEqual(page.input_value("#preset"), live.default_voice("es"))
