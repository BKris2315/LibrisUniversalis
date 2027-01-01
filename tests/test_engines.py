import base64
import contextlib
import hashlib
import importlib
import json
import os
import socket
import sys
import threading
import time
import unittest
from concurrent.futures import Future
from importlib.util import find_spec
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

from libris import engines, higgs, live, moods, narrators, timed_speech
from tests.test_live import SpeechCase
from tests.test_takes import RATE, sound


def modules(**contents):
    """Build stand-ins for packages. Two underscores separate the submodules."""
    result = {}
    for name, members in contents.items():
        module = ModuleType(name.replace("__", "."))
        vars(module).update(members)
        result[module.__name__] = module
    return patch.dict(sys.modules, result)


class Tensor(np.ndarray):
    """Numbers with the few PyTorch methods that the engines call."""

    def to(self, device):
        return self

    def cpu(self):
        return self

    def numpy(self):
        return np.asarray(self)


class FakeModel:
    """Record the calls and run the hooks as a PyTorch module would."""

    sampling_rate = 100

    def __init__(self, seconds=(1,)):
        self.calls, self.hooks, self.prompts = [], [], []
        self.seconds = seconds
        self.lm = self
        # The codes of a recording are its samples here.
        self.audio_tokenizer = SimpleNamespace(
            device="cpu", decode=lambda codes: SimpleNamespace(audio_values=codes)
        )

    def register_forward_pre_hook(self, hook):
        self.hooks.append(hook)
        return SimpleNamespace(remove=lambda: self.hooks.remove(hook))

    def generate(self, text, **options):
        for hook in self.hooks:
            hook(self, ())
        self.calls.append({"text": text, **options})
        seconds = self.seconds[(len(self.calls) - 1) % len(self.seconds)]
        audio = np.full(int(seconds * self.sampling_rate), 0.5)
        if "instruct" in options:
            audio[40:60] = 0  # Designed narrators pause without a comma.
        return Take(audio) if "seed" in options else [audio]

    def create_voice_clone_prompt(self, ref_audio, ref_text):
        self.prompts.append((ref_audio, ref_text))
        return Prompt(f"prompt {len(self.prompts)}", ref_audio[0], ref_text)


class Take:
    sampling_rate = FakeModel.sampling_rate

    def __init__(self, audio):
        self.waveform = SimpleNamespace(numpy=lambda: audio)


class Prompt:
    def __init__(self, name, audio, text):
        self.name, self.ref_text = name, text
        self.ref_audio_tokens = np.asarray(audio).view(Tensor)

    def save(self, path):
        content = [self.name, self.ref_audio_tokens.tolist(), self.ref_text]
        Path(path).write_text(json.dumps(content))

    @classmethod
    def load(cls, path):
        return cls(*json.loads(Path(path).read_text()))


class EngineCase(SpeechCase):
    def setUp(self):
        super().setUp()
        self.patch(engines, "NARRATORS", self.root / "narrators")
        # Real packages and models may be installed here. They must stay unused.
        self.patch(engines, "find_spec", lambda name: None)
        self.patch(engines, "saved_voices", lambda: ["Ági"])
        # Ollama may be running here too.
        self.ask = MagicMock(side_effect=AssertionError("Ollama"))
        self.patch(moods, "ask", self.ask)
        blocked = ("torch", "transformers", "omnivoice", "huggingface_hub", "src")
        patcher = patch.dict(sys.modules, dict.fromkeys(blocked))
        patcher.start()
        self.addCleanup(patcher.stop)


class DownloadTests(EngineCase):
    def test_download_reports_failures_once(self):
        folder, waiting = self.root / "model", threading.Event()
        outcomes, fetched = [OSError("no network"), None, "model.safetensors"], []

        def snapshot(repo, revision=None, cache_dir=None, local_files_only=False):
            if local_files_only:
                if not folder.exists():
                    raise OSError("not cached")
                return str(folder)
            fetched.append((repo, revision))
            waiting.wait(5)
            outcome = outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            folder.mkdir(exist_ok=True)
            if outcome:
                (folder / outcome).touch()

        engine = engines.Zonos()
        with modules(huggingface_hub={"snapshot_download": snapshot}):
            for failure in ("no network", "missing", None):
                waiting.clear()
                for _ in range(2):
                    with self.assertRaisesRegex(engines.Downloading, engine.size):
                        engine.model_folder()
                waiting.set()
                engine.fetching.join(5)
                if failure:
                    with self.assertRaisesRegex(RuntimeError, failure):
                        engine.model_folder()
            self.assertEqual(engine.model_folder(), str(folder))
        self.assertEqual(fetched, [(engine.repo, engine.revision)] * 3)

    @unittest.skipUnless(find_spec("huggingface_hub"), "Requires huggingface_hub")
    def test_partial_download_is_found_again(self):
        listener, commit = engines.Listener(), "a" * 40
        listener.repo = "someone/listener"
        store = self.root / "models--someone--listener"
        snapshot = store / "snapshots" / commit
        for folder in (snapshot, store / "refs", store / "trees"):
            folder.mkdir(parents=True)
        (store / "refs" / "main").write_text(commit)
        wanted = ["config.json", "vocab.json", "pytorch_model.bin"]
        for name in wanted:
            (snapshot / name).touch()
        # The library lists the whole repository, also what was left out.
        names = [*wanted, "README.md", "flax_model.msgpack"]
        files = {name: {"size": 0, "blob_id": "b" * 40} for name in names}
        (store / "trees" / f"{commit}.json").write_text(
            json.dumps({"format_version": 1, "files": files})
        )
        with patch.dict(sys.modules):
            del sys.modules["huggingface_hub"]  # Use the real one here.
            constants = importlib.import_module("huggingface_hub.constants")
            with patch.object(constants, "HF_HUB_CACHE", str(self.root)):
                self.assertEqual(listener.folder(), str(snapshot.resolve()))

    def test_lookup_asks_for_the_downloaded_files(self):
        for engine, files in (
            (engines.Listener(), ["*.json", "pytorch_model.bin"]),
            (engines.Zonos(), None),
        ):
            engine.repo = "someone/model"
            folder, asked = self.root / type(engine).__name__, []

            def snapshot(repo, local_files_only=False, allow_patterns=None, **options):
                asked.append((local_files_only, allow_patterns))
                folder.mkdir(exist_ok=True)
                (folder / engine.weights).touch()
                return str(folder)

            with (
                self.subTest(engine=engine.label),
                modules(huggingface_hub={"snapshot_download": snapshot}),
            ):
                engine.fetch()
                self.assertEqual(engine.failure, "")
                self.assertEqual(asked, [(False, files), (True, files)])

    def test_omnivoice_needs_a_graphics_card(self):
        engine = engines.OmniVoice()
        snapshot = MagicMock(side_effect=OSError("not cached"))
        cuda = SimpleNamespace(is_available=lambda: False)
        with (
            modules(
                huggingface_hub={"snapshot_download": snapshot}, torch={"cuda": cuda}
            ),
            self.assertRaisesRegex(RuntimeError, "graphics card"),
        ):
            engine.speak("Szia.", "female", "hu", False, lambda: False)
        self.assertIsNone(engine.fetching)


