import random
import unittest
from unittest.mock import patch

import numpy as np

from libris import bitext, catalog, reader

NAMES = "Anna Viktor Marta Oskar Helena Tomas Clara Bruno Elsa Felix Irma Jonas"


def edition(lang, *chapters):
    """Build a book from the paragraphs of its chapters."""
    return {
        "title": lang.upper(),
        "langs": [lang],
        "chapters": [
            dict(
                reader.chapter(f"{lang} {n}"), rows=[[text, "", True] for text in lines]
            )
            for n, lines in enumerate(chapters, 1)
        ],
    }


def novel(chapters, sentences, named=0.8, seed=1):
    """Invent a novel as chapters of (English, German) sentences.

    Only names and numbers are the same in both languages, and only the given
    share of the sentences has names.
    """
    pick = random.Random(seed)

    def words(letters, count):
        return " ".join(
            "".join(pick.choices(letters, k=pick.randint(2, 8))) for _ in range(count)
        )

    def sentence():
        count = pick.randint(3, 14)
        en, de = words("abdegilmnorstu", count), words("abdeghiklmnrstuz", count)
        if pick.random() < named:
            a, b = pick.sample(NAMES.split(), 2)
            return f"Then {a} {en} {b}.", f"Dann {de} {a} {b}."
        if pick.random() < 0.3:
            number = pick.randint(2, 999)
            return f"It {en} {number}.", f"Es {number} {de}."
        return f"It {en}.", f"Es {de}."

    return [[sentence() for _ in range(sentences)] for _ in range(chapters)]


def side(chapters, index, size):
    """Return one language with the given number of sentences per paragraph."""
    return [
        [
            " ".join(s[index] for s in chapter[k : k + size])
            for k in range(0, len(chapter), size)
        ]
        for chapter in chapters
    ]


def flat(lines):
    return " ".join(" ".join(lines).split())


class PairCase(unittest.TestCase):
    def pair(self, a, b, *args, **options):
        """Pair two editions and check that no text is lost, added or moved."""
        book = catalog.pair(a, b, *args, **options)
        for i, original in enumerate((a, b)):
            self.assertEqual(
                flat(r[i] for c in book["chapters"] for r in c["rows"]),
                flat(r[0] for c in original["chapters"] for r in c["rows"]),
            )
        for c in book["chapters"]:
            self.assertTrue(all(r[0] or r[1] for r in c["rows"]))
        self.assertEqual(book["langs"], [*a["langs"], *b["langs"]])
        return book


class SplitTests(unittest.TestCase):
    def test_sentences(self):
        for text, expected in (
            (
                "“Come in!” she said. “Why?” He left… 12 came.",
                ["“Come in!” she said.", "“Why?”", "He left…", "12 came."],
            ),
            (
                "「行く。」と彼は言った。次だ！",
                ["「行く。」", "と彼は言った。", "次だ！"],
            ),
        ):
            with self.subTest(text=text):
                parts = bitext.split([text])
                self.assertEqual([s.text.strip() for s in parts], expected)
                self.assertEqual("".join(s.text for s in parts), text)

    def test_closing_quote_at_the_end_of_a_paragraph(self):
        parts = bitext.split(["彼は言った。「行く。」"])
        self.assertEqual([s.text for s in parts], ["彼は言った。", "「行く。」"])

    def test_long_text_without_punctuation(self):
        words = " ".join(f"word{i}" for i in range(3000))
        for text in (words, "x" * 2000):
            parts = bitext.split([text])
            self.assertLessEqual(max(len(s.text) for s in parts), bitext.LONGEST)
            self.assertEqual(bitext.join(parts), text)
        self.assertTrue(all(s.text.endswith(" ") for s in bitext.split([words])[:-1]))

    def test_join_restores_paragraphs(self):
        lines = ["One. Two.", " ", "Three."]
        parts = bitext.split(lines)
        self.assertEqual([s.paragraph for s in parts], [0, 0, 2])
        self.assertEqual(bitext.join(parts), "One. Two.\n\nThree.")


