"""Page that manages dictionaries and synonyms for word lookup."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtWidgets import (
    QFileDialog,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from . import catalog, jobs, reader
from .jobs import Work
from .models import LANGUAGES
from .widgets import button, card, choice, form, note, results, row

if TYPE_CHECKING:
    from .library import Library

THESAURUS = "https://raw.githubusercontent.com/LibreOffice/dictionaries/master/en/th_en_US_v2.dat"


def list_name(key: str) -> str:
    """Describe a word list, such as "English → Hungarian"."""
    a, b = (LANGUAGES.get(x, (x.upper(),))[0] for x in key.split("-", 1))
    return f"{b} synonyms" if key.startswith("synonyms-") else f"{a} → {b}"


class WordsPage(QWidget):
    """Choose the language of word meanings and install word lists."""

    def __init__(self, library: Library) -> None:
        super().__init__()
        self.library = library
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 14, 0, 0)
        layout.setSpacing(14)
        layout.addWidget(
            note(
                "Tap a word while reading to see its meaning. This works offline for"
                " any language with an installed dictionary."
            )
        )
        names = sorted((name, code) for code, (name, _) in LANGUAGES.items())
        fields = form(layout)
        self.meaning = choice()
        self.meaning.addItem("The other language of the book", "")
        for name, code in names:
            self.meaning.addItem(name, code)
        self.meaning.currentIndexChanged.connect(self.choose)
        fields.addWidget(note("Show meanings in"), 0, 0)
        fields.addWidget(self.meaning, 0, 1)

        columns = row(layout)
        columns.setSpacing(16)
        layout.setStretch(2, 1)
        box, content = card("INSTALLED")
        columns.addWidget(box, 1)
        self.lists = results()
        content.addWidget(self.lists, 1)
        self.delete = button("Remove", self.remove, "mode")
        self.lists.currentRowChanged.connect(lambda i: self.delete.setEnabled(i >= 0))
        content.addWidget(self.delete)

        box, content = card("ADD A DICTIONARY")
        columns.addWidget(box, 1)
        fields = form(content)
        self.source, self.target = choice(), choice()
        self.target.addItem("Synonyms", "synonyms")
        for i, (name, combo) in enumerate((("From", self.source), ("To", self.target))):
            for title, code in names:
                combo.addItem(title, code)
            fields.addWidget(note(name), i, 0)
            fields.addWidget(combo, i, 1)
            combo.currentIndexChanged.connect(self.refresh)
        self.hint = note()
        content.addWidget(self.hint)
        content.addStretch(1)
        self.get = button("Download", self.download)
        content.addWidget(self.get)
        self.file = button("Load file…", self.load, "mode")
        content.addWidget(self.file)
        self.languages: list[str] = []

    def reload(self) -> None:
        """Show the installed lists and follow the languages of the library."""
        self.meaning.blockSignals(True)
        self.meaning.setCurrentIndex(
            max(0, self.meaning.findData(self.library.meaning))
        )
        self.meaning.blockSignals(False)
        self.lists.clear()
        for key, count in sorted(
            self.library.installed.items(), key=lambda x: list_name(x[0])
        ):
            item = QListWidgetItem(f"{list_name(key)}\n{count:,} words")
            item.setData(256, key)
            self.lists.addItem(item)
        self.lists.setCurrentRow(0 if self.library.installed else -1)
        self.delete.setEnabled(bool(self.library.installed))
        codes = self.library.codes()
        if codes != self.languages:
            self.languages = codes
            self.source.setCurrentIndex(self.source.findData(codes[0]))
            self.target.setCurrentIndex(self.target.findData(codes[1]))
        self.refresh()

    def key(self) -> str:
        """Return the shelf key of the list to add."""
        source, target = self.source.currentData(), self.target.currentData()
        return f"synonyms-{source}" if target == "synonyms" else f"{source}-{target}"

    def refresh(self) -> None:
        """Explain what can be added for the chosen languages."""
        key, source = self.key(), self.source.currentData()
        synonyms = key.startswith("synonyms-")
        different = source != self.target.currentData()
        self.get.setEnabled(source == "en" if synonyms else different)
        self.file.setEnabled(different)
        replace = key in self.library.installed
        self.get.setText("Download again" if replace else "Download")
        if synonyms:
            text = "Synonyms from LibreOffice, for English only."
        else:
            text = (
                "Both directions from Wiktionary and FreeDict. Words that neither"
                " lists are guessed through another language and marked ≈."
            )
        self.hint.setText(
            text + " A file can be a FreeDict archive, a MyThes .dat or a JSON list."
        )

    def choose(self) -> None:
        """Save the language of word meanings."""
        self.library.meaning = self.meaning.currentData()
        reader.set_meaning(reader.LIBRARY, self.library.meaning)
        self.library.status.setText("Open a book again to see the change.")

    def download(self) -> None:
        """Build both directions of a dictionary or fetch the English thesaurus."""
        key = self.key()
        if key.startswith("synonyms-"):
            fetch = Work(catalog.download, THESAURUS, catalog.CACHE / "en.dat")
            self.install(Work(jobs.words, fetch), lambda words: {key: words})
        else:
            job = Work(jobs.dictionaries, *key.split("-"), report=True)
            self.install(job, lambda lists: lists)

    def load(self) -> None:
        """Read a word list from a file."""
        key = self.key()
        path = QFileDialog.getOpenFileName(
            self,
            f"Load a word list for {list_name(key)}",
            "",
            "Word lists (*.json *.dat *.tar.xz *.tar.gz *.tar.bz2)",
        )[0]
        if path:
            if key.startswith("synonyms-"):
                fetch = Work(jobs.words, Work(Path, path))
                self.install(fetch, lambda words: {key: words})
            else:
                job = Work(
                    jobs.dictionary_file, *key.split("-"), Path(path), report=True
                )
                self.install(job, lambda lists: lists)

    def install(
        self, job: Work, lists: Callable[[Any], dict[str, dict[str, list[str]]]]
    ) -> None:
        """Load word lists and add them to the shelf."""

        def done(result: Any) -> None:
            found = {key: words for key, words in lists(result).items() if words}
            if not found:
                raise ValueError("No readable entries.")
            reader.publish(reader.LIBRARY, dictionaries=found)
            self.library.reload()
            self.library.status.setText(
                "Installed "
                + ", ".join(f"{list_name(k)} ({len(v):,})" for k, v in found.items())
                + "."
            )

        self.library.task("Loading word list…", job, done)

    def remove(self) -> None:
        """Remove the selected word list after asking."""
        item = self.lists.currentItem()
        if not item:
            return
        key = item.data(256)
        if (
            QMessageBox.question(self, "Remove word list", f"Remove {list_name(key)}?")
            == QMessageBox.StandardButton.Yes
        ):
            reader.publish(reader.LIBRARY, dictionaries={key: {}})
            self.library.reload()