class OmniVoiceTests(EngineCase):
    def setUp(self):
        super().setUp()
        self.model = FakeModel()
        self.clip = self.root / "agi.wav"
        self.clip.write_text("0.5")
        load = MagicMock(return_value=self.model)

        def from_path(clip, transcript):
            audio = np.full(100, float(clip.read_text()))
            return SimpleNamespace(decode=lambda: (audio, 100))

        fakes = modules(
            torch={
                "cuda": SimpleNamespace(
                    is_available=lambda: True, empty_cache=lambda: None
                ),
                "inference_mode": contextlib.nullcontext,
                "as_tensor": lambda audio: audio,
            },
            omnivoice={},
            omnivoice__models={},
            omnivoice__models__omnivoice={"VoiceClonePrompt": Prompt},
            src={},
            src__omni={"load_model": load, "SAMPLES": {"hu": "Mintamondat."}},
            src__voices={"voice_files": lambda name: (self.clip, "Szöveg.")},
            src__reference={"VoiceReference": SimpleNamespace(from_path=from_path)},
        )
        fakes.start()
        self.addCleanup(fakes.stop)
        self.patch(engines.OmniVoice, "folder", lambda engine: "folder")
        self.engine = engines.OmniVoice()

    def speak(self, voice="female, low pitch", lang="hu", quick=False, engine=None):
        (engine or self.engine).speak("Szia.", voice, lang, quick, lambda: False)
        return self.model.calls[-1]

    def copied(self):
        """Return the loudness and words of each recording that was copied."""
        return [(audio[0], text) for (audio, _), text in self.model.prompts]

    def designs(self):
        return [call for call in self.model.calls if "instruct" in call]

    def test_narrator_is_designed_once(self):
        voice = "female, low pitch"
        before = self.engine.identity(voice, "hu")
        self.assertEqual(self.speak()["voice_clone_prompt"].name, "prompt 1")
        (design,) = self.designs()
        self.assertEqual((design["instruct"], design["text"]), (voice, "Mintamondat."))
        identity = self.engine.identity(voice, "hu")
        self.assertNotEqual(identity, before)
        self.speak()
        self.engine.release()
        self.speak()
        # Another session, or the same voice after the model was unloaded.
        call = self.speak(engine=engines.OmniVoice())
        self.assertEqual(call["voice_clone_prompt"].name, "prompt 1")
        self.assertEqual(len(self.designs()), 1)
        # The pauses in the recording leave a fifth of the time over. The stored
        # narrator is measured too.
        speeds = [
            call["speed"] for call in self.model.calls if call not in self.designs()
        ]
        self.assertEqual([round(speed, 2) for speed in speeds], [1.25] * 4)
        self.assertEqual(self.engine.identity(voice, "hu"), identity)
        self.speak(lang="sk")
        self.assertEqual(len(self.designs()), 2)
        self.assertEqual(len(list(engines.NARRATORS.iterdir())), 2)
        os.utime(self.engine.narrator_file(voice, "hu"), (1, 1))
        self.assertNotEqual(self.engine.identity(voice, "hu"), identity)

    def test_steps_and_cancelling(self):
        quick, usual = (self.speak(quick=q)["num_step"] for q in (True, False))
        self.assertLess(quick, usual)
        count = len(self.model.calls)
        with self.assertRaises(engines.Cancelled):
            self.engine.speak("Szia.", "female, low pitch", "hu", False, lambda: True)
        self.assertEqual((len(self.model.calls), self.model.hooks), (count, []))

    def test_saved_narrator(self):
        identity = self.engine.identity("@Ági", "hu")
        self.speak("@Ági")
        self.assertEqual(self.copied(), [(0.5, "Szöveg.")])
        self.assertEqual(self.designs(), [])
        self.assertFalse(engines.NARRATORS.exists())
        os.utime(self.clip, (1, 1))
        self.assertNotEqual(self.engine.identity("@Ági", "hu"), identity)

    def test_saved_narrator_is_recorded_again(self):
        self.speak("@Ági")
        self.clip.write_text("0.25")
        os.utime(self.clip, (1, 1))
        self.speak("@Ági")
        self.assertEqual(self.copied()[-1], (0.25, "Szöveg."))

    def test_saved_narrator_reads_with_the_recording_for_the_mood(self):
        identity = self.engine.identity("@Ági", "hu")
        sad = self.root / "sad.wav"
        sad.write_text("0.75")
        narrators.save("Ági", sad, "Szomorú szöveg.", "hu", "sad")
        self.assertNotEqual(self.engine.identity("@Ági", "hu"), identity)
        self.ask.side_effect = ["calm", "sad"]
        self.speak("@Ági")
        self.assertEqual(self.copied(), [(0.5, "Szöveg.")])
        call = self.speak("@Ági")
        self.assertEqual(self.copied()[1:], [(0.75, "Szomorú szöveg.")])
        self.assertEqual(call["voice_clone_prompt"].ref_text, "Szomorú szöveg.")

    def test_design(self):
        audio, rate = self.engine.design("Mese.", "male, elderly", "hu", 0.85)
        self.assertEqual((len(audio), rate), (100, 100))
        call = self.model.calls[-1]
        self.assertEqual(
            [call[k] for k in ("text", "instruct", "language", "speed")],
            ["Mese.", "male, elderly", "hu", 0.85],
        )


