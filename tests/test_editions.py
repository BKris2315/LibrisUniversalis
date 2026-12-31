import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

from libris import books, catalog, editions, published, reader
from libris.timed_speech import pointers


class EditionTests(unittest.TestCase):
    def test_provider_access(self):
        entries = [
            (
                "1",
                "The Lighthouse",
                "Gardner, Mary",
                "en",
                "the lighthouse gardner mary",
                "",
            )
        ]
        docs = [
            {
                "key": "/works/OL23W",
                "title": "The Lighthouse",
                "ebook_access": "borrowable",
            },
            {"key": "https://example.org/", "title": "Invalid"},
        ]
        with patch.object(
            catalog,
            "request",
            return_value=io.BytesIO(json.dumps({"docs": docs}).encode()),
        ) as request:
            hits, warning = published.find("Lighthouse", "Mary Gardner", "en", entries)
        self.assertFalse(warning)
        self.assertIn("language%3Aeng", request.call_args.args[0])
        self.assertEqual(len(hits), 2)
        self.assertEqual(hits[0]["entry"], entries[0])
        self.assertIn("Check loan", hits[1]["label"])
        self.assertNotIn("entry", hits[1])

    def test_offline(self):
        with patch.object(catalog, "request", side_effect=OSError("offline")):
            hits, warning = published.find(
                "Moon", "", "en", [("1", "Moon", "", "en", "moon", "")]
            )
        self.assertTrue(warning)
        self.assertEqual(len(hits), 1)

    def test_mapping_preserves_word_cues(self):
        def edition(lang):
            return {
                "title": lang,
                "langs": [lang],
                "chapters": [
                    {
                        "title": "1",
                        "rows": [["A.", "", True], ["B.", "", False]],
                        "audio": {lang: "file:///x"},
                        "timings": {lang: [[1, 1, 0, 2]]},
                    }
                ],
            }

        a, b = edition("hu"), edition("en")
        c = catalog.pair(a, b, [(0, b["chapters"][0])])["chapters"][0]
        self.assertEqual(c["rows"], [["A. B.", "A. B.", True]])
        for lang in ("hu", "en"):
            self.assertEqual(c["timings"][lang], [[1, 0, 1, 2]])

    def test_group_by_meaning(self):
        class Score:
            def __init__(self, group):
                self.group = group

            def __getitem__(self, pos):
                return float((self.group, pos) in [((1, 2), (0, 0)), ((1, 1), (1, 2))])

        scores = {g: Score(g) for g in catalog.GROUPS}
        a, b = ["a", "bc"], ["x", "y", "z"]
        self.assertEqual(catalog.align(a, b)[0][1], "x")
        self.assertEqual(catalog.align(a, b, scores)[0][1], "x\n\ny")

    def test_timing_gaps(self):
        self.assertEqual(
            pointers(["One, two.", "Three!"], [("one", 0, 0.2), ("three", 1, 2)]),
            [[0, 0, 0, 0.2], [1, 1, 0, 2]],
        )

    def test_hungarian_volume(self):
        paragraphs = list(
            books.pdf_blocks(["I. KÖTET\nElőszó\nÉJSZAKA\nEgy rövid\nsor.\n  Második."])
        )
        self.assertEqual(
            paragraphs,
            [
                ("I. KÖTET · Előszó · ÉJSZAKA", 1),
                ("Egy rövid sor.", 0),
                ("Második.", 0),
            ],
        )

    def test_flat_epub_and_pdf_match_only_story(self):
        left = [
            reader.chapter(t)
            for t in (
                "Title",
                "I. kötet · Előszó",
                "Első fejezet",
                "II. kötet · Első fejezet",
                "Tartalomjegyzék",
            )
        ]
        for chapter in left:
            chapter["rows"] = [["Szöveg.", "", True]]
        for pdf in (True, False):
            with self.subTest(pdf=pdf):
                flat = reader.chapter("PROLOGUE" if pdf else "Title")
                prefix = [] if pdf else ["Credits", "CONTENTS", "1 A Walk", "PROLOGUE"]
                blocks = prefix + [
                    "Intro.",
                    "CHAPTER",
                    "1",
                    "A Walk",
                    "Start.",
                    "CHAPTER",
                    "2",
                    "End.",
                    "GLOSSARY A note." if pdf else "GLOSSARY",
                    "Term.",
                ]
                flat["rows"] = [[text, "", True] for text in blocks]
                chapters = reader.recover_chapters([flat])
                self.assertEqual(reader.recover_chapters(chapters), chapters)
                i, j, count = catalog.story_range(left, chapters)
                self.assertEqual((i, j, count), (1, 0 if pdf else 2, 3))
                self.assertEqual(
                    chapters[j + 1]["title"],
                    "Chapter 1" if pdf else "Chapter 1 · A Walk",
                )
                self.assertEqual(chapters[j + 2]["rows"], [["End.", "", True]])
                self.assertEqual(len(flat["rows"]), len(blocks))
                self.assertEqual(catalog.story_range(chapters, left), (j, i, count))
                self.assertEqual(
                    len(
                        catalog.pair(
                            {"title": "A", "langs": ["hu"], "chapters": left},
                            {"title": "B", "langs": ["en"]},
                            list(enumerate(chapters[j : j + count], i)),
                        )["chapters"]
                    ),
                    count,
                )

    def test_skip_narrated_and_lone_markers(self):
        c = reader.chapter("One")
        c["rows"] = [[t, "", True] for t in ["CHAPTER", "1", "Text.", "More."]]
        self.assertEqual(reader.recover_chapters([c]), [c])
        c["rows"] += [[t, "", True] for t in ["CHAPTER", "2", "Last."]]
        c["audio"] = {"en": "file:///audio.mp3"}
        self.assertEqual(reader.recover_chapters([c]), [c])

    def test_mismatch_preflight_before_encoder(self):
        a = {
            "langs": ["hu"],
            "chapters": [{"title": "Short", "rows": [["a", "", True]]}],
        }
        b = {"langs": ["en"]}
        right = {"title": "Long", "rows": [["b", "", True]] * 5}
        with patch("libris.matching.Encoder") as encoder:
            with self.assertRaisesRegex(ValueError, "match 2.*Short.*1.*Long.*5"):
                catalog.pair(a, b, [(0, a["chapters"][0]), (0, right)], True)
            encoder.assert_not_called()

    def test_continuous_ignores_chapter_counts(self):
        def edition(lang, values, step):
            return {
                "title": lang,
                "langs": [lang],
                "chapters": [
                    dict(
                        reader.chapter(str(i)),
                        rows=[[v, "", True] for v in values[i : i + step]],
                    )
                    for i in range(0, len(values), step)
                ],
            }

        for n, m in [(205, 240), (3, 350), (300, 1), (100, 2300)]:
            x = [f"a{i}" for i in range(n)]
            y = [f"b{i}" for i in range(m)]
            result = catalog.pair(edition("hu", x, 500), edition("en", y, 37), None)
            for k, expected in enumerate([x, y]):
                actual = [
                    v
                    for c in result["chapters"]
                    for r in c["rows"]
                    for v in r[k].split()
                ]
                self.assertEqual(expected, actual)

    def test_split_giant_paragraph(self):
        text = " ".join("word" + str(i) for i in range(3000))
        values = catalog._passages({"chapters": [{"rows": [[text, "", True]]}]})
        self.assertEqual(" ".join(values), text)
        self.assertLessEqual(max(map(len, values)), 620)


class ExportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        # One line has two translations. Pairing has merged paragraphs in others.
        self.book = {
            "title": "Yes & <No>",
            "author": "A. Writer",
            "langs": ["en", "es"],
            "chapters": [
                {
                    "title": "One / Uno",
                    "rows": [
                        ["Yes.", "Sí.", True],
                        ["Yes.", "Claro.", False],
                        ["First.\n\nSecond.", "Todo <b>junto</b>.", True],
                    ],
                },
                {
                    "title": "Two / Dos",
                    "rows": [['"End" & more.', "Fin.\n\nY más.", True]],
                },
            ],
        }

    def test_html_round_trip(self):
        path = editions.export_book(self.book, self.root / "book.html")
        result = reader.bilingual(path)
        self.assertEqual(result["title"], self.book["title"])
        self.assertEqual(result["langs"], self.book["langs"])
        self.assertEqual(
            [{"title": c["title"], "rows": c["rows"]} for c in result["chapters"]],
            self.book["chapters"],
        )
        page = BeautifulSoup(path.read_bytes(), "html.parser")
        self.assertEqual(len(page.select(".original br")), 1)

    def test_html_round_trip_with_blank_paragraph(self):
        self.book["chapters"][1]["rows"] = [["A.", "B.\n\n\n\nC.", True]]
        path = editions.export_book(self.book, self.root / "book.html")
        self.assertEqual(
            reader.bilingual(path)["chapters"][1]["rows"],
            self.book["chapters"][1]["rows"],
        )

    def test_html_has_no_carriage_returns(self):
        def windows(path, data, encoding=None, errors=None, newline=None):
            with path.open("w", encoding=encoding, newline=newline or "\r\n") as f:
                return f.write(data)

        with patch.object(Path, "write_text", windows):
            path = editions.export_book(self.book, self.root / "book.html")
        self.assertNotIn(b"\r", path.read_bytes())

    def test_docx_order_and_heading_styles(self):
        from docx import Document

        path = self.root / "book.docx"
        passages = [
            *editions.shelf_passages(self.book),
            editions.Passage((("Notes", "Notas"),), 2),
        ]
        editions.render(path, passages, "en", "es", True, books.Metadata("Test", ""))
        doc = Document(str(path))
        self.assertEqual(
            [(p.text, p.style.name) for p in doc.paragraphs],
            [
                ("One / Uno", "Heading 1"),
                ("Yes.", "Normal"),
                ("Sí.", "Normal"),
                ("Yes.", "Normal"),
                ("Claro.", "Normal"),
                ("First.", "Normal"),
                ("Second.", "Normal"),
                ("Todo <b>junto</b>.", "Normal"),
                ("Two / Dos", "Heading 1"),
                ('"End" & more.', "Normal"),
                ("Fin.", "Normal"),
                ("Y más.", "Normal"),
                ("Notes\nNotas", "Heading 2"),
            ],
        )
        # Word expects the page settings after every paragraph.
        self.assertTrue(doc.element.body[-1].tag.endswith("}sectPr"))

    def test_text_layout(self):
        path = editions.export_book(self.book, self.root / "book.txt")
        self.assertEqual(
            path.read_text(encoding="utf-8").split("\n\n")[:3],
            [
                "One / Uno",
                "Yes.\nSí.\nYes.\nClaro.",
                "First.\nSecond.\nTodo <b>junto</b>.",
            ],
        )

    def test_formats_keep_each_translation(self):
        for fmt in ("epub", "docx", "rtf"):
            with self.subTest(fmt=fmt):
                path = editions.export_book(self.book, self.root / f"book.{fmt}")
                text = " ".join(" ".join(books.paragraphs(path)).split())
                self.assertIn(
                    "One / Uno Yes. Sí. Yes. Claro. "
                    "First. Second. Todo <b>junto</b>. Two / Dos",
                    text,
                )

    def test_rejected_or_failed_export_keeps_file(self):
        path = self.root / "book.html"
        path.write_text("Old")
        with self.assertRaisesRegex(ValueError, "bilingual"):
            editions.export_book({**self.book, "langs": ["en"]}, path)
        for name in ("book.odt", "book"):
            with self.assertRaisesRegex(ValueError, "Unknown output format"):
                editions.export_book(self.book, self.root / name)

        def fail(draft, *args):
            draft.write_text("Partial")
            raise OSError("disk full")

        with patch.object(editions, "render", fail), self.assertRaises(OSError):
            editions.export_book(self.book, path)
        self.assertEqual(path.read_text(), "Old")
        self.assertEqual(list(self.root.iterdir()), [path])
        editions.export_book(self.book, path)
        self.assertIn("Claro.", path.read_text(encoding="utf-8"))