class LayoutTests(PairCase):
    def test_dialogue_and_paragraphs_differ(self):
        german = [
            "Anna öffnete die Tür und sah hinaus.",
            "– Komm herein, Viktor! – sagte sie leise.",
            "– Danke – antwortete er und setzte sich auf den Stuhl.",
            "Draußen schlug die Uhr 12, und niemand sprach.",
        ]
        english = [
            "Anna opened the door and looked outside.",
            "“Come in, Viktor!” she said quietly.",
            "“Thank you,” he answered and sat down on the chair.",
            "Outside the clock struck 12, and nobody spoke.",
        ]
        split, whole = edition("de", german), edition("en", [" ".join(english)])
        rows = self.pair(split, whole)["chapters"][0]["rows"]
        self.assertEqual(rows, [[a, b, True] for a, b in zip(german, english)])
        # The other way round, the single paragraph keeps its form.
        rows = self.pair(whole, split)["chapters"][0]["rows"]
        self.assertEqual(rows, [[" ".join(english), "\n\n".join(german), True]])

    def test_meaning_decides_with_an_encoder(self):
        # Neither names nor length tell where the three sentences belong.
        meaning = {
            "Er ging.": [1, 0, 0],
            "Es war kalt und dunkel.": [0, 1, 1],
            "He left the house at night.": [1, 0, 0],
            "It was cold.": [0, 1, 0],
            "It was dark.": [0, 0, 1],
        }

        def embed(texts):
            x = np.array([meaning[t.strip()] for t in texts], dtype=np.float32)
            return x / np.linalg.norm(x, axis=1, keepdims=True)

        left = edition("de", ["Er ging.", "Es war kalt und dunkel."])
        right = edition("en", ["He left the house at night. It was cold. It was dark."])
        with patch("libris.matching.Encoder") as encoder:
            encoder.return_value.embed.side_effect = embed
            self.pair(left, right)
            encoder.assert_not_called()
            rows = self.pair(left, right, semantic=True)["chapters"][0]["rows"]
        self.assertEqual(
            rows,
            [
                ["Er ging.", "He left the house at night.", True],
                ["Es war kalt und dunkel.", "It was cold. It was dark.", True],
            ],
        )

    def test_chosen_chapters(self):
        a = edition("de", ["Vorwort."], ["Anna kam."], ["Viktor ging."])
        b = edition("en", ["Anna came."], ["Viktor left."])
        book = catalog.pair(a, b, [(2, b["chapters"][1]), (1, b["chapters"][0])])
        self.assertEqual(
            [c["rows"] for c in book["chapters"]],
            [
                [["Viktor ging.", "Viktor left.", True]],
                [["Anna kam.", "Anna came.", True]],
            ],
        )
        self.assertEqual(book["chapters"][0]["title"], "de 3 / en 2")
        self.assertTrue(book["note"].startswith("100%"))

    def test_rejected_editions(self):
        a, b = edition("de", ["Text."]), edition("en", ["Text."])
        empty = edition("en", [" "])
        both = {**a, "langs": ["de", "en"]}
        with patch("libris.matching.Encoder") as encoder:
            for left, right, mapping in (
                (a, a, None),
                (both, b, None),
                (a, empty, None),
                (a, {**b, "chapters": []}, None),
                (a, b, [(0, b["chapters"][0]), (0, empty["chapters"][0])]),
            ):
                with self.subTest(mapping=mapping), self.assertRaises(ValueError):
                    catalog.pair(left, right, mapping, True)
            encoder.assert_not_called()