class ZonosTests(EngineCase):
    TEXT = "a" * 120

    def speak(self, *seconds, voice="Ginevra", lang="it", gone=lambda: False):
        """Speak with takes of the given lengths. Return the model and the length."""
        engine, model = engines.Zonos(), FakeModel(seconds)
        engine.__dict__["model"] = model
        audio, rate = engine.speak(self.TEXT, voice, lang, False, gone)
        self.assertEqual(model.hooks, [])
        return model, len(audio) / rate

    def test_unlikely_take_is_repeated_once(self):
        usual = engines.spoken_length(self.TEXT)
        for takes, kept, count in (
            ((1.0, 9), 0, 1),
            ((0.6, 9), 0, 1),
            ((1.9, 9), 0, 1),
            ((3, 1.1), 1, 2),
            ((0.3, 1.5), 1, 2),
            ((0.4, 5), 0, 2),
            ((5, 0.4), 1, 2),
            ((3, 3), 0, 2),
        ):
            with self.subTest(takes=takes):
                model, length = self.speak(*(usual * x for x in takes))
                self.assertAlmostEqual(length, usual * takes[kept], places=1)
                seeds = [call["seed"] for call in model.calls]
                self.assertEqual((len(seeds), len(set(seeds))), (count, count))

    def test_only_native_voices_serve_as_reference(self):
        usual = engines.spoken_length(self.TEXT)
        for voice, lang, mode, code in (
            ("Ginevra", "it", "reference", "it"),
            ("Ginevra", "hu", "embedding", "hu"),
            ("Savannah", "en", "reference", "en_us"),
            ("Savannah", "pt", "embedding", "pt_br"),
        ):
            with self.subTest(voice=voice, lang=lang):
                (call,) = self.speak(usual, voice=voice, lang=lang)[0].calls
                self.assertEqual(
                    (call["voice"], call["speaker_mode"], call["language"]),
                    (voice, mode, code),
                )

    def test_saved_narrator_sets_the_pace_in_its_own_language(self):
        clip = self.root / "Ági.wav"
        words = "Őszi szél."
        clip.with_suffix(".txt").write_text(words, encoding="utf-8")
        clip.with_suffix(".json").write_text(json.dumps({"lang": "hu", "text": words}))
        # 12 bytes in 2 seconds. Two of the letters take two bytes each.
        self.patch(engines, "saved_clip", lambda name: (clip, words))
        decoded = SimpleNamespace(decode=lambda: (np.full(200, 0.5), 100))
        reference = SimpleNamespace(from_path=lambda path, transcript: decoded)
        usual = engines.spoken_length(self.TEXT)
        with modules(src={}, src__reference={"VoiceReference": reference}):
            for lang, pace in (("hu", {"speaking_rate": 6}), ("de", None)):
                with self.subTest(lang=lang):
                    (call,) = self.speak(usual, voice="@Ági", lang=lang)[0].calls
                    self.assertEqual(
                        (len(call["speaker_audio"]), call["speaker_sample_rate"]),
                        (200, 100),
                    )
                    self.assertEqual(call.get("condition_values"), pace)
                    self.assertNotIn("voice", call)

    def test_cancelling(self):
        with self.assertRaises(engines.Cancelled):
            self.speak(1, gone=lambda: True)


class FakeHiggs:
    """Speak for a second and run the hooks as the real class does."""

    def __init__(self):
        self.calls, self.hooks = [], []
        self.said, self.most, self.pace = [], 0, 0.0

    register_forward_pre_hook = FakeModel.register_forward_pre_hook

    def encode(self, samples, rate):
        return f"codes of {len(samples)}"

    def generate(self, text, recording=None, words="", seconds=30, seed=1):
        for hook in self.hooks:
            hook(self, ())
        self.calls.append((text, recording, words))
        return np.full(24000, 0.5)

    def room(self, columns):
        self.columns = columns
        return 3

    def run(self, following, width, columns=0):
        """Finish the newest line first. A line stands for its codes."""
        assert columns in (0, self.columns)
        going = []
        while True:
            while len(going) < width and (line := following()):
                if not line.gone():
                    going.append(line)
            if not going:
                return
            self.most = max(self.most, len(going))
            line = going.pop()
            yield line, line

    def sound(self, line):
        """Return a second as loud as the place of the line in ``said``."""
        self.said.append(line)
        return np.full(24000, len(self.said) / 100)

    def line(self, samples):
        """Return the line that a sound belongs to."""
        return self.said[round(samples.max() * 100) - 1]


class Wish(engines.Task):
    """A passage for a listener who may be in a hurry or leave after a take."""

    def __init__(self, text, hurry=False, patience=9):
        super().__init__(text)
        self.hurry, self.patience = hurry, patience
        self.takes = []

    def gone(self):
        return len(self.takes) >= self.patience

    def quick(self):
        return self.hurry

    def spoken(self, final):
        self.takes.append(final)


