"""Page that searches free books and published editions."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QLineEdit, QVBoxLayout, QWidget

from . import catalog, jobs
from .jobs import Work
from .models import LANGUAGES
from .typedefs import Book
from .widgets import button, card, note, results, row

if TYPE_CHECKING:
    from .library import Library


class FindPage(QWidget):
    """One search with the results for both languages side by side."""

    def __init__(self, library: Library) -> None:
        super().__init__()
        self.library = library
        self.hits: list[list[dict[str, Any]]] = [[], []]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 14, 0, 0)
        layout.setSpacing(14)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Title or author")
        self.query.setClearButtonEnabled(True)
        self.query.returnPressed.connect(self.search)
        row(layout, self.query, button("Search", self.search)).setStretch(0, 1)
        self.lists, self.captions, self.uses, self.keeps = [], [], [], []
        columns = row(layout)
        columns.setSpacing(16)
        layout.setStretch(1, 1)
        for i in range(2):
            box, content = card("")
            caption = content.itemAt(0).widget()
            found = results()
            content.addWidget(found, 1)
            use = button("", lambda i=i: self.use(i))
            keep = button("Add to my books", lambda i=i: self.keep(i), "mode")
            content.addWidget(use)
            content.addWidget(keep)
            found.currentRowChanged.connect(lambda _, i=i: self.selected(i))
            found.itemDoubleClicked.connect(lambda _, i=i: self.use(i))
            self.lists.append(found)
            self.captions.append(caption)
            self.uses.append(use)
            self.keeps.append(keep)
            columns.addWidget(box, 1)
        layout.addWidget(
            note(
                "Searches Project Gutenberg and Open Library. Only your search words"
                " are sent. Leave the field empty to browse Gutenberg."
            )
        )

    def start(self, query: str) -> None:
        """Open the page and search if there is something to look for."""
        self.library.show_page(self)
        self.query.setText(query)
        self.query.setFocus()
        self.query.selectAll()
        if query:
            self.search()

    def search(self, refresh: bool = False) -> None:
        """Search every source in both languages."""
        self.clear()
        self.library.task(
            "Searching…",
            Work(jobs.search, self.query.text(), self.library.codes(), refresh),
            self.show_hits,
        )

    def clear(self) -> None:
        """Remove the results, for example after a language change."""
        for i, code in enumerate(self.library.codes()):
            self.hits[i] = []
            self.lists[i].clear()
            self.captions[i].setText(LANGUAGES[code][0].upper())
            self.selected(i)

    def show_hits(
        self, result: tuple[list[tuple[list[dict[str, Any]], int]], str]
    ) -> None:
        """List the search results."""
        found, warning = result
        for i, (hits, total) in enumerate(found):
            name = LANGUAGES[self.library.codes()[i]][0].upper()
            self.hits[i] = hits
            shown = f"{len(hits):,} OF {total:,}" if total > len(hits) else f"{total:,}"
            self.captions[i].setText(f"{name} · {shown}")
            self.lists[i].addItems(
                [
                    x["title"].replace("\n", " ")
                    + (f" — {x['author']}" if x["author"] else "")
                    + f"\n{x['note']}"
                    for x in hits
                ]
            )
            self.lists[i].setCurrentRow(0 if hits else -1)
            self.selected(i)
        if not any(self.hits):
            text = "Nothing found. Try only the author's surname."
        elif any(total > len(hits) for hits, total in found):
            text = "Add a word to narrow the results."
        else:
            text = ""
        self.library.status.setText(f"{warning} {text}".strip())

    def hit(self, i: int) -> dict[str, Any] | None:
        """Return the selected result in one language."""
        index = self.lists[i].currentRow()
        return self.hits[i][index] if 0 <= index < len(self.hits[i]) else None

    def selected(self, i: int) -> None:
        """Offer what the selected result allows."""
        hit = self.hit(i)
        name = LANGUAGES[self.library.codes()[i]][0]
        web = bool(hit and not hit["entry"])
        self.uses[i].setText("Open web page" if web else f"Use as {name} edition")
        self.uses[i].setEnabled(hit is not None)
        self.keeps[i].setEnabled(hit is not None and not web)

    def download(self, i: int, done: Any) -> None:
        """Fetch the selected Gutenberg book."""
        hit = self.hit(i)
        if hit and hit["entry"]:
            codes = self.library.codes()
            self.library.task(
                "Downloading the book…",
                Work(catalog.edition, hit["entry"], codes[i], codes[1 - i]),
                done,
            )

    def use(self, i: int) -> None:
        """Take the selected book into the new bilingual book."""
        hit = self.hit(i)
        if hit and not hit["entry"]:
            QDesktopServices.openUrl(QUrl(hit["url"]))
            return

        def done(book: Book) -> None:
            self.library.create.use(book, "from Project Gutenberg")

        self.download(i, done)

    def keep(self, i: int) -> None:
        """Add the selected book to the shelf."""
        self.download(i, self.library.save)
