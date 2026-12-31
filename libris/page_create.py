"""Page that makes a bilingual book from one or two editions."""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFrame,
    QLineEdit,
    QMenu,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import catalog, jobs, reader
from .books import INPUTS
from .gui import label
from .jobs import Work
from .matching import paths
from .models import LANGUAGES, MODELS, external
from .typedefs import Book, Chapter
from .widgets import Mapping, button, choice, form, note, row

if TYPE_CHECKING:
    from .library import Library

SIDES = ("PRIMARY", "SECONDARY")


def guess_details(book: Book) -> tuple[str, str]:
    """Return title and author, reading them from the file name if needed.

    Names look like "Title - Author" or "Author_-_Series_-_Title".
    """
    title, author = book["title"], book.get("author", "")
    if not author and "_-_" in title:
        author, *_, title = title.replace("_", " ").split(" - ")
    elif not author and " - " in title:
        title, author = title.rsplit(" - ", 1)
        title = re.sub(r"^.*?\s-\d+-\s+", "", title)
    return title, author


class Slot(QFrame):
    """One edition of the new book, or a note that a model will translate it."""

    changed = Signal()

    def __init__(self, page: CreatePage, side: int) -> None:
        super().__init__()
        self.page, self.side = page, side
        self.book: Book | None = None
        self.key: str | None = None
        self.from_file = False
        self.setObjectName("panel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 16)
        layout.setSpacing(10)
        self.heading = label("", "caption")
        layout.addWidget(self.heading)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack)
        empty = QWidget()
        options = QVBoxLayout(empty)
        options.setContentsMargins(0, 0, 0, 0)
        options.setSpacing(10)
        self.hint = note()
        self.hint.setAlignment(Qt.AlignmentFlag.AlignTop)
        options.addWidget(self.hint, 1)
        options.addWidget(button("Choose a file…", self.choose_file))
        self.shelf = button("From my books", lambda: None)
        self.shelf_menu = QMenu(self.shelf)
        self.shelf_menu.aboutToShow.connect(self.list_shelf)
        self.shelf.setMenu(self.shelf_menu)
        options.addWidget(self.shelf)
        options.addWidget(button("Find online…", self.find_online))
        self.stack.addWidget(empty)
        filled = QWidget()
        details = QVBoxLayout(filled)
        details.setContentsMargins(0, 0, 0, 0)
        details.setSpacing(10)
        fields = form(details)
        self.title, self.author = QLineEdit(), QLineEdit()
        self.author.setPlaceholderText("Optional")
        for i, (name, field) in enumerate(
            (("Title", self.title), ("Author", self.author))
        ):
            field.setAccessibleName(name)
            fields.addWidget(note(name), i, 0)
            fields.addWidget(field, i, 1)
        self.origin = note()
        self.origin.setAlignment(Qt.AlignmentFlag.AlignTop)
        details.addWidget(self.origin, 1)
        details.addWidget(button("Choose another", self.clear))
        self.stack.addWidget(filled)

    @property
    def lang(self) -> str:
        """Language code of this side."""
        return self.page.library.codes()[self.side]

    def fill(
        self,
        book: Book,
        origin: str,
        key: str | None = None,
        from_file: bool = False,
    ) -> None:
        """Put an edition into this slot."""
        if len(book["langs"]) != 1:
            self.page.library.status.setText(
                "This file is already bilingual. Open it with Read file."
            )
            return
        if not book["chapters"]:
            self.page.library.status.setText(
                "No readable text in this file. Scanned pages need OCR first."
            )
            return
        self.book, self.key, self.from_file = book, key, from_file
        title, author = guess_details(book)
        self.title.setText(title)
        self.title.setCursorPosition(0)
        self.author.setText(author)
        self.author.setCursorPosition(0)
        count = len(book["chapters"])
        self.origin.setText(f"{count} chapter{'s' * (count != 1)} · {origin}")
        self.stack.setCurrentIndex(1)
        self.page.library.status.clear()
        self.changed.emit()

    def clear(self) -> None:
        """Empty this slot."""
        self.book = self.key = None
        self.stack.setCurrentIndex(0)
        self.changed.emit()

    def edition(self) -> Book:
        """Return a copy of the edition with the edited details."""
        assert self.book is not None
        book = copy.deepcopy(self.book)
        book["title"] = self.title.text().strip() or book["title"]
        book["author"] = self.author.text().strip()
        if self.from_file:
            book["langs"] = [self.lang]
        book["chapters"] = reader.recover_chapters(book["chapters"])
        return book

    def state(self) -> tuple[Book | None, str, str, str, str | None, bool]:
        """Return the contents, so that two slots can be exchanged."""
        return (
            self.book,
            self.title.text(),
            self.author.text(),
            self.origin.text(),
            self.key,
            self.from_file,
        )

    def restore(
        self, state: tuple[Book | None, str, str, str, str | None, bool]
    ) -> None:
        """Take over the contents of another slot."""
        self.book, title, author, origin, self.key, self.from_file = state
        self.title.setText(title)
        self.author.setText(author)
        self.origin.setText(origin)
        self.stack.setCurrentIndex(int(self.book is not None))

    def language_changed(self) -> None:
        """Drop an edition whose own language no longer fits this side."""
        if (
            self.book
            and not self.from_file
            and self.book["langs"][0].split("-")[0] != self.lang
        ):
            self.clear()

    def choose_file(self) -> None:
        """Read an edition from a file."""
        name = LANGUAGES[self.lang][0]
        path = QFileDialog.getOpenFileName(
            self,
            f"Choose the {name} edition",
            "",
            "Books (" + " ".join("*." + fmt for fmt in INPUTS) + ")",
        )[0]
        if path:
            other = self.page.library.codes()[1 - self.side]
            self.page.library.task(
                f"Reading {Path(path).name}…",
                Work(reader.load_book, Path(path), self.lang, other, reader.LIBRARY),
                lambda book: self.fill(book, Path(path).name, from_file=True),
            )

    def list_shelf(self) -> None:
        """Offer the books on the shelf that are in this language."""
        self.shelf_menu.clear()
        for key, book in reversed(self.page.library.books.items()):
            if [x.split("-")[0] for x in book["langs"]] == [self.lang]:
                author = book.get("author", "")
                text = book["title"] + (f" — {author}" if author else "")
                self.shelf_menu.addAction(
                    text[:80].replace("&", "&&"),
                    lambda key=key, book=book: self.fill(book, "from my books", key),
                )
        if self.shelf_menu.isEmpty():
            name = LANGUAGES[self.lang][0]
            self.shelf_menu.addAction(f"No {name} books yet").setEnabled(False)

    def find_online(self) -> None:
        """Search for this edition, using what is known from the other one."""
        other = self.page.slots[1 - self.side]
        query = ""
        if other.book:
            query = other.author.text().strip() or other.title.text().strip()
        self.page.library.find.start(query)