class HiggsTests(EngineCase):
    def setUp(self):
        super().setUp()
        self.model = FakeHiggs()
        decoded = SimpleNamespace(decode=lambda: (np.full(200, 0.5), 100))
        reference = SimpleNamespace(from_path=lambda path, transcript: decoded)
        fakes = modules(src={}, src__reference={"VoiceReference": reference})
        fakes.start()
        self.addCleanup(fakes.stop)
        self.ask.side_effect = None
        self.ask.return_value = "calm"

    def speak(self, text="Szia.", lang="hu", gone=lambda: False):
        engine = engines.HiggsVoice()
        engine.__dict__["model"] = self.model
        engine.speak(text, "narrator", lang, False, gone)
        return self.model.calls[-1]

    def test_narrator_is_invented_once(self):
        words = narrators.SAMPLES["hu"]
        for _ in range(2):  # Each time in another session.
            self.assertEqual(self.speak(), ("Szia.", "codes of 200", words))
        invented = [text for text, codes, _ in self.model.calls if codes is None]
        self.assertEqual(invented, [words])
        self.speak(lang="de")
        self.assertEqual(
            sorted(p.name for p in engines.NARRATORS.glob("*.wav")),
            ["higgs-de.wav", "higgs-hu.wav"],
        )

    def test_mood_is_set_before_every_sentence(self):
        text, tag = "Jaj, nem! Segítség!", engines.HiggsVoice.TAGS["tense"]
        self.assertEqual(self.speak(text)[0], text)
        self.ask.return_value = "tense"
        self.assertEqual(self.speak(text)[0], f"{tag}Jaj, nem! {tag}Segítség!")
        with self.assertRaises(engines.Cancelled):
            self.speak(gone=lambda: True)
        self.assertEqual(self.model.hooks, [])

    def collect(self, speak, hear):
        """Return all that an engine yields.

        It works in another thread, so that waiting forever is only a failure.
        """
        engine, result = engines.HiggsVoice(), Future()
        engine.__dict__["model"] = self.model
        self.patch(engines.LISTENER, "hear", hear)

        def work():
            try:
                result.set_result(list(speak(engine)))
            except Exception as exc:
                result.set_exception(exc)

        threading.Thread(target=work, daemon=True).start()
        return result.result(10)

    def read(self, texts, hear):
        return self.collect(lambda e: e.read(texts, "narrator", "hu"), hear)

    def together(self, following, hear, *longest):
        return self.collect(
            lambda e: e.together(following, "narrator", "hu", *longest), hear
        )

    def test_chapter_is_read_in_order(self):
        # What is heard in each take, and the seed of the one to keep.
        heard = {
            "az első": (["az első"], 1),
            "a második": (["a má", "a második"], 2),
            "a harmadik": (["a har", ""], 1),
            "a negyedik": (["", "a neg"], 2),
            "az ötödik": (["az ötödik"], 1),
        }
        tag = engines.HiggsVoice.TAGS["tense"]
        self.ask.side_effect = lambda text, choices: (
            "tense" if text == "a második" else "calm"
        )

        def hear(samples, rate, lang):
            line = self.model.line(samples)
            return heard[line.text.removeprefix(tag)][0][line.seed - 1]

        kept = []
        for samples, rate in self.read(list(heard), hear):
            self.assertEqual((len(samples), rate), (24000, 24000))
            line = self.model.line(samples)
            kept.append((line.text, line.seed))
        seeds = [seed for _, seed in heard.values()]
        tagged = [tag + text if text == "a második" else text for text in heard]
        self.assertEqual(kept, list(zip(tagged, seeds)))
        self.assertEqual(self.model.most, 3)
        # Only flawed takes are repeated, and only once.
        self.assertCountEqual(
            [(line.text, line.seed) for line in self.model.said],
            [
                (text, seed)
                for text, (takes, _) in zip(tagged, heard.values())
                for seed in range(1, len(takes) + 1)
            ],
        )
        self.assertEqual(
            {(line.recording, line.words) for line in self.model.said},
            {("codes of 200", narrators.SAMPLES["hu"])},
        )

    def test_moods_are_chosen_a_little_ahead(self):
        tags = engines.HiggsVoice.TAGS
        moods = [*tags, "calm"] * 2
        texts = [f"{mood} {letter}" for mood, letter in zip(moods, "abcdefghijkl")]
        self.ask.side_effect = lambda text, choices: text.split()[0]
        ahead, run = [], self.model.run

        def slowly(following, width, columns):
            def patient():
                line = following()
                time.sleep(0.01)  # Enough to choose the moods of all texts.
                ahead.append(self.ask.call_count - len(ahead) - 1)
                return line

            return run(patient, width, columns)

        self.model.run = slowly
        takes = self.read(texts, lambda samples, rate, lang: None)
        self.assertEqual(
            [self.model.line(samples).text for samples, _ in takes],
            [tags.get(mood, "") + text for mood, text in zip(moods, texts)],
        )
        self.assertEqual(self.ask.call_count, len(texts))
        # Three are said at once.
        self.assertEqual(max(ahead), 3)

    def test_tasks_learn_of_their_takes(self):
        # What is heard in each take, and whether it was the last one.
        cases = (
            (Wish("az első"), ["az első"], [True]),
            (Wish("a második"), ["a má", "a második"], [False, True]),
            (Wish("a harmadik"), ["a har", ""], [False, True]),
            (Wish("a negyedik", patience=0), [], []),
            (Wish("az ötödik", patience=1), ["az ö"], [False]),
            # There is no time to listen to it or to choose a mood.
            (Wish("a hatodik", hurry=True), [], [True]),
            (Wish("a hetedik"), [], []),
        )
        early, late = cases[3][0], cases[6][0]
        late.gone = lambda: late.line is not None  # As soon as the model has it.
        heard = {task.text: takes for task, takes, _ in cases}

        def hear(samples, rate, lang):
            line = self.model.line(samples)
            return heard[line.text][line.seed - 1]

        waiting = iter([task for task, _, _ in cases])
        done = self.together(lambda: next(waiting, None), hear, "a második")
        finished = [task for task, _, takes in cases if takes[-1:] == [True]]
        self.assertCountEqual(done, finished)
        for task, _, takes in cases:
            with self.subTest(task.text):
                self.assertEqual(task.takes, takes)
                self.assertEqual(
                    [line.seed for line in self.model.said if line.text == task.text],
                    list(range(1, len(takes) + 1)),
                )
        kept = [self.model.line(task.best[1]).seed for task in finished]
        self.assertEqual(kept, [1, 2, 1, 1])
        self.assertIsNone(early.line)
        self.assertNotIn(
            "a hatodik", [call.args[0] for call in self.ask.call_args_list]
        )

    def test_tasks_may_arrive_later(self):
        first, second = Wish("az első"), Wish("a második")
        waiting = [first]
        # The listener asks for more after the first passage.
        first.spoken = lambda final: waiting.append(second)
        done = self.together(
            lambda: waiting.pop() if waiting else None,
            lambda samples, rate, lang: None,
            "az első",
        )
        self.assertEqual(done, [first, second])

    def test_room_for_longer_passages_to_come(self):
        columns = []
        for seconds in (0, 30):
            waiting = iter([Wish("Szia.")])
            self.together(
                lambda: next(waiting, None),
                lambda samples, rate, lang: None,
                "Szia.",
                seconds,
            )
            columns.append(self.model.columns)
        # A second has 25 frames.
        self.assertGreaterEqual(columns[1], 30 * 25)
        self.assertLess(columns[0], 30 * 25)

    def test_nothing_to_read(self):
        self.assertEqual(self.read([], MagicMock()), [])

    def test_failed_check_ends_the_chapter(self):
        for count in (1, 5):
            with (
                self.subTest(count=count),
                self.assertRaisesRegex(ValueError, "broken"),
            ):
                self.read(
                    ["Szia."] * count, MagicMock(side_effect=ValueError("broken"))
                )

    def test_graphics_card(self):
        self.patch(engines.HiggsVoice, "folder", lambda engine: "folder")
        for gigabytes, small in (
            (None, None),
            (4.3, None),
            (5.5, True),
            (11, True),
            (11.5, False),
            (24, False),
        ):
            card = SimpleNamespace(total_memory=(gigabytes or 0) * 1e9)
            cuda = SimpleNamespace(
                is_available=lambda: gigabytes is not None,
                get_device_properties=lambda index: card,
            )
            with (
                self.subTest(gigabytes=gigabytes),
                modules(torch={"cuda": cuda}),
                patch.object(higgs, "Higgs") as load,
            ):
                if small is None:
                    with self.assertRaisesRegex(RuntimeError, "graphics card"):
                        engines.HiggsVoice().model
                    load.assert_not_called()
                else:
                    engines.HiggsVoice().model
                    load.assert_called_once_with("folder", "cuda", small=small)

    def test_installed(self):
        for version, missing, expected in (
            ("4.57.1", "", False),
            ("5.2.9", "", False),
            ("5.3.0", "", True),
            ("5.10", "", True),
            ("5.3.0", "torchaudio", False),
        ):
            with (
                self.subTest(version=version, missing=missing),
                patch.object(engines, "find_spec", lambda name: name != missing),
                patch("importlib.metadata.version", return_value=version),
            ):
                self.assertEqual(engines.HiggsVoice().installed(), expected)


class Reader(engines.Engine):
    """Speak the given takes one after the other."""

    key = "reader"

    def __init__(self, *takes):
        super().__init__()
        self.takes, self.seeds = list(takes), []

    def take(self, text, voice, lang, quick, gone, mood, seed):
        self.seeds.append(seed)
        return self.takes[len(self.seeds) - 1], RATE


