import json
import unicodedata
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from libris import catalog, jobs, meanings, reader
from libris.meanings import GUESS, GUESSES, LANGS, Meanings
from tests.test_library import LibraryCase
from tools.meanings import meanings as senses
from tools.meanings import term


class MeaningsTests(unittest.TestCase):
    def setUp(self):
        self.db = Meanings(":memory:")
        self.addCleanup(self.db.close)

    def test_one_row_works_in_any_direction(self):
        self.db.add_meanings(
            "table",
            [
                ("money", {"en": ["bank"], "es": ["banco"], "de": ["Bank"]}),
                ("river", {"en": ["bank"], "es": ["orilla"], "de": ["Ufer"]}),
            ],
        )
        # Both meanings belong to "bank", but "banco" is never a river bank.
        for source, target, expected in (
            ("es", "de", {"banco": ["Bank"], "orilla": ["Ufer"]}),
            ("de", "es", {"bank": ["banco"], "ufer": ["orilla"]}),
            ("es", "en", {"banco": ["bank"], "orilla": ["bank"]}),
        ):
            self.assertEqual(self.db.dictionary(source, target), expected)
        self.assertCountEqual(
            self.db.dictionary("en", "es")["bank"], ["banco", "orilla"]
        )

    def test_links_work_in_both_directions(self):
        accent = unicodedata.normalize("NFD", "kéz")
        self.db.add_links("a", "en", "hu", {"to go": ["megy"], "Hand": [accent]})
        self.assertEqual(
            self.db.dictionary("en", "hu"), {"go": ["megy"], "hand": ["kéz"]}
        )
        self.assertEqual(
            self.db.dictionary("hu", "en"), {"megy": ["to go"], "kéz": ["Hand"]}
        )

    def test_most_usual_first(self):
        self.db.add_meanings("table", [("", {"en": ["red"], "hu": ["piros", "vörös"]})])
        self.assertEqual(self.db.dictionary("en", "hu"), {"red": ["piros", "vörös"]})
        # Another source adds its words, and agreement moves a word up.
        self.db.add_links("a", "en", "hu", {"red": ["vörös", "rőt"]})
        self.assertEqual(
            self.db.dictionary("en", "hu"), {"red": ["vörös", "piros", "rőt"]}
        )

    def test_newest_version_of_a_source_counts(self):
        self.db.add_links("a", "en", "hu", {"dog": ["eb"], "cat": ["macska"]})
        self.db.add_links("b", "en", "hu", {"house": ["ház"]})
        self.db.add_links("a", "en", "hu", {"dog": ["kutya"]})
        self.db.add_meanings("table", [("", {"en": ["sun"], "hu": ["hold"]})])
        self.db.add_meanings("table", [("", {"en": ["sun"], "hu": ["nap"]})])
        self.assertEqual(
            self.db.dictionary("en", "hu"),
            {"dog": ["kutya"], "house": ["ház"], "sun": ["nap"]},
        )
        self.assertCountEqual(self.db.sources(), ["a", "b", "table"])

    def test_guesses_only_where_nothing_is_stated(self):
        homes = ["casa", "hogar", "vivienda", "morada"]
        self.db.add_links(
            "a", "hu", "en", {"ház": ["house"], "kutya": ["dog"], "megy": ["to go"]}
        )
        self.db.add_links(
            "b", "en", "es", {"house": homes, "dog": ["perro"], "go": ["ir"]}
        )
        self.db.add_links("c", "hu", "es", {"kutya": ["can"]})
        self.assertEqual(
            self.db.dictionary("hu", "es"),
            {
                "ház": [GUESS + x for x in homes[:GUESSES]],
                "kutya": ["can"],
                "megy": [GUESS + "ir"],
            },
        )
        self.assertEqual(self.db.dictionary("es", "hu")["casa"], [GUESS + "ház"])

    def test_shipped_table(self):
        found = set()
        for gloss, words in meanings.shipped():
            self.assertIsInstance(gloss, str)
            self.assertGreater(len(words), 1, gloss)
            self.assertTrue(all(words.values()), gloss)
            found |= words.keys()
        self.assertEqual(found, set(LANGS))


