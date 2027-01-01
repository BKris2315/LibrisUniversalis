import unittest

import numpy as np

from libris import takes

RATE = 1000


def sound(*stretches):
    """Return a recording from pairs of seconds and loudness."""
    return np.concatenate([np.full(round(s * RATE), level) for s, level in stretches])


class PauseTests(unittest.TestCase):
    def test_only_unexplained_pauses_are_shortened(self):
        text = "aaaa bbbb cccc, dddd"
        for first, stray in ((0.5, True), (0.25, False)):
            with self.subTest(pause=first):
                # The second pause belongs to the comma.
                samples = sound((1, 0.5), (first, 0), (2, 0.5), (0.5, 0), (1, 0.5))
                gaps = takes.stray_pauses(text, samples, RATE)
                self.assertEqual(
                    [[round(x, 2) for x in gap] for gap in gaps],
                    [[1, 1 + first]] if stray else [],
                )
                mended = takes.mend(samples, RATE, gaps)
                self.assertEqual(np.count_nonzero(mended), 4 * RATE)
                silent = (len(mended) - 4 * RATE) / RATE
                rest = takes.REST if stray else first
                self.assertAlmostEqual(silent, rest + 0.5, delta=0.02)

    def test_click_before_the_first_word(self):
        word, silence, click = (1, 0.5), (0.5, 0), (0.05, 0.1)
        for name, stretches, trimmed in (
            ("click", (click, silence, word), True),
            ("silence and click", (silence, click, silence, word), True),
            ("short loud word", ((0.05, 0.5), silence, word), False),
            ("quiet word", ((0.3, 0.1), silence, word), False),
            ("no silence after it", (click, word), False),
            ("nothing before the word", (silence, word), False),
        ):
            with self.subTest(name):
                samples = sound(*stretches)
                result = takes.trim_start(samples, RATE)
                if trimmed:
                    self.assertEqual(np.count_nonzero(result), RATE)
                    self.assertLess(len(result), 1.2 * RATE)
                else:
                    np.testing.assert_array_equal(result, samples)

    def test_speed_makes_up_for_pauses_in_the_recording(self):
        plain = "aaaa bbbb cccc dddd eeee ffff gggg hhhh"
        comma = plain.replace("dddd", "dddd,")
        commas = plain.replace(" ", ", ")
        usual = takes.pace(comma, sound((2, 0.5), (0.3, 0), (2, 0.5)), RATE)
        self.assertAlmostEqual(usual.speed(comma), 1, places=2)
        # Time for a pause that the text does not have would be left over.
        self.assertAlmostEqual(usual.speed(plain), 4.3 / 4, places=2)
        self.assertLess(usual.speed(commas), 1)
        halting = takes.pace(comma, sound((1, 0.5), (3, 0), (1, 0.5)), RATE)
        fluent = takes.pace(plain, sound((2, 0.5)), RATE)
        self.assertEqual((halting.speed(plain), fluent.speed(commas)), (1.5, 0.9))
        self.assertEqual(usual.speed(""), 1)


class CompareTests(unittest.TestCase):
    TEXT = "Esténként a vén molnár kiült a háza elé, és mesélni kezdett."

    def test_doubled_syllables_and_missing_words(self):
        for heard, repeats, most in (
            ("esténként a vén molnár kiült a háza elé és mesélni kezdett", 0, 0),
            ("esesténként a vén molnár kiült a háza elé és mesélni kezdett", 1, 0.1),
            ("esténként a vén molmolnár kiült a háza elé és mesélni kezdett", 1, 0.1),
            ("esténként a vén vén molnár kiült a háza elé és mesélni kezkezdett", 2, 1),
            # Recognizers mistake a letter now and then.
            ("estenként a vén molnár kiült a háza ele és mesélni kezdet", 0, 0.1),
        ):
            with self.subTest(heard=heard):
                count, missed = takes.compare(self.TEXT, heard)
                self.assertEqual(count, repeats)
                self.assertLessEqual(missed, most)
        self.assertEqual(takes.compare("Jaj, jaj!", "jaj jaj"), (0, 0))
        self.assertGreater(takes.compare(self.TEXT, "esténként a vén molnár")[1], 0.3)
        self.assertEqual(takes.compare(self.TEXT, ""), (0, 1))
        self.assertEqual(takes.compare("…", "a"), (0, 0))

    def test_each_flaw_asks_for_another_take(self):
        text, usual = self.TEXT, takes.spoken_length(self.TEXT)
        for name, flawed, arguments in (
            ("flawless", False, (usual, 0, text)),
            ("nobody listened", False, (usual, 0, None)),
            ("one short pause", False, (usual, 0.4, text)),
            ("long pauses", True, (usual, 1.2, text)),
            ("doubled syllable", True, (usual, 0, text.replace("mol", "molmol"))),
            ("half is missing", True, (usual, 0, text[:30])),
            ("too long", True, (3 * usual, 0, None)),
            ("too short", True, (0.3 * usual, 0, None)),
        ):
            with self.subTest(name):
                self.assertEqual(takes.flaws(text, *arguments) >= takes.GOOD, flawed)


class SentenceTests(unittest.TestCase):
    def test_split(self):
        for text, count in (
            ("Elment. Vissza se nézett! Miért? Ki tudja…", 4),
            ("Ez a 3. fejezet vége.", 1),
            ("Jaj! kiáltotta.", 1),
            ("Nincs vége", 1),
            ("", 0),
        ):
            with self.subTest(text=text):
                parts = takes.sentences(text)
                self.assertEqual((len(parts), "".join(parts)), (count, text))

    def test_no_split_inside_a_sentence(self):
        for text in (
            "Dr. Kovács megérkezett.",
            "– Hol? – kérdezte Anna.",
            "Hát… ő nem jön.",
        ):
            with self.subTest(text=text):
                self.assertEqual(takes.sentences(text), [text])
