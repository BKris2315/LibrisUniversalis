import io
import json
import os
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import MagicMock, patch

from libris import catalog, jobs, live, meanings, reader

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

CSV = """Text#,Type,Issued,Title,Language,Authors,Subjects,LoCC,Bookshelves
43,Text,2000,Jekyll and Hyde,en,"Stevenson, Robert",Fiction,,
99,Text,2000,Another novel,es,"Stevenson, Robert",Other,,
62627,Text,2000,El caso extraño del Doctor Jekyll,es,"Stevenson, Robert",Fiction,,
"""


class LibraryCase(unittest.TestCase):
    """Use a temporary shelf and voice folder, and refuse every download."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        p = patch.dict(os.environ, BOOK2SPEECH_VOICES=str(self.root / "voices"))
        p.start()
        self.addCleanup(p.stop)
        for obj, key in [(catalog, "CACHE"), (reader, "LIBRARY")]:
            p = patch.object(obj, key, self.root)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(catalog, "urlopen", side_effect=AssertionError("network"))
        p.start()
        self.addCleanup(p.stop)
        # The real table has 265,000 rows.
        p = patch.object(meanings, "shipped", return_value=[])
        p.start()
        self.addCleanup(p.stop)
        (self.root / "pg.csv").write_text(CSV, encoding="utf-8")
        self.book = {
            "title": "Test",
            "langs": ["en"],
            "chapters": [{"title": "One", "rows": [["Hello.", "", True]], "audio": {}}],
        }


class CatalogTests(LibraryCase):
    def test_related_and_ranking(self):
        entries = catalog.gutenberg()
        self.assertEqual(catalog.matches(entries, "es", "extrano")[0][0], "62627")
        self.assertEqual(catalog.related(entries, "es", entries[0])[0][0], "62627")
        self.assertEqual(
            catalog.recording_score(
                {"url_text_source": "https://www.gutenberg.org/etext/43"}, "", "43"
            ),
            2,
        )
        self.assertEqual(
            catalog.recording_score(
                {
                    "title": "Other",
                    "url_text_source": "https://www.gutenberg.org/ebooks/430",
                },
                "Jekyll",
                "43",
            ),
            0,
        )

    def test_recording_and_cache(self):
        def feed(host):
            return io.BytesIO(
                f'<rss><channel><item><title>A</title><enclosure url="https://{host}/a.mp3"/></item></channel></rss>'.encode()
            )

        with (
            patch.object(catalog, "request", return_value=feed("wrong.example")),
            self.assertRaises(ValueError),
        ):
            catalog.tracks(10)
        with patch.object(catalog, "request", return_value=feed("www.archive.org")):
            track = catalog.tracks(10)[0]
        self.assertEqual(track, ("A", "https://archive.org/a.mp3"))
        response = io.BytesIO(b"audio")
        response.headers = {"Content-Length": "5"}
        with patch.object(catalog, "request", return_value=response) as fetch:
            for _ in range(2):
                catalog.attach_recording(self.book, "en", [(0, track)], lambda m: None)
        fetch.assert_called_once()
        self.assertIn("en", self.book["chapters"][0]["audio"])

    def test_word_tools(self):
        path = self.root / "words.dat"
        path.write_text(
            "UTF-8\nbook|1\n(noun)|volume|publication (generic term)\n",
            encoding="utf-8",
        )
        self.assertEqual(catalog.wordlist(path), {"book": ["volume"]})
        path = self.root / "words.json"
        path.write_text('{"Book":"libro"}')
        self.assertEqual(catalog.wordlist(path), {"book": ["libro"]})
        reader.publish(self.root, dictionaries={"en-es": catalog.wordlist(path)})
        reader.publish(self.root, dictionaries={"en-es": {}})
        self.assertNotIn(
            "en-es", json.loads((self.root / "library.json").read_bytes())["words"]
        )

    def test_book2speech(self):
        def stub(cmd, **kwargs):
            folder = Path(cmd[cmd.index("--output") + 1])
            self.assertEqual(cmd[cmd.index("--language") + 1], "en")
            with wave.open(str(folder / "a.wav"), "wb") as w:
                w.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
                w.writeframes(bytes(48))
            (folder / "manifest.json").write_text(
                '{"chapters":[{"file":"a.wav"},{"file":"a.wav"}]}'
            )
            return catalog.subprocess.CompletedProcess(cmd, 0)

        self.book["chapters"] *= 2
        finished = MagicMock()
        with patch("libris.catalog.subprocess.run", side_effect=stub) as run:
            for count in (2, 4):
                catalog.generate(
                    self.book,
                    "en",
                    "book2speech",
                    "kokoro",
                    "",
                    lambda m: None,
                    finished=finished,
                )
                self.assertEqual(finished.call_count, count)
        run.assert_called_once()
        with wave.open(str(next(self.root.rglob("chapter.wav"))), "rb") as f:
            self.assertEqual(f.getnframes(), 48)

    def test_kokoro_language_and_voice(self):
        class Started(Exception):
            pass

        for lang, voice, code, expected in (
            ("en", "", "a", None),
            ("en", "bf_emma", "b", "bf_emma"),
            ("es", "", "e", "ef_dora"),
            ("zh", "zm_yunxi", "z", "zm_yunxi"),
        ):
            with (
                self.subTest(lang=lang, voice=voice),
                patch("libris.catalog.subprocess.run", side_effect=Started) as run,
            ):
                book = {**self.book, "langs": [lang]}
                with self.assertRaises(Started):
                    catalog.generate(
                        book, lang, "book2speech", "kokoro", voice, lambda m: None
                    )
                cmd = run.call_args.args[0]
                self.assertEqual(cmd[cmd.index("--lang-code") + 1], code)
                actual = cmd[cmd.index("--voice") + 1] if "--voice" in cmd else None
                self.assertEqual(actual, expected)
        for engine in ("kokoro", "timed"):
            with self.assertRaisesRegex(ValueError, "OmniVoice"):
                catalog.generate(
                    {**self.book, "langs": ["hu"]},
                    "hu",
                    "book2speech",
                    engine,
                    "",
                    lambda m: None,
                )

    def test_timed_narration_in_spanish(self):
        self.book["langs"] = ["en", "es"]
        self.book["chapters"][0]["rows"] = [["Hello.", "Hola.", True]]

        def stub(args, **kwargs):
            _, _, source, target, *options = args
            self.assertEqual(json.loads(Path(source).read_bytes()), ["Hola."])
            self.assertEqual(options, ["ef_dora", "e"])
            Path(target).write_bytes(b"audio")
            Path(target).with_suffix(".json").write_text("[[0, 0, 0, 1]]")
            process = MagicMock()
            process.__enter__.return_value = process
            process.stdout = ["chunk 1 of 1\n"]
            process.wait.return_value = 0
            return process

        chapter = self.book["chapters"][0]
        finished = MagicMock(side_effect=lambda: self.assertIn("es", chapter["audio"]))
        with (
            patch.object(catalog, "interpreter", return_value="python"),
            patch("libris.catalog.subprocess.Popen", side_effect=stub),
        ):
            catalog.generate(
                self.book,
                "es",
                "book2speech",
                "timed",
                "",
                lambda m: None,
                finished=finished,
            )
        finished.assert_called_once()
        self.assertEqual(list(chapter["audio"]), ["es"])
        self.assertEqual(chapter["timings"], {"es": [[0, 0, 0, 1]]})

    def test_search_job(self):
        entry = catalog.gutenberg()[0]
        with patch.object(catalog, "request", side_effect=OSError("offline")):
            self.assertEqual(
                jobs.search("43", ["en"], False)[0][0][0][0]["entry"], entry
            )
            with patch.object(catalog, "gutenberg", side_effect=OSError("no list")):
                results, warning = jobs.search("Jekyll", ["en", "es"], False)
        self.assertEqual(results, [([], 0), ([], 0)])
        self.assertIn("no list", warning)
        self.assertIn("offline", warning)

    def test_recordings_by_author_and_title(self):
        found = {True: [{"id": "1"}, {"id": "2"}], False: [{"id": "2"}, {"id": "3"}]}
        with patch.object(
            catalog, "recordings", side_effect=lambda query, author=False: found[author]
        ):
            self.assertEqual(
                [x["id"] for x in jobs.recordings("Stevenson")], ["1", "2", "3"]
            )

    def test_dictionaries_in_both_directions(self):
        lists = {"en-hu": {"dog": ["kutya"]}, "hu-en": {"ház": ["house"]}}

        def run(*available):
            def fetch(source, target):
                if f"{source}-{target}" not in available:
                    raise ValueError(f"No {source}-{target}")
                return Path(f"{source}-{target}")

            with (
                patch.object(
                    reader, "LIBRARY", self.root / "-".join(("x", *available))
                ),
                patch.object(catalog, "freedict", fetch),
                patch.object(reader, "dictionary", lambda path: lists[path.name]),
            ):
                return jobs.dictionaries("en", "hu", lambda text: None)

        # A list for one direction serves the other one too.
        there, back = {"dog": ["kutya"]}, {"kutya": ["dog"]}
        self.assertEqual(run("en-hu"), {"en-hu": there, "hu-en": back})
        self.assertEqual(
            run("en-hu", "hu-en"),
            {
                "en-hu": {**there, "house": ["ház"]},
                "hu-en": {**back, "ház": ["house"]},
            },
        )
        with self.assertRaisesRegex(ValueError, "No dictionary"):
            run()

    def test_primary_first(self):
        self.book["langs"] = ["en", "es"]
        self.book["chapters"][0]["rows"] = [["Hello.", "Hola.", True]]
        book = catalog.primary_first(self.book, "en")
        self.assertEqual(book["langs"], ["en", "es"])
        book = catalog.primary_first(book, "es")
        self.assertEqual(book["langs"], ["es", "en"])
        rows = book["chapters"][0]["rows"]
        self.assertEqual(rows, [["Hola.", "Hello.", True]])
        # Clips of a synchronized EPUB belong to the first column.
        rows[0].append(["audio.mp3", 0, 1])
        self.assertEqual(catalog.primary_first(book, "en")["langs"], ["es", "en"])

    def test_remove_book(self):
        keys = []
        for title in ("A", "B", "C"):
            reader.publish(self.root, {**self.book, "title": title})
            shelf = json.loads((self.root / "library.json").read_bytes())
            keys.append(shelf["current"])
        for key, left, current in (
            (keys[0], keys[1:], keys[2]),
            (keys[2], keys[1:2], keys[1]),
            (keys[1], [], None),
        ):
            reader.remove(self.root, key)
            shelf = json.loads((self.root / "library.json").read_bytes())
            self.assertEqual((list(shelf["books"]), shelf["current"]), (left, current))


class WindowCase(LibraryCase):
    """Show the library window and run its jobs without worker processes."""

    def setUp(self):
        from PySide6.QtCore import QSettings

        from libris.gui import QApplication, Window
        from libris.library import Library

        super().setUp()
        p = patch.object(
            jobs, "run", lambda job, progress, cancelled: job.execute(progress)
        )
        p.start()
        self.addCleanup(p.stop)
        self.app = QApplication.instance() or QApplication([])
        self.settings = QSettings(
            str(self.root / "settings.ini"), QSettings.Format.IniFormat
        )
        self.window = Window(self.settings)
        self.dialog = Library(self.window)
        self.dialog.set_languages("es", "en")
        self.addCleanup(self.window.close)
        self.addCleanup(self.dialog.close)

    def wait(self):
        deadline = time.monotonic() + 8
        while self.dialog.busy() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        self.assertFalse(self.dialog.busy())

    def edition(self, lang, text, **details):
        """Return a book with one chapter in one language."""
        chapter = {"title": "One", "rows": [[text, "", True]], "audio": {}}
        return {"title": lang, "langs": [lang], "chapters": [chapter], **details}

    def shown(self):
        return self.dialog.tabs.currentWidget().widget()


class WindowTests(WindowCase):
    def test_search_and_use(self):
        dialog, find = self.dialog, self.dialog.find
        docs = [{"key": "/works/OL1W", "title": "Jekyll", "ebook_access": "public"}]
        with patch.object(
            catalog,
            "request",
            side_effect=lambda url: io.BytesIO(json.dumps({"docs": docs}).encode()),
        ):
            find.query.setText("extraño")
            find.search()
            self.wait()
        self.assertEqual([len(hits) for hits in find.hits], [2, 2])
        self.assertEqual(find.hits[0][0]["entry"][0], "62627")
        self.assertIn("SPANISH · 2", find.captions[0].text())
        self.assertIn("Same author", find.lists[1].item(0).text())
        # Open Library has no download, so it only offers its page.
        find.lists[0].setCurrentRow(1)
        self.assertFalse(find.keeps[0].isEnabled())
        with patch("libris.page_find.QDesktopServices.openUrl") as browser:
            find.use(0)
        self.assertEqual(
            browser.call_args.args[0].toString(), "https://openlibrary.org/works/OL1W"
        )
        self.assertIsNone(dialog.create.slots[0].book)
        with patch.object(
            catalog, "edition", return_value=self.edition("en", "Hello.")
        ) as download:
            find.use(1)
            self.wait()
        self.assertEqual(download.call_args.args[1:], ("en", "es"))
        self.assertEqual(download.call_args.args[0][0], "43")
        self.assertIsNotNone(dialog.create.slots[1].book)
        self.assertIs(self.shown(), dialog.create)
        dialog.set_languages("es", "de")
        self.assertEqual(find.hits, [[], []])
        self.assertEqual(find.lists[0].count(), 0)

    def test_recordings_in_the_chosen_language(self):
        dialog, audio = self.dialog, self.dialog.audio
        self.book.update(langs=["en", "es"], gutenberg="43")
        dialog.save(self.book)
        found = [
            {
                "id": str(i),
                "title": title,
                "language": language,
                "num_sections": 1,
                "totaltime": "1:00",
                "url_text_source": f"https://www.gutenberg.org/ebooks/{number}",
            }
            for i, (title, language, number) in enumerate(
                [
                    ("Other", "English", 1),
                    ("Same", "English", 43),
                    ("Uno", "Spanish", 2),
                ]
            )
        ]
        with patch.object(catalog, "recordings", return_value=found):
            audio.term.setText("Stevenson")
            audio.search()
            self.wait()
        self.assertEqual([x["title"] for x in audio.hits], ["Same", "Other"])
        audio.side.setCurrentIndex(audio.side.findData("es"))
        self.assertEqual([x["title"] for x in audio.hits], ["Uno"])
        self.assertEqual(audio.recordings.count(), 1)

    def test_chapter_mapping(self):
        from libris.widgets import Mapping

        chapters = self.book["chapters"]
        tracks = [("Intro", "a"), ("One", "b")]
        for right, start, expected in (
            (tracks, 0, ("Intro", "a")),
            (tracks, 1, ("One", "b")),
            (chapters, 0, chapters[0]),
        ):
            dialog = Mapping(self.dialog, chapters, right, "Attach")
            dialog.right.setCurrentIndex(start)
            self.assertEqual(dialog.mapping, [(0, expected)])
            dialog.close()
        titles = ["Prologue", "One", "Two"]
        story = [{**chapters[0], "title": t} for t in titles]
        dialog = Mapping(
            self.dialog, story, [{**chapters[0], "title": "Credits"}, *story], "Pair"
        )
        self.assertEqual(dialog.mapping, list(enumerate(story)))
        dialog.close()

    def test_navigation(self):
        self.window.open_reader()
        self.assertEqual(self.window.pages.currentIndex(), 1)
        self.assertIs(self.window.library.window(), self.window)
        self.window.show_translator()
        self.assertEqual(self.window.pages.currentIndex(), 0)
        for page in ("create", "find", "audio", "narrators", "words", "home"):
            self.dialog.show_page(getattr(self.dialog, page))
            self.assertIs(self.shown(), getattr(self.dialog, page))

    def test_status_is_cleared_unless_busy(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        dialog = self.dialog
        dialog.resize(900, 600)
        dialog.show()
        dialog.status.setText("Old message")
        bar = dialog.tabs.tabBar()
        QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(2).center())
        self.assertIs(self.shown(), dialog.find)
        self.assertEqual(dialog.status.text(), "")
        release = threading.Event()
        self.addCleanup(release.set)
        dialog.task("Working…", lambda p: release.wait(8), lambda value: None)
        dialog.tabs.tabBarClicked.emit(0)
        self.assertEqual(dialog.status.text(), "Working…")
        release.set()
        self.wait()

    def test_languages(self):
        dialog = self.dialog
        for side, code, expected in (
            (0, "en", ["en", "es"]),
            (1, "en", ["es", "en"]),
            (1, "de", ["es", "de"]),
            (1, "es", ["de", "es"]),
        ):
            dialog.lang[side].setCurrentIndex(dialog.lang[side].findData(code))
            self.assertEqual(dialog.codes(), expected)
            self.assertEqual(
                [self.settings.value(k) for k in ("primary", "secondary")], expected
            )
        self.assertIn("GERMAN", dialog.create.slots[0].heading.text())
        self.assertEqual(dialog.words.key(), "de-es")

    def test_swap(self):
        dialog, slots = self.dialog, self.dialog.create.slots
        slots[0].fill(self.edition("es", "Hola."), "from my books", "key")
        slots[1].fill(self.edition("en", "Hello."), "file.txt", from_file=True)
        slots[1].author.setText("Edited")
        dialog.swap()
        self.assertEqual(dialog.codes(), ["en", "es"])
        self.assertEqual([s.edition()["langs"] for s in slots], [["en"], ["es"]])
        self.assertEqual(slots[0].edition()["author"], "Edited")
        self.assertEqual((slots[0].from_file, slots[1].key), (True, "key"))
        slots[1].clear()
        dialog.swap()
        self.assertEqual([bool(s.book) for s in slots], [False, True])
        self.assertIn("Spanish", slots[0].hint.text())

    def test_editions_follow_the_language_of_the_other_side(self):
        dialog, slots = self.dialog, self.dialog.create.slots
        for from_file in (True, False):
            for side, code in ((0, "en"), (1, "es")):
                with self.subTest(from_file=from_file, side=side):
                    dialog.set_languages("es", "en")
                    slots[0].fill(self.edition("es", "Hola."), "", "a", from_file)
                    slots[1].fill(self.edition("en", "Hello."), "", "b", from_file)
                    dialog.lang[side].setCurrentIndex(dialog.lang[side].findData(code))
                    self.assertEqual(dialog.codes(), ["en", "es"])
                    self.assertEqual([slot.key for slot in slots], ["b", "a"])
                    books = [slot.edition() for slot in slots]
                    self.assertEqual([b["langs"] for b in books], [["en"], ["es"]])
                    self.assertEqual(
                        [b["chapters"][0]["rows"][0][0] for b in books],
                        ["Hello.", "Hola."],
                    )

    def test_slot_from_file(self):
        dialog, slot = self.dialog, self.dialog.create.slots[0]
        path = self.root / "Stevenson_-_Classics_-_Doctor Jekyll.txt"
        path.write_text("Hola.", encoding="utf-8")
        example = (
            Path(__file__).resolve().parents[1] / "examples/story.en-es.bilingual.html"
        )
        for name, filled in (("", False), (example, False), (path, True)):
            with patch(
                "libris.page_create.QFileDialog.getOpenFileName",
                return_value=(str(name), ""),
            ):
                slot.choose_file()
            self.wait()
            self.assertEqual(slot.book is not None, filled)
            self.assertEqual("bilingual" in dialog.status.text(), name == example)
        book = slot.edition()
        self.assertEqual(
            (book["title"], book["author"], book["langs"]),
            ("Doctor Jekyll", "Stevenson", ["es"]),
        )
        self.assertEqual(book["chapters"][0]["rows"][0][0], "Hola.")
        self.assertIn(path.name, slot.origin.text())
        # The file has no language of its own, but a book from the shelf does.
        dialog.set_languages("fr", "en")
        self.assertEqual(slot.edition()["langs"], ["fr"])
        slot.fill(self.edition("fr", "Salut."), "from my books", "key")
        dialog.set_languages("es", "en")
        self.assertIsNone(slot.book)

    def test_slot_from_shelf_and_online(self):
        dialog, slots = self.dialog, self.dialog.create.slots
        slots[0].list_shelf()
        (nothing,) = slots[0].shelf_menu.actions()
        self.assertFalse(nothing.isEnabled())
        dialog.save(self.edition("es", "Hola.", title="Día & noche", author="Poe"))
        dialog.save(self.edition("en", "Hello."))
        dialog.save({**self.book, "langs": ["es", "en"]})
        slots[0].list_shelf()
        (action,) = slots[0].shelf_menu.actions()
        self.assertEqual(action.text(), "Día && noche — Poe")
        action.trigger()
        self.assertEqual(slots[0].title.text(), "Día & noche")
        self.assertIn(slots[0].key, dialog.books)
        # The other edition is found by what is known about this one.
        with patch.object(jobs, "search", return_value=([([], 0), ([], 0)], "")) as run:
            slots[1].find_online()
            self.wait()
        self.assertIs(self.shown(), dialog.find)
        self.assertEqual(run.call_args.args[:2], ("Poe", ["es", "en"]))

    def test_two_editions_are_paired(self):
        dialog, create = self.dialog, self.dialog.create
        self.assertFalse(create.start.isEnabled())
        with patch.object(jobs, "translate") as translate:
            for slot, lang, text in zip(
                create.slots, ("es", "en"), ("Anna llegó.", "Anna came.")
            ):
                slot.fill(self.edition(lang, text), "")
            create.semantic.setChecked(False)
            create.start.click()
            self.wait()
        translate.assert_not_called()
        book = dialog.book()
        self.assertEqual(book["langs"], ["es", "en"])
        self.assertEqual(
            book["chapters"][0]["rows"], [["Anna llegó.", "Anna came.", True]]
        )
        self.assertIs(self.shown(), dialog.home)
        self.assertEqual([s.book for s in create.slots], [None, None])
        self.assertFalse(dialog.home.export.isHidden())

    def test_one_edition_is_translated(self):
        dialog, create = self.dialog, self.dialog.create
        for side, source, target, text, expected in (
            (0, "es", "en", "Hola.", ["Hola.", "<Hola.>", True]),
            (1, "en", "es", "Hello.", ["<Hello.>", "Hello.", True]),
        ):
            with (
                self.subTest(source=source),
                patch.object(catalog, "pair") as pair,
                patch(
                    "libris.models.transformer", return_value=lambda line: f"<{line}>"
                ) as loader,
                patch.object(dialog.audio, "narrate_new") as narrate,
            ):
                create.use(self.edition(source, text), "")
                self.assertIsNotNone(create.slots[side].book)
                create.narrate.setChecked(True)
                create.start.click()
                self.wait()
                pair.assert_not_called()
                job = loader.call_args.args[0]
                self.assertEqual((job.source, job.target), (source, target))
                self.assertEqual(dialog.book()["langs"], ["es", "en"])
                self.assertEqual(dialog.book()["chapters"][0]["rows"], [expected])
                narrate.assert_called_once_with("es")

    def test_word_list_choice(self):
        words = self.dialog.words
        self.assertFalse(words.delete.isEnabled())
        for source, target, key, enabled in (
            ("en", "hu", "en-hu", True),
            ("en", "en", "en-en", False),
            ("en", "synonyms", "synonyms-en", True),
            ("es", "synonyms", "synonyms-es", False),
            ("es", "en", "es-en", True),
        ):
            words.source.setCurrentIndex(words.source.findData(source))
            words.target.setCurrentIndex(words.target.findData(target))
            self.assertEqual(words.key(), key)
            self.assertEqual(words.get.isEnabled(), enabled, key)

    def test_install_and_remove_word_lists(self):
        from PySide6.QtWidgets import QMessageBox

        dialog, words = self.dialog, self.dialog.words

        def names():
            return [
                words.lists.item(i).text().split("\n")[0]
                for i in range(words.lists.count())
            ]

        lists = {
            "es-en": {"casa": ["house"]},
            "en-es": {"house": ["casa"], "a": ["un"]},
        }
        with patch.object(jobs, "dictionaries", return_value=lists) as fetch:
            words.download()
            self.wait()
        self.assertEqual(fetch.call_args.args, ("es", "en"))
        self.assertEqual(names(), ["English → Spanish", "Spanish → English"])
        self.assertIn("2 words", words.lists.item(0).text())
        self.assertEqual(words.get.text(), "Download again")

        thesaurus = self.root / "en.dat"
        thesaurus.write_text("UTF-8\nbook|1\n(noun)|volume\n", encoding="utf-8")
        words.source.setCurrentIndex(words.source.findData("en"))
        words.target.setCurrentIndex(words.target.findData("synonyms"))
        with patch.object(catalog, "download", return_value=thesaurus):
            words.download()
            self.wait()
        self.assertIn("English synonyms", names())

        def load(path):
            with patch(
                "libris.page_words.QFileDialog.getOpenFileName",
                return_value=(str(path), ""),
            ):
                words.load()
            self.wait()
            return json.loads((self.root / "library.json").read_bytes())["words"]

        # Synonyms are no translations, so they stay out of the database.
        thesaurus.write_text("UTF-8\nbook|1\n(noun)|tome\n", encoding="utf-8")
        self.assertEqual(load(thesaurus)["synonyms-en"], {"book": ["tome"]})
        self.assertFalse((self.root / "meanings.sqlite").exists())

        path = self.root / "own.json"
        words.target.setCurrentIndex(words.target.findData("hu"))
        for content, message in (
            ("{}", "No readable"),
            ('{"Dog": "kutya"}', "Installed"),
        ):
            path.write_text(content, encoding="utf-8")
            installed = load(path)
            self.assertIn(message, dialog.status.text())
        # A file for one direction installs both.
        self.assertEqual(installed["en-hu"], {"dog": ["kutya"]})
        self.assertEqual(installed["hu-en"], {"kutya": ["dog"]})
        words.lists.setCurrentRow(names().index("English → Hungarian"))
        for answer in ("No", "Yes"):
            with patch(
                "libris.page_words.QMessageBox.question",
                return_value=QMessageBox.StandardButton[answer],
            ):
                words.remove()
            self.assertEqual("en-hu" in dialog.installed, answer == "No")
        self.assertEqual(len(names()), 4)

    def test_meaning_choice(self):
        from libris.library import Library

        words = self.dialog.words
        self.assertEqual(words.meaning.currentData(), "")
        for code in ("hu", ""):
            words.meaning.setCurrentIndex(words.meaning.findData(code))
            shelf = json.loads((self.root / "library.json").read_bytes())
            self.assertEqual(shelf["meaning"], code)
            self.dialog.save(self.edition("fr", f"Salut {code}."))
            self.assertEqual(words.meaning.currentData(), code)
            other = Library(self.window)
            self.assertEqual(other.words.meaning.currentData(), code)
            other.close()

    def test_shelf_page(self):
        from PySide6.QtWidgets import QMessageBox

        dialog, home = self.dialog, self.dialog.home
        self.assertEqual(home.stack.currentIndex(), 1)
        dialog.save(self.edition("fr", "Salut."))
        dialog.save({**self.book, "langs": ["es", "en"]})
        self.assertEqual(home.list.topLevelItemCount(), 2)
        self.assertEqual(home.list.currentItem().text(1), "ES + EN")
        self.assertTrue(home.extend.isHidden())
        home.list.setCurrentItem(home.list.topLevelItem(1))
        self.assertEqual(dialog.book()["langs"], ["fr"])
        self.assertTrue(home.export.isHidden())
        # A third language becomes the primary one.
        home.make_bilingual()
        self.assertEqual(dialog.codes(), ["fr", "en"])
        self.assertIsNotNone(dialog.create.slots[0].book)
        for answer, left in (("No", 2), ("Yes", 1), ("Yes", 0)):
            with patch(
                "libris.page_books.QMessageBox.question",
                return_value=QMessageBox.StandardButton[answer],
            ):
                home.remove()
            self.assertEqual(len(dialog.books), left)
        self.assertIsNone(dialog.book())
        self.assertEqual(home.stack.currentIndex(), 1)

    def test_export_book_dialog(self):
        from PySide6.QtWidgets import QMessageBox

        dialog = self.dialog

        def export(name, chosen="", answer=QMessageBox.StandardButton.No):
            with (
                patch(
                    "libris.library.QFileDialog.getSaveFileName",
                    return_value=(name and str(self.root / name), chosen),
                ) as save,
                patch(
                    "libris.library.QMessageBox.question", return_value=answer
                ) as question,
            ):
                dialog.export_book()
                self.wait()
            return save, question

        dialog.save(self.book)
        export("one.txt")[0].assert_not_called()
        self.assertIn("bilingual", dialog.status.text())
        self.book.update(title='Day / "Día": 1', langs=["en", "es"])
        self.book["chapters"][0]["rows"] = [["Hello.", "Hola.", True]]
        dialog.save(self.book)
        save, _ = export("")
        suggested = save.call_args.args[2]
        self.assertNotRegex(suggested, r'[\\/:*?"<>|]')
        self.assertIn("en-es", suggested)
        filters = save.call_args.args[3].split(";;")
        chosen = next(f for f in filters if "*.txt" in f)

        path = self.root / "Vol. 2.txt"
        export("Vol. 2", chosen)[1].assert_not_called()
        self.assertIn("Hello.\nHola.", path.read_text(encoding="utf-8"))
        self.assertIn(str(path), dialog.status.text())
        path.write_text("Old")
        export("Vol. 2", chosen)[1].assert_called_once()
        self.assertEqual(path.read_text(), "Old")
        export("Vol. 2", chosen, QMessageBox.StandardButton.Yes)
        self.assertIn("Hola.", path.read_text(encoding="utf-8"))
        # The file dialog has already asked about a complete name.
        path.write_text("Old")
        export("Vol. 2.txt", chosen)[1].assert_not_called()
        self.assertIn("Hola.", path.read_text(encoding="utf-8"))

    def test_voice_choices(self):
        audio = self.dialog.audio
        self.book["langs"] = ["es", "hu"]
        self.dialog.save(self.book)

        def offered():
            self.assertEqual(audio.voice.currentText(), "")
            return [audio.voice.itemText(i) for i in range(audio.voice.count())]

        for lang, engine in (("hu", "omnivoice"), ("es", "timed")):
            audio.side.setCurrentIndex(audio.side.findData(lang))
            self.assertEqual(audio.engine.currentData(), engine)
            self.assertEqual(offered(), list(live.VOICES.get(lang, ())))
        audio.voice.setCurrentIndex(1)
        audio.engine.setCurrentIndex(audio.engine.findData("omnivoice"))
        self.assertEqual(offered(), [])
        audio.voice.setEditText("calm narrator")
        self.assertEqual(audio.voice.currentText(), "calm narrator")
