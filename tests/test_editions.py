import io
import json
import unittest
from unittest.mock import patch

from libris import books, catalog, published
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