class NovelTests(PairCase):
    """Eight chapters with 960 sentences, more than the matcher sees at once."""

    def setUp(self):
        self.chapters = novel(8, 120)
        self.place = {
            text: (c, i)
            for c, chapter in enumerate(self.chapters)
            for i, texts in enumerate(chapter)
            for text in texts
        }

    def wrong(self, chapter):
        """Return the share of sentences next to a wrong sentence."""
        count = misplaced = 0
        for row in chapter["rows"]:
            a, b = (
                [self.place.get(s.text.strip()) for s in bitext.split(t.split("\n\n"))]
                for t in row[:2]
            )
            count += len(b)
            misplaced += len(set(b) - set(a)) if a else 0
        return misplaced / max(1, count)

    def check(self, left, right, names):
        """Pair novels, compare the titles and return the wrong share per chapter."""
        self.assertGreater(sum(map(len, left)), bitext.WINDOW)
        book = self.pair(
            edition("en", *side(left, 0, 5)), edition("de", *side(right, 1, 2))
        )
        titles = [c["title"] for c in book["chapters"]]
        self.assertEqual(len(titles), len(names))
        # None stands for a chapter that this test makes no claim about.
        self.assertEqual([n and t for n, t in zip(names, titles)], names)
        return [self.wrong(c) for c in book["chapters"]]

    def test_same_chapters(self):
        wrong = self.check(
            self.chapters, self.chapters, [f"en {n} / de {n}" for n in range(1, 9)]
        )
        self.assertLess(max(wrong), 0.05)

    def test_preface_in_one_edition(self):
        preface = novel(1, 150, 0.4, seed=99)
        wrong = self.check(
            self.chapters,
            preface + self.chapters,
            [f"en {n} / de {n + 1}" for n in range(1, 9)],
        )
        self.assertLess(max(wrong[1:]), 0.05)

    def test_missing_chapter(self):
        fewer = self.chapters[:3] + self.chapters[4:]
        # Chapters 4 and 5 are next to the gap. The others must not notice it.
        wrong = self.check(
            self.chapters,
            fewer,
            [
                *(f"en {n} / de {n}" for n in range(1, 4)),
                None,
                None,
                *(f"en {n} / de {n - 1}" for n in range(6, 9)),
            ],
        )
        self.assertLess(max(wrong[:3] + wrong[5:]), 0.05)
        # The third chapter also receives the text that only the other side has.
        wrong = self.check(
            fewer,
            self.chapters,
            [
                *(f"en {n} / de {n}" for n in range(1, 4)),
                None,
                *(f"en {n} / de {n + 1}" for n in range(5, 8)),
            ],
        )
        self.assertLess(max(wrong[:2] + wrong[4:]), 0.05)

    def test_chapter_after_a_missing_one(self):
        self.check(
            self.chapters,
            self.chapters[:3] + self.chapters[4:],
            [
                *(f"en {n} / de {n}" for n in range(1, 4)),
                "en 4",
                *(f"en {n} / de {n - 1}" for n in range(5, 9)),
            ],
        )

    def test_missing_chapter_with_an_encoder(self):
        # A perfect encoder: every sentence and its translation share a vector.
        vectors = np.random.default_rng(1).normal(size=(8 * 120, 64))
        vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)

        def embed(texts):
            places = [self.place[t.strip()] for t in texts]
            return np.array([vectors[c * 120 + i] for c, i in places], np.float32)

        fewer = self.chapters[:3] + self.chapters[4:]
        with patch("libris.matching.Encoder") as encoder:
            encoder.return_value.embed.side_effect = embed
            book = self.pair(
                edition("en", *side(self.chapters, 0, 5)),
                edition("de", *side(fewer, 1, 2)),
                semantic=True,
            )
        self.assertEqual([self.wrong(c) for c in book["chapters"]], [0] * 8)
        self.assertFalse(any(r[1] for r in book["chapters"][3]["rows"]))


class ChapterStartTests(PairCase):
    CONTENTS = ("CONTENTS", "PROLOGUE: Dragonmount", "1 An Empty Road", "GLOSSARY")

    def test_front_matter_does_not_take_the_first_sentences(self):
        for seed in range(1, 4):
            with self.subTest(seed=seed):
                chapters = novel(2, 80, named=0.3, seed=seed)
                en, de = side(chapters, 0, 1), side(chapters, 1, 1)
                a = edition("en", ["THE EYE", *self.CONTENTS], *en)
                b = edition("de", ["DAS AUGE"], *de)
                for left, right in ((a, b), (b, a)):
                    book = self.pair(left, right)
                    for n in (1, 2):
                        for row, column in ((0, 0), (0, 1), (-1, 0), (-1, 1)):
                            original = (left, right)[column]["chapters"][n]["rows"]
                            self.assertIn(
                                original[row][0],
                                book["chapters"][n]["rows"][row][column],
                            )

    def test_extra_first_sentence_stays_in_its_chapter(self):
        chapters = novel(2, 80)
        first, second = side(chapters, 1, 1)
        extra = "Das Rad der Zeit dreht sich, und niemand kann es halten."
        b = edition("de", first, [extra, *second])
        for n, c in enumerate(b["chapters"]):
            c["audio"] = {"de": f"file:///de{n}.mp3"}
        book = self.pair(edition("en", *side(chapters, 0, 1)), b)
        found = [any(extra in r[1] for r in c["rows"]) for c in book["chapters"]]
        self.assertEqual(found, [False, True])
        self.assertEqual(
            [c["audio"] for c in book["chapters"]], [c["audio"] for c in b["chapters"]]
        )

    def test_free_translation_between_two_matches(self):
        left = bitext.split(["He came in. It was a dark day. She left."])
        right = bitext.split(["Er kam rein. Es regnete stark. Sie ging."])
        # The middle sentences have nothing in common, according to the encoder.
        vectors = {
            s.text: vector
            for side, middle in ((left, 1), (right, 3))
            for s, vector in zip(side, np.eye(4, dtype=np.float32)[[0, middle, 2]])
        }
        links = bitext.match(
            left, right, lambda texts: np.array([vectors[t] for t in texts])
        )
        self.assertEqual(links, [(n, n + 1, n, n + 1) for n in range(3)])

    def test_lone_sentences_between_matches_are_reunited(self):
        before, after = (0, 1, 0, 1), (3, 4, 3, 4)
        for name, gap, lengths, expected in (
            ("one each", [(1, 3, 1, 2), (3, 3, 2, 3)], (50, 50), None),
            (
                "pair",
                [(1, 2, 1, 1), (2, 3, 1, 1), (3, 3, 1, 3)],
                (50, 50),
                (1, 3, 1, 3),
            ),
            ("too long", [(1, 3, 1, 1), (3, 3, 1, 3)], (50, 200), None),
            ("one side", [(1, 3, 1, 1)], (50, 50), None),
        ):
            with self.subTest(name=name):
                links = [before, *gap, after]
                sizes = [np.full(4, float(n)) for n in lengths]
                self.assertEqual(
                    bitext.reunite(links, sizes, 1.0),
                    [before, expected, after] if expected else links,
                )
        many = [before, (1, 4, 1, 1), (4, 4, 1, 4), (4, 5, 4, 5)]
        self.assertEqual(bitext.reunite(many, [np.full(5, 50.0)] * 2, 1.0), many)