class DictionaryJobTests(LibraryCase):
    """Build dictionaries from a small shipped table and a pretended FreeDict."""

    def setUp(self):
        super().setUp()
        self.asked, self.lists, self.error = [], {}, ValueError("none")
        self.table = meanings.TABLE
        rows = [
            ("animal", {"en": ["dog"], "es": ["perro"], "hu": ["kutya"]}),
            ("building", {"en": ["house"], "es": ["casa"]}),
        ]

        def fetch(source, target):
            self.asked.append(f"{source}-{target}")
            if self.asked[-1] not in self.lists:
                raise self.error
            return Path(self.asked[-1])

        for obj, key, new in (
            (catalog, "freedict", fetch),
            (reader, "dictionary", lambda path: self.lists[path.name]),
        ):
            p = patch.object(obj, key, new)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(meanings, "shipped", return_value=rows)
        self.shipped = p.start()
        self.addCleanup(p.stop)

    def build(self, first, second):
        """Return the word lists and the FreeDict directions that were tried."""
        self.asked.clear()
        lists = jobs.dictionaries(first, second, lambda text: None)
        return lists, list(self.asked)

    def sources(self):
        with closing(jobs.word_database(lambda text: None)) as database:
            return database.sources()

    def test_shipped_table_offline(self):
        self.error = OSError("no route")
        expected = {"hu-es": {"kutya": ["perro"]}, "es-hu": {"perro": ["kutya"]}}
        for _ in range(2):
            self.assertEqual(self.build("hu", "es"), (expected, ["hu-es", "es-hu"]))
        self.shipped.assert_called_once()

    def test_installed_lists_are_imported_once(self):
        lists = {"hu-en": {"ház": ["house"]}, "synonyms-en": {"dog": ["hound"]}}
        reader.publish(self.root, dictionaries=lists)
        self.assertEqual(self.build("hu", "es")[0]["hu-es"]["ház"], [GUESS + "casa"])
        reader.publish(self.root, dictionaries={"hu-de": {"ház": ["Haus"]}})
        self.assertCountEqual(self.sources(), ["freedict-hu-en", meanings.TABLE])

    def test_new_edition_keeps_guesses_apart(self):
        reader.publish(self.root, dictionaries={"hu-en": {"ház": ["house"]}})
        lists = self.build("hu", "es")[0]
        self.assertEqual(lists["hu-es"], {"kutya": ["perro"], "ház": [GUESS + "casa"]})
        # The shelf now holds generated lists, which are no source of their own.
        reader.publish(self.root, dictionaries=lists)
        with patch.object(meanings, "TABLE", meanings.EDITIONS + "next"):
            self.assertEqual(self.build("hu", "es")[0], lists)
            self.assertCountEqual(
                self.sources(), ["freedict-hu-en", self.table, meanings.TABLE]
            )
        self.assertEqual(self.shipped.call_count, 2)

    def test_new_edition_replaces_the_older_one(self):
        self.lists = {"en-hu": {"cat": ["macska"]}}
        path = self.root / "own.json"
        path.write_text('{"sun": "nap"}', encoding="utf-8")
        self.build("en", "hu")
        lists = jobs.dictionary_file("en", "hu", path, lambda text: None)
        links = {"cat": ["macska"], "sun": ["nap"]}
        self.assertEqual(lists["en-hu"], {"dog": ["kutya"], **links})
        self.lists = {}  # What FreeDict gave before is still in the database.
        self.shipped.return_value = [("", {"en": ["tree"], "hu": ["fa"]})]
        with patch.object(meanings, "TABLE", meanings.EDITIONS + "next"):
            lists = self.build("en", "hu")[0]
        self.assertEqual(lists["en-hu"], {"tree": ["fa"], **links})
        self.assertEqual(
            lists["hu-en"], {"fa": ["tree"], "macska": ["cat"], "nap": ["sun"]}
        )

    def test_english_bridges(self):
        self.lists = {"fr-en": {"chien": ["dog"]}, "en-fr": {"house": ["maison"]}}
        expected = {
            "fr-hu": {"chien": [GUESS + "kutya"]},
            "hu-fr": {"kutya": [GUESS + "chien"]},
        }
        direct = ["fr-hu", "hu-fr"]
        self.assertEqual(
            self.build("fr", "hu"), (expected, [*direct, "fr-en", "en-fr"])
        )
        self.assertEqual(self.build("fr", "hu"), (expected, direct))

    def test_direct_dictionary_needs_no_bridge(self):
        self.lists = {"hu-fr": {"kutya": ["chien"]}, "fr-en": {"chat": ["cat"]}}
        expected = {"fr-hu": {"chien": ["kutya"]}, "hu-fr": {"kutya": ["chien"]}}
        self.assertEqual(self.build("fr", "hu"), (expected, ["fr-hu", "hu-fr"]))

    def test_unconnected_languages(self):
        for error, message in (
            (ValueError("none"), "No dictionary connects"),
            (OSError("no route"), "No dictionary connects.*no route"),
        ):
            self.error = error
            with self.assertRaisesRegex(ValueError, message):
                self.build("fr", "it")

    def test_files_add_up(self):
        def load(name, content):
            path = self.root / name
            path.write_text(json.dumps(content), encoding="utf-8")
            return jobs.dictionary_file("en", "hu", path, lambda text: None)

        load("one.json", {"cat": "cica"})
        lists = load("two.json", {"cat": "macska"})
        self.assertCountEqual(lists["en-hu"]["cat"], ["cica", "macska"])
        self.assertEqual(
            lists["hu-en"], {"kutya": ["dog"], "cica": ["cat"], "macska": ["cat"]}
        )
        # The same file again replaces what it said before.
        lists = load("one.json", {"sun": "nap"})
        self.assertEqual(
            lists["en-hu"], {"dog": ["kutya"], "cat": ["macska"], "sun": ["nap"]}
        )
        with self.assertRaisesRegex(ValueError, "No readable entries"):
            load("empty.json", {})