class SpeakTests(EngineCase):
    """A text without punctuation that takes two seconds to say."""

    TEXT = "aaaa bbbb cccc dddd eeee ffff"

    def speak(self, *takes, heard=None, quick=False):
        """Return the loudness, the seconds and the number of takes."""
        engine, self.hear = Reader(*takes), MagicMock(side_effect=heard or [None] * 2)
        self.patch(engines.LISTENER, "hear", self.hear)
        samples, rate = engine.speak(self.TEXT, "any", "hu", quick, lambda: False)
        self.assertEqual(len(set(engine.seeds)), len(engine.seeds))
        return samples.max(), round(len(samples) / rate, 1), len(engine.seeds)

    def test_better_take_is_kept(self):
        first, second = sound((2, 0.5)), sound((2, 0.25))
        stutter, worse = "aa" + self.TEXT, "aaaa"
        for heard, expected in (
            ([self.TEXT], (0.5, 2, 1)),
            ([stutter, self.TEXT], (0.25, 2, 2)),
            ([stutter, worse], (0.5, 2, 2)),
            ([worse, stutter], (0.25, 2, 2)),
        ):
            with self.subTest(heard=heard):
                self.assertEqual(self.speak(first, second, heard=heard), expected)

    def test_kept_take_is_mended(self):
        # A click and silence, and two long pauses inside the phrase.
        start, pause = ((0.05, 0.1), (0.5, 0)), (0.8, 0)
        halting = sound(*start, (1, 0.5), pause, (0.5, 0.5), pause, (0.5, 0.5))
        self.assertEqual(self.speak(halting, halting), (0.5, 2.4, 2))
        # While the listener waits, pauses are only shortened.
        self.assertEqual(self.speak(halting, halting, quick=True), (0.5, 2.4, 1))

    def test_chapter_is_read_in_order(self):
        engine = Reader(*(sound((2, level)) for level in (0.5, 0.25, 0.75)))
        heard = ["aa" + self.TEXT, self.TEXT, self.TEXT]
        self.patch(engines.LISTENER, "hear", MagicMock(side_effect=heard))
        passages = engine.read([self.TEXT] * 2, "any", "hu")
        self.assertEqual(
            [(samples.max(), rate) for samples, rate in passages],
            [(0.25, RATE), (0.75, RATE)],
        )
        self.assertEqual(engine.seeds, [1, 2, 1])

    def test_hurry(self):
        good, endless = sound((2, 0.25)), sound((9, 0.5))
        self.assertEqual(self.speak(good, quick=True), (0.25, 2, 1))
        self.assertEqual(self.speak(endless, good, quick=True), (0.25, 2, 2))
        self.hear.assert_not_called()


class ListenerTests(EngineCase):
    def setUp(self):
        super().setUp()
        self.patch(engines, "find_spec", lambda name: True)
        self.listener = engines.Listener()

    def test_speech_goes_on_without_it(self):
        samples = sound((1, 0.5))
        for error in (
            engines.Downloading("1 GB"),
            RuntimeError("no network"),
            OSError("broken file"),
        ):
            with (
                self.subTest(error=error),
                patch.object(self.listener, "model_folder", side_effect=error) as find,
            ):
                self.assertIsNone(self.listener.hear(samples, RATE, "hu"))
                find.assert_called_once()
                # There is no recognizer for this language.
                self.assertIsNone(self.listener.hear(samples, RATE, "ja"))
                find.assert_called_once()

    def test_one_language_is_loaded_at_a_time(self):
        loaded = []

        def load(path):
            loaded.append(path)
            return MagicMock()

        loader = SimpleNamespace(from_pretrained=load)
        tokenizer = SimpleNamespace(from_pretrained=lambda path: None)
        self.patch(self.listener, "model_folder", lambda: self.listener.repo)
        with modules(
            transformers={"Wav2Vec2ForCTC": loader, "Wav2Vec2CTCTokenizer": tokenizer}
        ):
            for lang in ("hu", "hu", "de"):
                self.assertTrue(self.listener.prepare(lang))
            self.listener.release()
            self.assertFalse(self.listener.loaded())
            self.listener.prepare("de")
        self.assertEqual(
            [path.rpartition("-")[2] for path in loaded],
            ["hungarian", "german", "german"],
        )


class NumberTests(EngineCase):
    def test_spoken_length(self):
        self.assertEqual(
            engines.spoken_length("ab " * 30), engines.spoken_length("ab" * 30)
        )
        self.assertGreater(
            engines.spoken_length("本" * 9), engines.spoken_length("a" * 9)
        )

    def test_numbers_become_words(self):
        def num2words(number, lang, to="cardinal"):
            if lang == "xx":
                raise NotImplementedError
            return f"<{number} {to}>"

        text = "In 1984, 12,345 cats and 1.234.567 dogs."
        with modules(num2words={"num2words": num2words}):
            self.assertEqual(
                engines.spell_numbers(text, "hu"),
                "In <1984 cardinal>, <12345 cardinal> cats and <1234567 cardinal> dogs.",
            )
            self.assertIn("<1984 year>", engines.spell_numbers(text, "en"))
            self.assertEqual(engines.spell_numbers(text, "xx"), text)
        with patch.dict(sys.modules, num2words=None):
            self.assertEqual(engines.spell_numbers(text, "hu"), text)


class FakeEngine(engines.Engine):
    """An engine that speaks at once and counts how often it was unloaded."""

    size = "1 GB"

    def __init__(self, key, suits=True, languages=None, ready=True, **voices):
        super().__init__()
        self.key, self.label, self.languages = key, key.title(), languages
        self.names = voices or {"any": ""}
        self.suitable, self.ready = suits, ready
        self.mark, self.released, self.error = "1", 0, None

    def installed(self):
        return True

    def suits(self):
        return self.suitable

    def folder(self):
        return "folder" if self.ready else None

    def built_in(self):
        return {name: {"label": name, "lang": x} for name, x in self.names.items()}

    def identity(self, voice, lang):
        return self.mark

    def speak(self, text, voice, lang, quick, gone):
        self.model = "model"
        if self.error:
            raise self.error
        return np.full(100, 0.5), 100

    def release(self):
        self.__dict__.pop("model", None)
        self.released += 1


