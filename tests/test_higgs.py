import unittest
from contextlib import contextmanager
from dataclasses import replace
from importlib.util import find_spec
from types import SimpleNamespace
from unittest.mock import patch

from libris import higgs


@unittest.skipUnless(find_spec("torch"), "PyTorch is not installed")
class DelayTests(unittest.TestCase):
    def test_each_book_starts_one_frame_later(self):
        import torch

        codes = torch.arange(5 * higgs.BOOKS).reshape(5, higgs.BOOKS)
        rows = higgs.delay(codes)
        self.assertEqual(rows.shape, (5 + higgs.BOOKS - 1, higgs.BOOKS))
        for book in range(higgs.BOOKS):
            self.assertEqual(
                rows[:, book].tolist(),
                [higgs.BEGIN] * book
                + codes[:, book].tolist()
                + [higgs.END] * (higgs.BOOKS - 1 - book),
            )
        self.assertTrue(torch.equal(higgs.undelay(rows), codes))


@unittest.skipUnless(
    find_spec("torch") and find_spec("transformers"), "Requires Transformers"
)
class RunTests(unittest.TestCase):
    """Speak with a tiny model that knows nothing."""

    def setUp(self):
        import torch

        self.addCleanup(torch.set_num_threads, torch.get_num_threads())
        torch.set_num_threads(1)  # Faster for so small a model.
        torch.manual_seed(0)
        body = higgs.text_model(
            {
                "vocab_size": 300,
                "hidden_size": 64,
                "intermediate_size": 128,
                "num_hidden_layers": 2,
                # Two heads for each of two keys would hide a wrong order.
                "num_attention_heads": 6,
                "num_key_value_heads": 2,
                "head_dim": 16,
            }
        )
        self.model = model = higgs.Higgs.__new__(higgs.Higgs)
        model.device = "cpu"
        # With 64 bits, rounding in larger batches cannot change a choice.
        model.body = body.double().eval()
        model.audio = torch.randn(higgs.BOOKS * higgs.ENTRIES, 64).double() * 0.3
        model.audio[higgs.END] *= 6  # So that some lines end before their limit.
        model.offsets = torch.arange(higgs.BOOKS) * higgs.ENTRIES
        model.voices, model.pace = {}, 0.0
        model.tokenizer = SimpleNamespace(
            encode=lambda text, **_: SimpleNamespace(ids=[ord(c) % 300 for c in text])
        )
        voice = higgs.delay(torch.randint(0, 1024, (30, higgs.BOOKS)))
        self.lines = [
            higgs.Line("Szia! " * count, recording, "abc", seconds, seed)
            for count, recording, seconds, seed in (
                (1, voice, 2, 1),
                (35, None, 4, 2),
                (5, voice, 1, 3),
                (1, voice, 2, 4),
                (11, None, 3, 5),
                (15, voice, 2, 6),
                (2, None, 3, 7),
            )
        ]

    def run_lines(self, width, columns=0):
        """Return the codes of each line, or None if it was left out."""
        waiting, codes = list(self.lines), {}
        for line, found in self.model.run(
            lambda: waiting.pop(0) if waiting else None, width, columns
        ):
            self.assertNotIn(line, codes)
            codes[line] = found.tolist()
        return [codes.get(line) for line in self.lines]

    def check(self, width, expected, columns=0):
        """Compare the codes, without the slow report on every number."""
        codes = self.run_lines(width, columns)
        same = [a == b for a, b in zip(codes, expected)]
        self.assertEqual(same, [True] * len(self.lines))

    @contextmanager
    def run_out_of_memory(self, when, every):
        """Fail in the middle of the model, and list the batch sizes then.

        Args:
            when: "start" or "step".
            every: Fail at each of this many calls.
        """
        import torch

        calls, failures = [], []

        def fail(layer, args, options):
            row = options["past_key_values"].row
            size = len(args[0]) if row is None else row + 1
            if failures:
                self.assertLess(size, failures[-1])
            if when == ("step" if row is None else "start"):
                calls.append(size)
                if len(calls) % every == 0 and (size > 1 or every == 1):
                    failures.append(size)
                    raise torch.cuda.OutOfMemoryError("test")

        hook = self.model.body.layers[1].register_forward_pre_hook(
            fail, with_kwargs=True
        )
        try:
            yield failures
        finally:
            hook.remove()

    def states(self, memory):
        """Return what the model says after prompts and frames that are given."""
        import torch

        self.model.voices = {}  # Those of another memory may be rounded.
        passages = [
            self.model.start(line, memory, i) for i, line in enumerate(self.lines[:3])
        ]
        states = [p.state for p in passages]
        for count in (3, 3, 3, 1):  # One passage alone needs no mask.
            for passage in passages[:count]:
                row = self.lines[0].recording[len(passage.rows)]
                passage.add(row, int(row[0]))
            self.model.step(passages[:count], memory)
            states += [p.state for p in passages[:count]]
        return torch.stack(states)

    def test_attention_equals_that_of_transformers(self):
        import torch

        config, states = self.model.body.config, []
        self.assertEqual(config._attn_implementation, "libris")
        for name in ("libris", "sdpa"):
            config._attn_implementation = name
            states.append(self.states(higgs.Memory(config, self.model.audio)))
        torch.testing.assert_close(*states)

    def test_memory_keeps_32_bits_in_16(self):
        import torch

        model, config = self.model, self.model.body.config
        for given, kept in (
            (torch.float64, torch.float64),
            (torch.float32, torch.float16),
            (torch.bfloat16, torch.bfloat16),
        ):
            with self.subTest(given):
                model.body.to(given)
                model.audio = model.audio.to(given)
                memory = higgs.Memory(config, model.audio)
                states = self.states(memory)
                self.assertEqual({layer.dtype for layer in memory.layers}, {kept})
                # A memory of 64 bits rounds none of these.
                exact = self.states(higgs.Memory(config, model.audio.double()))
                limit = 1e-3 if given != kept else 0
                torch.testing.assert_close(states, exact, rtol=0, atol=limit)

    def test_memory_holds_all_that_was_said(self):
        import torch

        model, lines = self.model, self.lines[:3]
        memory = higgs.Memory(model.body.config, model.audio)
        passages = [model.start(line, memory, i) for i, line in enumerate(lines)]
        for _ in range(20):
            for passage, row in zip(passages, model.choose(passages)):
                passage.add(row, int(row[0]))
            model.step(passages, memory)
        for line, passage in zip(lines, passages):
            prompt = model.prompt(line.text, line.recording, line.words)
            said = model.frames(torch.stack(passage.rows))
            with torch.inference_mode():
                whole = model.body(
                    inputs_embeds=torch.cat([*prompt, said])[None], use_cache=False
                ).last_hidden_state[0, -1]
            torch.testing.assert_close(passage.state, whole)

    def test_each_voice_is_read_once(self):
        import torch

        model, voice = self.model, self.lines[0].recording
        other = higgs.delay(torch.randint(0, 1024, (30, higgs.BOOKS)))
        voices = (voice, "abc"), (other, "abc"), (voice, "xyz" * 9), (None, "")
        alone = []
        for given in voices:
            model.voices = {}
            self.lines = [higgs.Line("Szia!", *given, seconds=0.5)]
            alone += self.run_lines(1)
        # Only the voices differ, so another one would be noticed.
        self.assertEqual(len({str(codes) for codes in alone}), len(voices))
        self.lines = [higgs.Line("Szia!", *given, seconds=0.5) for given in voices * 2]
        for width in (1, 3):
            model.voices = {}
            with (
                self.subTest(width=width),
                patch.object(model, "listen", wraps=model.listen) as listen,
            ):
                for _ in range(2):
                    self.check(width, alone * 2)
                starts = [call.args[3] for call in listen.call_args_list]
                self.assertEqual(starts.count(0), len(voices))

    def test_neighbors_do_not_matter(self):
        alone = self.run_lines(1)
        limits = [line.seconds * higgs.FRAMES_PER_SECOND for line in self.lines]
        early = [len(codes) < limit for codes, limit in zip(alone, limits)]
        self.assertEqual(set(early), {True, False})
        # The first and the fourth line differ only in their seeds.
        self.assertNotEqual(alone[0], alone[3])
        for width, columns in ((2, 0), (3, 0), (3, 150), (8, 0)):
            with self.subTest(width=width, columns=columns):
                self.check(width, alone, columns)

    def test_lines_that_are_gone_are_left_out(self):
        every, alone = self.lines, self.run_lines(1)
        # The first three lines start together, and the fourth one has to wait.
        for place, frames in ((0, 10), (1, 10), (2, 10), (3, 0), (3, 10)):
            with self.subTest(place=place, frames=frames):
                line = replace(every[place], frames=0)
                line.gone = lambda: line.frames >= frames
                self.lines = [*every[:place], line, *every[place + 1 :]]
                self.check(3, [*alone[:place], None, *alone[place + 1 :]])
                self.assertEqual(line.frames, frames)

    def test_postponed_line_is_left_out(self):
        alone, line = self.run_lines(1), self.lines[0]
        with self.run_out_of_memory("step", 10) as failures:
            # All are equally new then, so the first one has to wait.
            line.gone = lambda: bool(failures)
            self.check(3, [None, *alone[1:]])
        self.assertEqual(line.frames, 10)

    def test_time_of_a_step(self):
        clock = [1.0]

        def work(layer, args, options):
            clock[0] += 0.5 if options["past_key_values"].row is None else 8

        hook = self.model.body.layers[1].register_forward_pre_hook(
            work, with_kwargs=True
        )
        self.addCleanup(hook.remove)
        with patch.object(higgs, "time", SimpleNamespace(monotonic=lambda: clock[0])):
            self.run_lines(3)
        # Reading the prompts does not count.
        self.assertEqual(self.model.pace, 0.5)

    def test_fewer_lines_at_once_when_memory_runs_out(self):
        alone = self.run_lines(1)
        for when, every in (("step", 15), ("start", 3)):
            with (
                self.subTest(when=when),
                self.run_out_of_memory(when, every) as failures,
            ):
                self.check(5, alone)
                self.assertGreater(len(failures), 1)

    def test_more_lines_at_once_when_there_is_memory_again(self):
        import torch

        self.model.audio[higgs.END] = 0  # Each line reaches its limit.
        # No two of them end together.
        self.lines = [
            higgs.Line("Szia!", seconds=eighths / 8, seed=eighths)
            for eighths in (8, 3, 9, 2, 5, 1, 6, 10, 4, 7)
        ]
        alone = self.run_lines(1)
        # From the first to the second number of finished lines there is only room
        # for two. Four are said at once again after the third.
        for when, full, free, back in (
            ("start", 0, 1, 3),
            ("start", 0, 4, 6),
            ("step", 0, 4, 6),
            ("step", 2, 4, 5),
        ):
            waiting, codes, sizes = list(self.lines), {}, {}

            def fail(layer, args, options):
                row = options["past_key_values"].row
                size = len(args[0]) if row is None else row + 1
                step = "step" if row is None else "start"
                if step == when and size > 2 and full <= len(codes) < free:
                    raise torch.cuda.OutOfMemoryError("test")
                if row is None:
                    sizes[len(codes)] = max(size, sizes.get(len(codes), 0))

            hook = self.model.body.layers[1].register_forward_pre_hook(
                fail, with_kwargs=True
            )
            self.addCleanup(hook.remove)
            with (
                self.subTest(when=when, full=full, free=free),
                patch.object(higgs, "PATIENCE", 3),
            ):
                for line, found in self.model.run(
                    lambda: waiting.pop(0) if waiting else None, 4
                ):
                    codes[line] = found.tolist()
                same = [codes[line] for line in self.lines] == alone
                self.assertTrue(same)
                self.assertEqual(
                    [sizes.get(done) for done in range(len(alone))],
                    [4] * full + [2] * (back - full) + [4] * (7 - back) + [3, 2, 1],
                )
            hook.remove()

    def test_fewer_lines_at_once_than_room_was_guessed_for(self):
        import torch

        alone, reserve = self.run_lines(1), higgs.Memory.reserve

        def limited(memory, rows, columns):
            if rows > 2 and columns:
                raise torch.cuda.OutOfMemoryError("test")
            reserve(memory, rows, columns)

        with patch.object(higgs.Memory, "reserve", limited):
            for columns in (0, 150):
                with self.subTest(columns=columns):
                    self.check(3, alone, columns)

    def test_too_little_memory_for_one_line(self):
        import torch

        for when, sizes in (("step", [3, 2, 1]), ("start", [1])):
            with (
                self.subTest(when=when),
                self.run_out_of_memory(when, 1) as failures,
            ):
                with self.assertRaises(torch.cuda.OutOfMemoryError):
                    self.run_lines(3)
                self.assertEqual(failures, sizes)
