import os
import shutil
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from libris import reader

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class ControlTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        path = patch.object(reader, "LIBRARY", self.root)
        path.start()
        self.addCleanup(path.stop)

    def test_shortcut_settings(self):
        from PySide6.QtCore import QSettings
        from PySide6.QtGui import QKeySequence
        from PySide6.QtTest import QTest

        from libris.gui import QApplication, Window

        app = QApplication.instance() or QApplication([])
        settings = QSettings(str(self.root / "prefs.ini"), QSettings.Format.IniFormat)
        w = Window(settings)
        w.show()
        w.activateWindow()
        QTest.qWait(50)
        self.addCleanup(w.close)
        QTest.keySequence(w, QKeySequence("Ctrl+,"))
        self.assertEqual(w.stack.currentIndex(), 1)
        prefs = w.preferences
        prefs.palette_choice.setCurrentIndex(prefs.palette_choice.findData("sage"))
        prefs.editors["library"].setKeySequence(QKeySequence("Ctrl+1"))
        prefs.save()
        self.assertEqual(w.stack.currentIndex(), 1)
        self.assertIn("Ctrl+1", prefs.warning.text())
        prefs.editors["library"].setKeySequence(QKeySequence("F8"))
        prefs.save()
        self.assertEqual(w.stack.currentIndex(), 0)
        self.assertEqual(settings.value("theme"), "sage")
        QTest.keySequence(w, QKeySequence("F8"))
        self.assertEqual(w.pages.currentIndex(), 1)
        w.command("settings")
        self.assertEqual(w.stack.currentIndex(), 1)
        w.close_settings()
        self.assertEqual(w.pages.currentIndex(), 1)
        w.close()
        other = Window(settings)
        self.assertEqual(other.keys["F8"], "library")
        self.assertEqual(other.settings.value("theme"), "sage")
        other.close()
        app.processEvents()

    @unittest.skipUnless(
        find_spec("playwright") and shutil.which("google-chrome"),
        "Optional Chrome/Playwright smoke test",
    )
    def test_bilingual_controls(self):
        from playwright.sync_api import sync_playwright

        rows = [[f"Hello {i}", f"Hola {i}", True] for i in range(6)]
        book = {
            "title": "Test",
            "langs": ["en", "es"],
            "chapters": [dict(reader.chapter(n), rows=rows) for n in ("One", "Two")],
        }
        index = reader.publish(self.root, book)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=shutil.which("google-chrome"))
            page = browser.new_page(viewport={"width": 384, "height": 780})
            page.set_default_timeout(5000)
            page.goto(index.as_uri())
            page.wait_for_selector(".word")
            self.assertLessEqual(page.evaluate("document.body.scrollWidth"), 384)
            page.keyboard.press("Control+,")
            page.select_option("#palette", "midnight")
            page.locator('[data-action="after"]').press("F8")
            page.click("#apply")
            page.keyboard.press("F8")
            self.assertEqual(page.evaluate("position.row"), 1)
            page.select_option("#language", "es")
            page.evaluate("""() => {
              window.spoken=[];
              window.SpeechSynthesisUtterance=class {constructor(text){this.text=text;}};
              Object.defineProperty(speechSynthesis,"speak",{value:utterance=>spoken.push([utterance.lang,utterance.text])});
              selectedVoice={};
              document.querySelector("#speak").disabled=false;
              const p=page.children[3].querySelector('p[lang="en"]');
              getSelection().selectAllChildren(p);
              p.dispatchEvent(new PointerEvent("pointerup",{bubbles:true}));
            }""")
            self.assertEqual(page.evaluate("spoken"), [["es", "Hola 3"]])
            self.assertEqual(page.input_value("#progress"), "3")
            page.evaluate("book.chapters[1].audio.en='unused.mp3';openChapter(1)")
            self.assertEqual(page.input_value("#voice"), "tts:1")
            page.select_option("#mode", "0")
            page.evaluate("highlight(4,1,0)")
            self.assertEqual(page.input_value("#progress"), "4")
            self.assertEqual(page.input_value("#language"), "es")
            page.reload()
            page.wait_for_selector(".word")
            self.assertEqual(page.input_value("#language"), "es")
            self.assertEqual(page.evaluate("palette"), "midnight")
            browser.close()

    @unittest.skipUnless(
        find_spec("playwright") and shutil.which("google-chrome"),
        "Optional Chrome/Playwright smoke test",
    )
    def test_rows_without_a_counterpart(self):
        from playwright.sync_api import sync_playwright

        rows = [
            ["Hello 0", "Hola 0", True],
            ["Only English", "", True],
            ["", "Solo", True],
            ["Hello 3", "Hola 3", True],
            ["The end", "", True],
        ]
        book = {
            "title": "Test",
            "langs": ["en", "es"],
            "chapters": [dict(reader.chapter("One"), rows=rows)],
        }
        index = reader.publish(self.root, book)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=shutil.which("google-chrome"))
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.goto(index.as_uri())
            page.wait_for_selector(".word")
            page.select_option("#language", "es")
            page.evaluate("""() => {
              window.spoken=[];
              window.SpeechSynthesisUtterance=class {constructor(text){this.text=text;}};
              Object.defineProperty(speechSynthesis,"speak",{value:utterance=>{
                spoken.push(utterance.text);
                window.current=utterance;
              }});
              selectedVoice={};
              document.querySelector("#speak").disabled=false;
              document.querySelector("#speak").click();
            }""")
            self.assertEqual(page.evaluate("spoken"), ["Hola 0"])
            for row, text in ((2, "Solo"), (3, "Hola 3")):
                page.evaluate("current.onend()")
                self.assertEqual(page.evaluate("spoken.at(-1)"), text)
                self.assertEqual(page.evaluate("position.row"), row)
            page.evaluate("current.onend()")
            self.assertEqual(page.evaluate("spoken"), ["Hola 0", "Solo", "Hola 3"])
            self.assertFalse(page.evaluate("!!speaking"))
            # Only side by side does an empty cell keep the columns in place.
            visible = """() => [...document.querySelectorAll("article p")]
              .filter(p => !p.textContent && p.checkVisibility()).length"""
            for mode, count in (("both", 0), ("1", 0), ("columns", 3)):
                page.select_option("#mode", mode)
                self.assertEqual(page.evaluate(visible), count, mode)
            browser.close()