class WorkerTests(EngineCase):
    def setUp(self):
        super().setUp()
        self.omni, self.zonos = FakeEngine("omni"), FakeEngine("zonos")
        self.patch(live, "ENGINES", {"omni": self.omni, "zonos": self.zonos})
        clip = self.root / "Ági.wav"
        clip.with_suffix(".txt").write_text("Szöveg.", encoding="utf-8")
        clip.with_suffix(".json").write_text(
            '{"lang": "hu", "text": "Szöveg."}', "utf-8"
        )
        self.patch(engines, "saved_clip", lambda name: (clip, "Szöveg."))

    def test_known_voices(self):
        for voice, lang, known in (
            ("ef_dora", "es", True),
            ("ef_dora", "", True),
            ("omni:any", "hu", True),
            ("omni:@Ági", "hun", True),
            ("omni:@Unknown", "hu", False),
            ("omni:other", "hu", False),
            ("nothing:any", "hu", False),
            ("omni:any", "", False),
            ("omni:any", "../x", False),
            ("omni:any", "hu\n", False),
            ("omni:any", "HU", False),
            ("omni:any", None, False),
            (["omni:any"], "hu", False),
        ):
            with self.subTest(voice=voice, lang=lang):
                self.assertEqual(live.known_voice(voice, lang), known)

    def test_cache_keys(self):
        # Changing this key would orphan the narration that readers already have.
        key = json.dumps(["live-v1", "ef_dora", "Hola"]).encode()
        for lang in ("", "es"):
            self.assertEqual(
                live.cache_file("Hola", "ef_dora", lang).stem,
                hashlib.sha256(key).hexdigest(),
            )
        files = {live.cache_file("Hola", "omni:any", lang) for lang in ("es", "pt")}
        self.omni.mark = "2"
        files.add(live.cache_file("Hola", "omni:any", "es"))
        files.add(live.cache_file("Hola", "zonos:any", "es"))
        # Passages from before a change to the engines are spoken again.
        self.patch(live, "RECIPE", live.RECIPE + 1)
        files.add(live.cache_file("Hola", "zonos:any", "es"))
        self.assertEqual(len(files), 5)

    def test_narrate_with_an_engine(self):
        self.zonos.model = "model"
        result = json.loads(live.narrate("Szia.", "omni:any", "hu"))
        self.assertEqual([word[1:3] for word in result["words"]], [[0, 0]])
        self.assertTrue(base64.b64decode(result["audio"]).startswith(b"RIFF"))
        # Only one large model fits on a graphics card.
        self.assertEqual((self.omni.released, self.zonos.released), (0, 1))
        self.assertEqual((self.omni.loaded(), self.zonos.loaded()), (True, False))
        live.narrate("Szia.", "omni:any", "hu")
        self.assertEqual((self.omni.released, self.zonos.released), (0, 1))
        for error, message, released in (
            (RuntimeError("CUDA out of memory. Tried 2 GB"), "too little free", 1),
            (RuntimeError("Broken"), "Broken", 1),
        ):
            self.omni.error = error
            with self.assertRaisesRegex(RuntimeError, message):
                live.narrate("Szia.", "omni:any", "hu")
            self.assertEqual(self.omni.released, released)

    def test_waiting_passage_is_dropped_when_the_reader_left(self):
        with (
            patch.object(live, "narrate") as narrate,
            self.assertRaises(live.Cancelled),
        ):
            live.passage("Szia.", "omni:any", "hu", gone=lambda: True)
        narrate.assert_not_called()
        self.assertFalse(live.LOCK.locked())

    def test_models_are_unloaded_after_a_while(self):
        server = self.serve()
        now = time.monotonic()

        def unloaded(spoke):
            server.spoke, before = spoke, self.omni.released
            server.service_actions()
            return self.omni.released > before

        # Stop the regular calls, so that only the ones below count.
        server.shutdown()
        old = now - live.RESTING - 1
        with live.LOCK:
            self.assertFalse(unloaded(old))
        self.assertFalse(unloaded(now))
        with patch.object(live.LISTENER, "release") as release:
            self.assertTrue(unloaded(old))
        release.assert_called_once()
        self.assertFalse(unloaded(server.spoke))

    def test_offer(self):
        self.omni.suitable = False
        self.zonos.ready = False
        self.zonos.languages = frozenset({"hu", "de"})
        self.zonos.several = True
        offer = live.offer()
        self.assertRegex(offer, r"^[\w-]+$")
        first, second = json.loads(
            base64.urlsafe_b64decode(offer + "=" * (-len(offer) % 4))
        )
        self.assertEqual(
            (first["label"], first["langs"], first["download"]),
            ("Zonos", ["de", "hu"], "1 GB"),
        )
        self.assertEqual((second["langs"], second["download"]), (None, ""))
        self.assertEqual((first["several"], second["several"]), (True, False))
        self.assertEqual(
            {voice: info["lang"] for voice, info in second["voices"].items()},
            {"omni:any": "", "omni:@Ági": "hu"},
        )
        for engine in (self.omni, self.zonos):
            engine.installed = lambda: False
        self.assertEqual(live.offer(), "")

    def test_requests(self):
        server = self.serve()
        body = json.dumps({"text": "Szia.", "voice": "omni:any", "lang": "hu"})
        request = (
            "POST /speak HTTP/1.0\r\nOrigin: null\r\nX-Libris-Key: test-key\r\n"
            f"Host: 127.0.0.1:{server.server_port}\r\n"
            f"Content-Length: {len(body)}\r\n\r\n{body}"
        ).encode()

        def connect():
            client = socket.create_connection(("127.0.0.1", server.server_port), 5)
            self.addCleanup(client.close)
            client.sendall(request)
            return client

        self.omni.error = live.Downloading("Downloading Omni")
        head, _, answer = connect().makefile("rb").read().partition(b"\r\n\r\n")
        self.assertIn(b" 202 ", head)
        self.assertEqual(json.loads(answer), {"wait": "Downloading Omni"})
        started, stopped = threading.Event(), threading.Event()

        def speak(text, voice, lang, quick, gone):
            started.set()
            deadline = time.monotonic() + 5
            while not gone() and time.monotonic() < deadline:
                time.sleep(0.01)
            if gone():
                stopped.set()
                raise live.Cancelled

        self.patch(self.omni, "speak", speak)
        with patch.object(live.SpeechHandler, "reply") as reply:
            client = connect()
            self.assertTrue(started.wait(5))
            self.assertFalse(stopped.wait(0.1))
            client.close()
            self.assertTrue(stopped.wait(5))
            with live.LOCK:
                reply.assert_not_called()


class Chorus(FakeEngine):
    """Speak all passages at once, except for those that the test holds back."""

    several = True

    def __init__(self):
        super().__init__("chorus")
        self.pace, self.calls, self.seconds = 0.0, 0, 0.01
        self.said, self.going = [], []
        self.held, self.flawed = set(), set()

    def together(self, following, voice, lang, longest, seconds=0):
        self.calls += 1
        self.going = []
        self.model = SimpleNamespace(pace=self.pace)
        while True:
            if self.error:
                raise self.error
            while task := following():
                if not task.gone():
                    task.line = SimpleNamespace(frames=0)
                    self.said.append(task.text)
                    self.going.append(task)
            self.going = [task for task in self.going if not task.gone()]
            if not self.going:
                return
            for task in list(self.going):
                flawed = task.text in self.flawed
                if task.text in self.held or (flawed and task.best):
                    continue
                samples = round(self.seconds * live.RATE)
                task.best = 0.0, np.full(samples, 0.25 if flawed else 0.5)
                task.spoken(not flawed)
                if not flawed:
                    self.going.remove(task)
                    yield task
            time.sleep(0.001)