class RecordingTests(PairCase):
    """Every word gets a cue that starts at its number within the chapter."""

    def record(self, book):
        lang = book["langs"][0]
        for n, c in enumerate(book["chapters"]):
            c["audio"] = {lang: f"file:///{lang}{n}.mp3"}
            words = [
                (i, j)
                for i, r in enumerate(c["rows"])
                for j in range(len(r[0].split()))
            ]
            c["timings"] = {lang: [[t, i, j, t + 1] for t, (i, j) in enumerate(words)]}
        return book

    def spoken(self, chapter, column, lang):
        """Return the words in the order of the recording."""
        rows = chapter["rows"]
        return [rows[i][column].split()[j] for _, i, j, _ in chapter["timings"][lang]]

    def test_whole_chapters_keep_both_recordings(self):
        a = self.record(
            edition("de", ["Anna kam um 7.", "Viktor ging um 9."], ["Oskar blieb."])
        )
        b = self.record(
            edition("en", ["Anna came at 7. Viktor left at 9."], ["Oskar stayed."])
        )
        book = self.pair(a, b)
        for n, c in enumerate(book["chapters"]):
            self.assertEqual(
                c["audio"], {"de": f"file:///de{n}.mp3", "en": f"file:///en{n}.mp3"}
            )
            for column, (lang, original) in enumerate((("de", a), ("en", b))):
                self.assertEqual(
                    self.spoken(c, column, lang),
                    flat(r[0] for r in original["chapters"][n]["rows"]).split(),
                )

    def test_other_chapters_drop_the_second_recording(self):
        lines = ["Anna kam um 7.", "Viktor ging um 9."], ["Oskar blieb.", "Clara sang."]
        texts = ["Anna came at 7.", "Viktor left at 9.", "Oskar stayed.", "Clara sang."]
        for name, chapters in (
            ("one chapter", [texts]),
            ("four chapters", [[t] for t in texts]),
            ("shifted", [texts[:1], texts[1:]]),
        ):
            with self.subTest(name=name):
                a = self.record(edition("de", *lines))
                book = self.pair(a, self.record(edition("en", *chapters)))
                for n, c in enumerate(book["chapters"]):
                    self.assertEqual(c["audio"], {"de": f"file:///de{n}.mp3"})
                    self.assertEqual(list(c["timings"]), ["de"])
                    self.assertEqual(self.spoken(c, 0, "de"), flat(lines[n]).split())

    def test_short_chapters_keep_text_and_recording(self):
        lines = ["Eins.", "Zwei.", "Drei.", "Vier."]
        a = self.record(edition("de", *([t] for t in lines)))
        book = self.pair(a, edition("en", ["One and two and three and four."]))
        self.assertEqual(
            [c["title"][:4] for c in book["chapters"]], [f"de {n}" for n in range(1, 5)]
        )
        for n, c in enumerate(book["chapters"]):
            self.assertEqual(flat(r[0] for r in c["rows"]), lines[n])
            self.assertEqual(c["audio"], {"de": f"file:///de{n}.mp3"})
            self.assertEqual(self.spoken(c, 0, "de"), [lines[n]])