class CreatePage(QWidget):
    """Two editions side by side, with one button to combine them."""

    def __init__(self, library: Library) -> None:
        super().__init__()
        self.library = library
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 14, 0, 0)
        layout.setSpacing(14)
        layout.addWidget(
            note(
                "Choose the book in one or both languages. Two editions are matched"
                " sentence by sentence. If one is missing, a model translates it."
            )
        )
        self.slots = [Slot(self, 0), Slot(self, 1)]
        cards = row(layout, *self.slots)
        cards.setSpacing(16)
        for i, slot in enumerate(self.slots):
            cards.setStretch(i, 1)
            slot.changed.connect(self.refresh)
        self.translation = QWidget()
        settings = form(QVBoxLayout(self.translation))
        settings.parentWidget().layout().setContentsMargins(0, 0, 0, 0)
        self.model = choice()
        host = library.host
        for key, name in MODELS.items():
            self.model.addItem(name, key)
        self.model.setCurrentIndex(host.model.currentIndex())
        self.model.currentIndexChanged.connect(host.model.setCurrentIndex)
        host.model.currentIndexChanged.connect(self.model.setCurrentIndex)
        host.model.currentIndexChanged.connect(self.refresh)
        settings.addWidget(note("Translate with"), 0, 0)
        settings.addWidget(self.model, 0, 1)
        self.model_hint = note()
        settings.addWidget(self.model_hint, 1, 1)
        layout.addWidget(self.translation)
        self.matching = QWidget()
        options = QVBoxLayout(self.matching)
        options.setContentsMargins(0, 0, 0, 0)
        cached = all(p.is_file() for p in paths())
        self.semantic = QCheckBox(
            "Compare meaning" + ("" if cached else " · downloads 122 MiB")
        )
        self.semantic.setToolTip(
            "More accurate, but takes a few minutes for a novel. Otherwise names,"
            " numbers and sentence length decide."
        )
        self.semantic.setChecked(cached)
        row(
            options,
            self.semantic,
            None,
            button("Choose chapters…", self.pair_chapters),
        )
        layout.addWidget(self.matching)
        self.narrate = QCheckBox()
        layout.addWidget(self.narrate)
        self.plan = label("", "status")
        self.plan.setWordWrap(True)
        self.start = button("CREATE BOOK", self.create, "primary")
        row(layout, self.plan, self.start).setStretch(0, 1)
        layout.addStretch(1)

    def refresh(self) -> None:
        """Say what will happen with the current selection."""
        codes = self.library.codes()
        names = [LANGUAGES[code][0] for code in codes]
        books = [slot.book for slot in self.slots]
        for i, slot in enumerate(self.slots):
            slot.heading.setText(f"{SIDES[i]} · {names[i].upper()}")
            slot.hint.setText(
                f"No {names[i]} edition chosen. It will be translated from"
                f" {names[1 - i]}."
                if books[1 - i]
                else f"The book in {names[i]}, "
                + (
                    "the language you want to read."
                    if i == 0
                    else "the language you know."
                )
            )
        self.translation.setVisible(books.count(None) == 1)
        self.matching.setVisible(all(books))
        self.model_hint.setText(
            self.library.host.hint.text() + " More settings are in Translator."
        )
        self.narrate.setText(
            f"Also record a {names[0]} audiobook afterwards · can take hours"
        )
        self.narrate.setVisible(any(books))
        self.start.setEnabled(any(books))
        if all(books):
            text = f"Ready to match the {names[0]} and {names[1]} editions."
        elif any(books):
            source = 0 if books[0] else 1
            text = f"Ready to translate from {names[source]} into {names[1 - source]}."
        else:
            text = "Choose at least one edition."
        self.plan.setText(text)

    def swap(self) -> None:
        """Exchange both editions."""
        first, second = (slot.state() for slot in self.slots)
        self.slots[0].restore(second)
        self.slots[1].restore(first)

    def use(self, book: Book, origin: str, key: str | None = None) -> None:
        """Put a book into the slot of its language and show this page."""
        lang = book["langs"][0].split("-")[0]
        if lang not in LANGUAGES:
            self.library.status.setText(f"Unsupported language: {lang}")
            return
        if lang not in self.library.codes():
            self.library.set_languages(lang, self.library.codes()[1])
        self.slots[self.library.codes().index(lang)].fill(book, origin, key)
        self.library.show_page(self)

    def create(self) -> None:
        """Match the two editions, or translate the only one."""
        if all(slot.book for slot in self.slots):
            self.pair()
        elif any(slot.book for slot in self.slots):
            self.translate()

    def pair_chapters(self) -> None:
        """Let the user choose the chapters to match."""
        editions = [slot.edition() for slot in self.slots]
        names = [LANGUAGES[code][0] for code in self.library.codes()]
        dialog = Mapping(
            self,
            editions[0]["chapters"],
            editions[1]["chapters"],
            "Create book",
            (names[0], names[1]),
        )
        if dialog.exec():
            self.pair(dialog.mapping)

    def pair(self, mapping: list[tuple[int, Chapter]] | None = None) -> None:
        """Match both editions, or only the chapters in ``mapping``."""
        first, second = (slot.edition() for slot in self.slots)
        self.library.task(
            "Matching both editions…",
            Work(
                catalog.pair,
                first,
                second,
                mapping,
                self.semantic.isChecked(),
                report=True,
            ),
            self.finished,
        )

    def translate(self) -> None:
        """Translate the only edition into the other language."""
        source = 0 if self.slots[0].book else 1
        codes = self.library.codes()
        host = self.library.host
        model = host.model.currentData()
        weights = host.weights.text()
        self.library.task(
            "Loading translation model…",
            Work(
                jobs.translate,
                self.slots[source].edition(),
                codes[1 - source],
                codes[0],
                model,
                "auto" if external(model) else host.device.currentData(),
                Path(weights) if weights and not external(model) else None,
                report=True,
            ),
            self.finished,
        )

    def finished(self, book: Book) -> None:
        """Save the new book, show it and start the audiobook if requested."""
        narrate = self.narrate.isChecked()
        self.library.save(book)
        for slot in self.slots:
            slot.clear()
        self.narrate.setChecked(False)
        self.library.show_page(self.library.home)
        if narrate:
            self.library.audio.narrate_new(self.library.codes()[0])