class QueueTests(EngineCase):
    def setUp(self):
        super().setUp()
        self.engine, self.omni = Chorus(), FakeEngine("omni")
        self.patch(live, "ENGINES", {"chorus": self.engine, "omni": self.omni})
        self.queue = live.Queue()
        self.patch(live, "QUEUE", self.queue)
        self.addCleanup(self.rest)
        self.addCleanup(self.queue.clear)

    def rest(self):
        """Wait until the worker thread has ended."""
        if thread := self.queue.thread:
            thread.join(5)
        self.assertIsNone(self.queue.thread)
        self.assertFalse(live.LOCK.locked())

    def until(self, condition):
        """Wait for the worker thread."""
        end = time.monotonic() + 5
        while not condition():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.001)

    def request(self, *texts, voice="chorus:any", quick=False, silent=False, rate=1):
        return self.queue.passage(texts, voice, "hu", quick, silent, rate)

    def later(self, *texts, **options):
        """Return the message of a request that is not answered in time."""
        with (
            patch.object(live.Queue, "PATIENCE", 0.02),
            self.assertRaises(live.Later) as caught,
        ):
            self.request(*texts, **options)
        return str(caught.exception)

    def stored(self, *texts):
        return [bool(live.recall(text, "chorus:any", "hu")) for text in texts]

    def test_passages_are_spoken_at_once(self):
        self.engine.held = {"b", "c"}
        speech = json.loads(self.request("a", "b", "c"))
        self.assertTrue(base64.b64decode(speech["audio"]).startswith(b"RIFF"))
        self.assertEqual([word[1:3] for word in speech["words"]], [[0, 0]])
        self.assertEqual((self.engine.said, self.engine.calls), (["a", "b", "c"], 1))
        self.assertTrue(live.LOCK.locked())
        self.later("b", "c")
        self.engine.held = {"c"}
        # It goes on between two requests.
        self.until(lambda: self.stored("b") == [True])
        self.request("b", "c", "d")
        self.engine.held = set()
        self.until(lambda: self.stored("c", "d") == [True, True])
        for text in "cdab":
            self.request(text)
        self.assertEqual(self.engine.said, ["a", "b", "c", "d"])
        self.rest()

    def test_passages_that_nobody_needs_are_dropped(self):
        self.engine.held = {"a", "b", "c"}
        self.later("a", "b")
        self.until(lambda: self.engine.said == ["a", "b"])
        self.later("b", "c")
        self.until(lambda: [task.text for task in self.engine.going] == ["b", "c"])
        # The listener went back.
        self.later("a", "b")
        self.until(lambda: [task.text for task in self.engine.going] == ["b", "a"])
        self.assertEqual(self.engine.said, ["a", "b", "c", "a"])

    def test_page_that_has_left(self):
        def leave():
            with self.queue.changed:
                self.queue.asked -= live.Queue.MEMORY

        for leaving, texts in ((leave, ["a", "b"]), (self.queue.clear, ["c", "d"])):
            with self.subTest(leaving.__name__):
                self.engine.held, self.engine.said = set(texts), []
                self.later(*texts)
                self.until(lambda: self.engine.said == texts)
                leaving()
                self.rest()
                self.assertEqual(self.stored(*texts), [False, False])
                self.engine.held = set()
                self.request(*texts)
                self.request(texts[1])
                self.assertEqual(self.engine.said, texts * 2)
                self.rest()

    def test_closed_connection(self):
        self.engine.held = {"a"}
        with self.assertRaises(live.Cancelled):
            self.queue.passage(
                ["a"], "chorus:any", "hu", True, True, 1, gone=lambda: True
            )
        # The page may only have moved on by a passage.
        self.until(lambda: self.engine.going)
        self.later("a")
        self.engine.held = set()
        self.request("a")
        self.assertEqual(self.engine.said, ["a"])

    def test_silent_page_waits_until_it_can_go_on(self):
        self.patch(live, "spoken_length", len)
        self.patch(live.Queue, "SOUND", 0)
        self.patch(live.Queue, "SPARE", 0)
        first, second = "a" * 10, "b" * 10
        texts, self.engine.held, self.engine.seconds = (first, second), {second}, 10
        self.request(*texts)
        line, model = self.queue.wanted[second].line, self.engine.model
        # The second one lasts 250 frames and is needed after 10 seconds.
        for pace, frames, message in (
            (0.0, 0, "Preparing speech…"),
            (0.125, 0, "Preparing speech · about 30 seconds…"),
            (0.125, 169, "Preparing speech · about 10 seconds…"),
        ):
            model.pace, line.frames = pace, frames
            with self.subTest(pace=pace, frames=frames):
                self.assertEqual(self.later(*texts, quick=True, silent=True), message)
                self.assertTrue(self.request(*texts, quick=True))
        line.frames = 170
        self.assertTrue(self.request(*texts, quick=True, silent=True))
        self.assertEqual(self.engine.said, [first, second])

    def test_delay(self):
        self.patch(live, "spoken_length", len)
        ready, short, waits = "ready", "takes only 4 seconds", "waits"
        # Each passage with its seconds, and how many of its 25 frames in a second
        # have been said.
        for pace, rate, check, spare, passages, expected in (
            (None, 1, 0, 5, [(10, ready), (10, ready)], 0),
            (None, 1, 0, 0, [(10, ready), (10, 0)], None),
            (0, 1, 0, 0, [(10, 0)], None),
            (0.125, 1, 0, 0, [(10, 0)], 31.25),
            (0.125, 1, 0, 0, [(10, 170)], 10),
            # Passages are spoken at once, and the second is needed later.
            (0.125, 1, 0, 0, [(10, 0), (10, 0)], 31.25),
            (0.125, 1, 0, 0, [(10, ready), (10, 0)], 21.25),
            (0.125, 2, 0, 0, [(10, ready), (10, 0)], 26.25),
            (0.125, 1, 0, 0, [(10, short), (10, 0)], 27.25),
            (0.03125, 1, 0, 0, [(10, ready), (10, 0)], 0),
            # The third one starts after 10 seconds, when the first is finished, and
            # takes 62.5. The fourth has the same place after one of 3.125 seconds.
            (0.125, 1, 0, 0, [(10, 170), (10, 90), (20, waits)], 52.5),
            (0.125, 1, 0, 0, [(10, 170), (10, 90), (1, waits), (20, waits)], 54.625),
            # Takes are checked one after another.
            (0.125, 1, 0.25, 0, [(10, 0)], 33.75),
            (0.125, 1, 0.25, 0, [(1, 25), (10, 250)], 1.75),
            # Each may take a little longer than that.
            (0.125, 1, 0, 5, [(10, 0), (10, 0)], 36.25),
            (0.03125, 1, 0, 5, [(10, ready), (10, 0)], 2.8125),
        ):
            with self.subTest(pace=pace, rate=rate, spare=spare, passages=passages):
                self.engine.release()
                if pace is not None:
                    self.engine.model = SimpleNamespace(pace=pace)
                self.queue.SOUND, self.queue.SPARE = check, spare
                self.queue.wanted = {}
                for letter, (seconds, state) in zip("abcd", passages):
                    text = letter * seconds
                    task = live.Wanted(text, "chorus:any", "hu", self.queue)
                    if state in (ready, short):
                        task.payload = b"speech"
                        if state == short:
                            task.best = 0.0, np.zeros(4 * live.RATE)
                    elif state != waits:
                        task.line = SimpleNamespace(frames=state)
                    self.queue.wanted[text] = task
                self.assertEqual(self.queue.delay(rate), expected)

    def test_flawed_take_is_only_for_a_page_in_a_hurry(self):
        self.engine.flawed = {"a"}
        self.assertEqual(self.later("a"), "Preparing speech…")
        flawed = self.request("a", quick=True)
        self.later("a")
        self.assertEqual(self.stored("a"), [False])
        self.engine.flawed = set()
        good = self.request("a")
        self.assertNotEqual(good, flawed)
        self.assertEqual(live.recall("a", "chorus:any", "hu"), good)
        self.assertEqual(self.engine.said, ["a"])

    def test_failures(self):
        for texts, error, message, released in (
            (["a", "b"], RuntimeError("Broken"), "^Broken$", 0),
            (["c", "d"], live.Downloading("1 GB left"), "^1 GB left$", 0),
            (["e", "f"], RuntimeError("CUDA out of memory."), "too little free", 1),
        ):
            with self.subTest(error=error):
                self.engine.error, self.engine.said = error, []
                before = self.engine.released
                with self.assertRaisesRegex(type(error), message):
                    self.request(*texts)
                self.rest()
                self.assertEqual(self.engine.released - before, released)
                self.engine.error = None
                self.request(*texts)
                self.request(texts[1])
                self.assertEqual(self.engine.said, texts)
                self.rest()

    def test_failure_between_two_requests(self):
        def fail(*texts):
            self.engine.held, self.engine.said = set(texts), []
            self.later(*texts)
            self.until(lambda: self.engine.said == list(texts))
            self.engine.error = RuntimeError("Broken")
            self.rest()
            self.engine.error, self.engine.held, self.engine.said = None, set(), []

        fail("a", "b")
        with self.assertRaisesRegex(RuntimeError, "^Broken$"):
            self.request("a", "b")
        self.request("a", "b")
        self.request("b")
        self.assertEqual(self.engine.said, ["a", "b"])
        # The page asks for something else, or much later.
        for failed, texts, voice, seconds in (
            (["c", "d"], ["e", "d"], "chorus:any", 0),
            (["f"], ["f"], "chorus:other", 0),
            (["g"], ["g"], "chorus:any", live.Queue.MEMORY),
        ):
            with self.subTest(failed=failed, texts=texts, voice=voice):
                fail(*failed)
                self.queue.asked -= seconds
                calls = self.engine.calls
                self.request(*texts, voice=voice)
                self.request(texts[-1], voice=voice)
                self.assertEqual(self.engine.said, texts)
                self.assertEqual(self.engine.calls, calls + 1)

    def test_requests(self):
        server = self.serve()
        data = {"text": "a", "next": ["b"], "voice": "chorus:any", "lang": "hu"}
        self.engine.held = {"a", "b"}
        with patch.object(live.Queue, "PATIENCE", 0.02):
            status, answer = self.post(server, "/speak", data)
        self.assertEqual(
            (status, json.loads(answer)), (202, {"wait": "Preparing speech…"})
        )
        self.until(lambda: self.engine.going)
        # Another engine gets the card at once, although the passages are held.
        other = {"text": "a", "voice": "omni:any", "lang": "hu"}
        self.assertEqual(self.post(server, "/speak", other)[0], 200)
        self.assertEqual(self.engine.released, 1)
        self.engine.held = set()
        status, answer = self.post(server, "/speak", data)
        self.assertEqual((status, answer), (200, live.recall("a", "chorus:any", "hu")))
        with patch.object(self.queue, "passage", return_value=b"{}") as passage:
            for extra, expected in (
                ({}, (False, False, 1)),
                ({"quick": True, "rate": 1.5}, (True, False, 1.5)),
                ({"silent": True}, (False, True, 1)),
            ):
                with self.subTest(extra=extra):
                    self.post(server, "/speak", {**data, **extra})
                    self.assertEqual(
                        passage.call_args.args[:6],
                        (["a", "b"], "chorus:any", "hu", *expected),
                    )


