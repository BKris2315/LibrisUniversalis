"""Page that lists the books on the shelf."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHeaderView,
    QMessageBox,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import reader
from .gui import label
from .widgets import button, note, row

if TYPE_CHECKING:
    from .library import Library


class BooksPage(QWidget):
    """The shelf, with the actions for the selected book below it."""

    def __init__(self, library: Library) -> None:
        super().__init__()
        self.library = library
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 14, 0, 0)
        layout.setSpacing(12)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.list = QTreeWidget()
        self.list.setHeaderLabels(["Title", "Languages", "Chapters", "Audio"])
        self.list.setRootIsDecorated(False)
        self.list.setUniformRowHeights(True)
        self.list.setMinimumHeight(160)
        header = self.list.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.list.currentItemChanged.connect(self.pick)
        self.list.itemDoubleClicked.connect(lambda *_: library.read())
        self.stack.addWidget(self.list)
        welcome = QWidget()
        content = QVBoxLayout(welcome)
        content.addStretch(1)
        title = label("YOUR SHELF IS EMPTY", "caption")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content.addWidget(title)
        text = note("Make a bilingual book, or look for a free one online.")
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        content.addWidget(text)
        row(
            content,
            None,
            button("New bilingual book", lambda: library.show_page(library.create)),
            button("Find books", lambda: library.show_page(library.find)),
            None,
        )
        content.addStretch(1)
        self.stack.addWidget(welcome)
        self.actions = QWidget()
        actions = QVBoxLayout(self.actions)
        actions.setContentsMargins(0, 0, 0, 0)
        self.export = button("Export as file", library.export_book)
        self.extend = button("Make bilingual", self.make_bilingual)
        row(
            actions,
            button("READ", library.read, "primary"),
            self.export,
            self.extend,
            button("Add audio", lambda: library.show_page(library.audio)),
            None,
            button("Remove", self.remove, "mode"),
        )
        layout.addWidget(self.actions)
        self.transfer = button(
            "Copy all to another device…", library.export_shelf, "mode"
        )
        row(
            layout,
            note("Export as file saves one bilingual book as EPUB, PDF, Word…"),
            self.transfer,
        ).setStretch(0, 1)

    def reload(self) -> None:
        """List the shelf, newest book first."""
        self.list.blockSignals(True)
        self.list.clear()
        for key, book in reversed(self.library.books.items()):
            chapters = book["chapters"]
            recorded = [
                lang.upper()
                for lang in book["langs"]
                if any(lang in c["audio"] for c in chapters)
            ]
            if any(len(r) > 3 for c in chapters for r in c["rows"][:1]):
                recorded = recorded or [book["langs"][0].upper()]
            author = book.get("author", "")
            item = QTreeWidgetItem(
                [
                    book["title"] + (f" — {author}" if author else ""),
                    " + ".join(book["langs"]).upper(),
                    str(len(chapters)),
                    ", ".join(recorded) or "–",
                ]
            )
            item.setData(0, Qt.ItemDataRole.UserRole, key)
            item.setToolTip(0, item.text(0))
            self.list.addTopLevelItem(item)
        self.list.blockSignals(False)
        empty = not self.library.books
        self.stack.setCurrentIndex(int(empty))
        self.actions.setVisible(not empty)
        self.transfer.setEnabled(not empty)

    def pick(self, item: QTreeWidgetItem | None) -> None:
        """Make the selected book the active one."""
        if item:
            key = item.data(0, Qt.ItemDataRole.UserRole)
            self.library.shelf.setCurrentIndex(self.library.shelf.findData(key))

    def selected(self) -> None:
        """Highlight the active book and offer what it allows."""
        key = self.library.shelf.currentData()
        for i in range(self.list.topLevelItemCount()):
            item = self.list.topLevelItem(i)
            if item and item.data(0, Qt.ItemDataRole.UserRole) == key:
                self.list.setCurrentItem(item)
        book = self.library.book()
        bilingual = bool(book and len(book["langs"]) == 2)
        self.export.setVisible(bilingual)
        self.extend.setVisible(not bilingual)

    def make_bilingual(self) -> None:
        """Start a new bilingual book from the selected one."""
        book = self.library.book()
        if book:
            self.library.create.use(
                book, "from my books", self.library.shelf.currentData()
            )

    def remove(self) -> None:
        """Take the selected book off the shelf after asking."""
        book = self.library.book()
        if (
            book
            and QMessageBox.question(
                self,
                "Remove book",
                f"Remove “{book['title']}” from your books?\n\n"
                "The original file and any recordings stay on disk.",
            )
            == QMessageBox.StandardButton.Yes
        ):
            reader.remove(reader.LIBRARY, self.library.shelf.currentData())
            self.library.reload()
            self.library.status.setText(f"Removed {book['title']}.")
