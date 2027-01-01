"""Desktop library: shelf, new bilingual books, search, audio and word lists."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QMessageBox,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import reader
from .books import OUTPUTS
from .editions import export_book
from .gui import label
from .jobs import Work
from .models import LANGUAGES
from .page_audio import AudioPage
from .page_books import BooksPage
from .page_create import CreatePage
from .page_find import FindPage
from .page_narrators import NarratorsPage
from .page_words import WordsPage
from .typedefs import Book
from .widgets import Task, button, choice, row

if TYPE_CHECKING:
    from .gui import Window


class Library(QWidget):
    """Library pages that share two languages, the shelf and one running task."""

    def __init__(self, parent: Window) -> None:
        super().__init__(parent)
        self.host = parent
        self.setObjectName("window")
        self.worker: Task | None = None
        self.books: dict[str, Book] = {}
        self.installed: dict[str, int] = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(26, 14, 26, 14)
        root.setSpacing(12)
        self.controls = QWidget()
        root.addWidget(self.controls, 1)
        layout = QVBoxLayout(self.controls)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        bar = QGridLayout()
        bar.setHorizontalSpacing(14)
        bar.setVerticalSpacing(6)
        layout.addLayout(bar)
        names = sorted((name, code) for code, (name, _) in LANGUAGES.items())
        self.lang = [choice(), choice()]
        # Learners usually read a translation target and know the source language.
        initial = (
            parent.settings.value("primary", parent.target.currentData()),
            parent.settings.value("secondary", parent.source.currentData()),
        )
        for i, (combo, code, text) in enumerate(
            zip(
                self.lang,
                initial,
                ("PRIMARY · I WANT TO READ", "SECONDARY · I KNOW"),
            )
        ):
            for name, key in names:
                combo.addItem(name, key)
            combo.setCurrentIndex(max(0, combo.findData(code)))
            combo.setAccessibleName(text.title())
            bar.addWidget(label(text), 0, 2 * i)
            bar.addWidget(combo, 1, 2 * i)
            bar.setColumnStretch(2 * i, 1)
        swap = button("⇄", self.swap, "swap")
        swap.setToolTip("Swap the languages and the chosen editions")
        swap.setAccessibleName("Swap languages")
        bar.addWidget(swap, 1, 1)
        self.previous = self.codes()
        # The audio page shows this selector. The shelf list follows it.
        self.shelf = choice()
        self.home = BooksPage(self)
        self.create = CreatePage(self)
        self.find = FindPage(self)
        self.audio = AudioPage(self)
        self.narrators = NarratorsPage(self)
        self.words = WordsPage(self)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        layout.addWidget(self.tabs, 1)
        for page, title in (
            (self.home, "My books"),
            (self.create, "New bilingual book"),
            (self.find, "Find books"),
            (self.audio, "Audio"),
            (self.narrators, "Narrators"),
            (self.words, "Word meanings"),
        ):
            # Separate scroll areas keep a tall page from stretching the others.
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setWidget(page)
            self.tabs.addTab(area, title)
        self.status = label("", "status")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.cancel = button("Stop", self.stop)
        self.cancel.hide()
        row(root, self.status, self.cancel).setStretch(0, 1)
        self.tabs.tabBarClicked.connect(self.clear_status)
        self.shelf.currentIndexChanged.connect(self.selected)
        for combo in self.lang:
            combo.currentIndexChanged.connect(self.languages)
        self.reload()
        self.languages()

    def show_page(self, page: QWidget) -> None:
        """Switch to one of the library pages."""
        pages = [self.tabs.widget(i).widget() for i in range(self.tabs.count())]
        self.tabs.setCurrentIndex(pages.index(page))

    def clear_status(self) -> None:
        """Drop the message of another page, unless a task is still running."""
        if not self.busy():
            self.status.clear()

    def busy(self) -> bool:
        """Tell whether a task is running."""
        return self.worker is not None

    def stop(self) -> None:
        """Ask the running task to stop."""
        if self.worker:
            self.worker.requestInterruption()
            self.cancel.setEnabled(False)
            self.status.setText("Stopping…")

    def task(
        self,
        message: str,
        job: Work | Callable[[Callable[[str], None]], Any],
        done: Callable[[Any], object],
    ) -> None:
        """Run a job in the background, then pass its result to ``done``."""
        if self.busy():
            return
        self.status.setText(message)
        self.controls.setEnabled(False)
        self.cancel.setEnabled(True)
        self.cancel.show()
        self.worker = Task(self, job)
        self.callback = done
        self.worker.message.connect(self.status.setText)
        self.worker.finished.connect(self.task_finished)
        self.worker.start()

    def task_finished(self) -> None:
        """Show the error or hand over the result of the finished task."""
        task = self.worker
        done = self.callback
        self.worker = None
        self.controls.setEnabled(True)
        self.cancel.hide()
        task.deleteLater()
        if task.error:
            self.status.setText(task.error[-400:])
        else:
            try:
                done(task.result)
            except Exception as e:
                self.status.setText(str(e))

    def codes(self) -> list[str]:
        """Return the primary and secondary language codes."""
        return [v.currentData() for v in self.lang]

    def set_languages(self, primary: str, secondary: str) -> None:
        """Select both languages at once."""
        for combo, code in zip(self.lang, (primary, secondary)):
            combo.blockSignals(True)
            combo.setCurrentIndex(combo.findData(code))
            combo.blockSignals(False)
        self.languages()

    def swap(self) -> None:
        """Exchange the languages together with the editions chosen for them."""
        primary, secondary = self.codes()
        self.create.swap()
        self.set_languages(secondary, primary)

    def languages(self) -> None:
        """Update the pages after a language change."""
        codes = self.codes()
        if codes[0] == codes[1]:
            # Picking the other side's language means trading places.
            changed = 0 if codes[0] != self.previous[0] else 1
            other = self.lang[1 - changed]
            other.blockSignals(True)
            other.setCurrentIndex(other.findData(self.previous[changed]))
            other.blockSignals(False)
            self.create.swap()
            codes = self.codes()
        for name, code in zip(("primary", "secondary"), codes):
            self.host.settings.setValue(name, code)
        for slot in self.create.slots:
            slot.language_changed()
        if codes != self.previous or not self.find.captions[0].text():
            self.find.clear()
        self.previous = codes
        self.create.refresh()
        self.words.reload()

    def reload(self) -> None:
        """Read the shelf again if another process changed it."""
        file = reader.LIBRARY / "library.json"
        stamp = file.stat().st_mtime_ns if file.exists() else None
        if hasattr(self, "shelf_stamp") and self.shelf_stamp == stamp:
            return
        data = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
        self.shelf_stamp = stamp
        self.books = data.get("books", {})
        self.meaning = data.get("meaning", "")
        self.installed = {k: len(v) for k, v in data.get("words", {}).items() if v}
        self.home.reload()
        self.shelf.blockSignals(True)
        self.shelf.clear()
        for key, book in reversed(self.books.items()):
            self.shelf.addItem(
                " + ".join(book["langs"]).upper() + " · " + book["title"], key
            )
        self.shelf.setCurrentIndex(self.shelf.findData(data.get("current")))
        self.shelf.blockSignals(False)
        self.selected()
        self.words.reload()

    def book(self) -> Book | None:
        """Return the active book."""
        return self.books.get(self.shelf.currentData())

    def selected(self) -> None:
        """Update the pages for the active book."""
        self.home.selected()
        self.audio.reload()

    def save(self, book: Book) -> None:
        """Add a book to the shelf and make it active."""
        reader.publish(reader.LIBRARY, book)
        self.reload()
        self.status.setText(f"Saved “{book['title']}” to your books.")

    def need(self) -> bool:
        """Return whether a book is active, with a hint if none is."""
        if not self.book():
            self.status.setText("Create or find a book first.")
        return bool(self.book())

    def export_book(self) -> None:
        """Save the active bilingual book in one of the Translator's formats."""
        if not self.need():
            return
        book = self.book()
        if len(book["langs"]) != 2:
            self.status.setText(
                "Choose a bilingual book, or select Make bilingual for this one."
            )
            return
        filters = {f"{fmt.upper()} (*.{fmt})": f".{fmt}" for fmt in OUTPUTS}
        title = re.sub(r'[\\/:*?"<>|\s]+', " ", book["title"]).strip(" .")[:120]
        name, chosen = QFileDialog.getSaveFileName(
            self,
            "Export bilingual book",
            f"{title or 'book'}.{'-'.join(book['langs'])}.bilingual.epub",
            ";;".join(filters),
        )
        if not name:
            return
        path = Path(name)
        if path.suffix[1:] not in OUTPUTS:
            # The dialog only checked the name without the added suffix.
            path = path.with_name(path.name + filters.get(chosen, ".epub"))
            if (
                path.exists()
                and QMessageBox.question(self, "Existing file", f"Replace {path.name}?")
                != QMessageBox.StandardButton.Yes
            ):
                return
        self.task(
            f"Writing {path.name}…",
            Work(export_book, copy.deepcopy(book), path),
            lambda value: self.status.setText(f"Saved {value}"),
        )

    def export_shelf(self) -> None:
        """Save the whole shelf for a reader on another device."""
        from .portable import export

        if not self.need():
            return
        path = QFileDialog.getSaveFileName(
            self,
            "Export all shelf books, dictionaries and audio",
            "Libris.zip",
            "Libris archive (*.zip)",
        )[0]
        if path:
            self.task(
                "Packing the shelf for another device…",
                lambda p: export(Path(path), progress=p),
                lambda value: self.status.setText(f"Saved {value}"),
            )

    def read(self) -> None:
        """Open the active book in the reader."""
        if self.need():
            key = self.shelf.currentData()

            def launch(index: Path) -> None:
                self.host.show_reader(index, self.audio.program.text().strip(), key)

            self.task(
                "Opening reader…",
                lambda p: reader.shelf_index(reader.LIBRARY),
                launch,
            )