class PauseTests(unittest.TestCase):
    RATE = 1000

    def record(self, *stretches):
        """Return speech and silence in turns, starting with silence."""
        return np.concatenate(
            [
                np.full(round(seconds * self.RATE), 0.5 * (i % 2))
                for i, seconds in enumerate(stretches)
            ]
        )

    def check(self, text, samples, expected):
        marks = timed_speech.share_words(text, samples, self.RATE)
        self.assertEqual([m[0] for m in marks], [m[0] for m in expected])
        for actual, wanted in zip(marks, expected):
            for a, b in zip(actual[1:], wanted[1:]):
                self.assertAlmostEqual(a, b, delta=0.03, msg=str(marks))

    def test_pauses(self):
        samples = self.record(0.5, 1, 0.05, 1, 0.4, 1, 0.2)
        self.assertEqual(
            [[round(x, 2) for x in gap] for gap in timed_speech.pauses(samples, 1000)],
            [[0, 0.5], [2.55, 2.95], [3.95, 4.15]],
        )
        self.assertEqual(timed_speech.pauses(np.zeros(1000), 1000), [(0, 1), (1, 1)])

    def test_words_follow_the_pauses(self):
        self.check(
            "aaaa bbbb, cccc dddd.",
            self.record(0.5, 2, 0.5, 2, 0.5),
            [("aaaa", 0.5, 1.5), ("bbbb", 1.5, 2.5), ("cccc", 3, 4), ("dddd", 4, 5)],
        )
        # The comma belongs to the second pause. The first is a hesitation.
        marks = timed_speech.share_words(
            "aaaa bbbb cccc, dddd", self.record(0, 1, 0.3, 2, 0.3, 1), self.RATE
        )
        self.assertAlmostEqual(marks[2][2], 3.3, delta=0.03)
        self.assertAlmostEqual(marks[3][1], 3.6, delta=0.03)

    def test_unusual_recordings(self):
        for samples in (np.zeros(1000), np.zeros(0), self.record(0, 0.005)):
            marks = timed_speech.share_words("One, two.", samples, self.RATE)
            self.assertEqual([m[0] for m in marks], ["One", "two"])
            self.assertTrue(all(0 <= a <= b <= 1.01 for _, a, b in marks), marks)
        self.assertEqual(
            timed_speech.share_words("…", self.record(0, 1), self.RATE), []
        )
