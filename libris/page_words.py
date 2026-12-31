"""Page that manages dictionaries and synonyms for word lookup."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtWidgets import QFileDialog, QMessageBox, QVBoxLayout, QWidget

from . import catalog, jobs, reader
from .jobs import Work
from .models import LANGUAGES
from .widgets import button, card, note, row

if TYPE_CHECKING:
    from .library import Library

THESAURUS = "https://raw.githubusercontent.com/LibreOffice/dictionaries/master/en/th_en_US_v2.dat"


class WordsPage(QWidget):
    """One line per word list, each with its state and actions."""

    def __init__(self, library: Library) -> None:
        super().__init__()
        self.library = library
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 14, 0, 0)
        layout.setSpacing(14)
        layout.addWidget(
            note(
                "Tap a word while reading to see its meaning. These word lists work"
                " offline once installed."
            )
        )
        self.lines = []
        for i in range(4):
            box, content = card("")
            state = note()
            get = button("Download", lambda i=i: self.download(i))
            load = button("Load file…", lambda i=i: self.load(i), "mode")
            remove = button("Remove", lambda i=i: self.remove(i), "mode")
            row(content, state, get, load, remove).setStretch(0, 1)
            layout.addWidget(box)
            self.lines.append((content.itemAt(0).widget(), state, get, load, remove))
        layout.addWidget(
            note(
                "Dictionaries come from FreeDict, which does not cover every pair."
                " Load file accepts FreeDict archives, MyThes .dat and JSON lists."
            )
        )
        layout.addStretch(1)

    def key(self, i: int) -> str:
        """Return the shelf key of a line."""
        a, b = self.library.codes()
        return (f"{a}-{b}", f"{b}-{a}", f"synonyms-{a}", f"synonyms-{b}")[i]

    def reload(self) -> None:
        """Show which word lists are installed for the two languages."""
        a, b = (LANGUAGES[x][0].upper() for x in self.library.codes())
        titles = (f"{a} → {b}", f"{b} → {a}", f"{a} SYNONYMS", f"{b} SYNONYMS")
        for i, (title, state, get, _, remove) in enumerate(self.lines):
            key = self.key(i)
            count = self.library.installed.get(key, 0)
            title.setText(titles[i])
            state.setText(f"{count:,} words installed" if count else "Not installed")
            get.setVisible(not count and (i < 2 or key == "synonyms-en"))
            remove.setVisible(bool(count))

    def download(self, i: int) -> None:
        """Fetch a FreeDict dictionary or the English thesaurus."""
        key = self.key(i)
        if i < 2:
            self.install(key, Work(catalog.freedict, *key.split("-")))
        else:
            self.install(
                key, Work(catalog.download, THESAURUS, catalog.CACHE / "en.dat")
            )

    def load(self, i: int) -> None:
        """Read a word list from a file."""
        path = QFileDialog.getOpenFileName(
            self,
            "Load word list",
            "",
            "Word lists (*.json *.dat *.tar.xz *.tar.gz *.tar.bz2)",
        )[0]
        if path:
            self.install(self.key(i), Work(Path, path))

    def install(self, key: str, fetch: Work) -> None:
        """Load a word list and add it to the shelf."""

        def done(words: dict[str, list[str]]) -> None:
            if not words:
                raise ValueError("No readable entries.")
            reader.publish(reader.LIBRARY, dictionaries={key: words})
            self.library.reload()
            self.library.status.setText(f"Installed {len(words):,} words.")

        self.library.task("Loading word list…", Work(jobs.words, fetch), done)

    def remove(self, i: int) -> None:
        """Remove a word list after asking."""
        if (
            QMessageBox.question(self, "Remove word list", "Remove this word list?")
            == QMessageBox.StandardButton.Yes
        ):
            reader.publish(reader.LIBRARY, dictionaries={self.key(i): {}})
            self.library.reload()