class TableTests(unittest.TestCase):
    def test_term(self):
        for text, expected in (
            ("casa (f)", "casa"),
            ("  to   go ", "to go"),
            ("x" * 60, "x" * 60),
            ("x" * 61, ""),
            (None, ""),
            ("—", ""),
            ("≈ casa", ""),
            *((f"a{mark}b", "") for mark in "[]{}<>|=*;≈"),
        ):
            with self.subTest(text=text):
                self.assertEqual(term(text), expected)

    def test_translations_by_sense(self):
        def item(lang, word, *tags, **more):
            return {"lang_code": lang, "word": word, "tags": list(tags), **more}

        dog = {
            "word": "dog",
            "lang_code": "en",
            "translations": [
                item("es", "chucho", "Mexico", sense="animal"),
                item("es", "perro (m)", "masculine", sense="animal"),
                item("es", "can", "archaic", sense="animal"),
                item("hu", "kutya", sense="animal"),
                item("fr", "chien", sense="animal"),
                item("hu", "*eb", sense="only unusable words"),
            ],
            "senses": [
                {"glosses": ["animal"], "translations": [item("de", "Hund")]},
                {
                    "glosses": ["a man", "a rascal"],
                    "translations": [item("de", "Lump")],
                },
            ],
        }
        other = {**dog, "word": "chien", "lang_code": "fr"}
        plain = {"word": "cat", "lang_code": "en", "senses": [{"glosses": ["pet"]}]}
        lines = [json.dumps(x).encode() for x in (other, plain, dog)]
        animal = {"es": ["perro", "chucho"], "hu": ["kutya"], "de": ["Hund"]}
        self.assertEqual(
            list(senses("en", lines)),
            [
                ("animal", {"en": ["dog"], **animal}),
                ("a rascal", {"en": ["dog"], "de": ["Lump"]}),
            ],
        )
