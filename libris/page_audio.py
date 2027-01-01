"""Page that adds recordings or generated speech to a book."""

from __future__ import annotations

import copy
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from . import catalog, jobs, narrators, reader
from .jobs import Work
from .live import VOICES
from .models import LANGUAGES
from .published import author_name
from .typedefs import Book
from .widgets import Mapping, button, card, choice, form, note, results, row

if TYPE_CHECKING:
    from .library import Library


class AudioPage(QWidget):
    """Choose a book and language, then a recording or a synthetic voice."""

    def __init__(self, library: Library) -> None:
        super().__init__()
        self.library = library
        self.found: list[dict[str, Any]] = []
        self.hits: list[dict[str, Any]] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 14, 0, 0)
        layout.setSpacing(14)
        fields = form(layout)
        self.side, self.scope = choice(), choice()
        fields.addWidget(note("Book"), 0, 0)
        fields.addWidget(library.shelf, 0, 1, 1, 3)
        fields.addWidget(note("Read in"), 1, 0)
        fields.addWidget(self.side, 1, 1)
        fields.addWidget(note("Chapters"), 1, 2)
        fields.addWidget(self.scope, 1, 3)
        fields.setColumnStretch(3, 1)
        columns = row(layout)
        columns.setSpacing(16)
        layout.setStretch(1, 1)

        box, recorded = card("USE A RECORDING")
        columns.addWidget(box, 1)
        recorded.addWidget(note("Free audiobooks from LibriVox, read by volunteers."))
        self.term = QLineEdit()
        self.term.setPlaceholderText("Author or title")
        self.term.returnPressed.connect(self.search)
        row(recorded, self.term, button("Search", self.search)).setStretch(0, 1)
        self.recordings = results()
        self.recordings.currentRowChanged.connect(self.selected)
        recorded.addWidget(self.recordings, 1)
        self.attach = button("Download and add", self.record)
        self.page = button("Web page", self.detail, "mode")
        row(recorded, self.attach, self.page).setStretch(0, 1)
        files = button("From files…", self.manifest, "mode")
        files.setToolTip("Add chapters that Book2Speech has already recorded")
        timing = button("Word timing", self.align_audio, "mode")
        timing.setToolTip("Find out when each word is spoken, to highlight it")
        row(recorded, files, timing)

        box, spoken = card("GENERATE SPEECH")
        columns.addWidget(box, 1)
        spoken.addWidget(
            note("A synthetic voice on this computer. A whole book can take hours.")
        )
        fields = form(spoken)
        self.engine = choice()
        self.engine.addItem("Kokoro · highlights words", "timed")
        self.engine.addItem("Kokoro", "kokoro")
        self.engine.addItem("OmniVoice", "omnivoice")
        self.engine.addItem("Zonos3 Mini", "zonos")
        self.engine.addItem("Higgs TTS 3", "higgs")
        self.voice = choice()
        self.voice.setEditable(True)
        self.voice.lineEdit().setPlaceholderText("Default")
        self.program = QLineEdit(library.host.settings.value("speechPath", ""))
        self.program.setPlaceholderText("Found automatically")
        self.program.setToolTip("The book2speech command")
        for i, (name, widget) in enumerate(
            (
                ("Engine", self.engine),
                ("Voice", self.voice),
                ("Book2Speech", self.program),
            )
        ):
            fields.addWidget(note(name), i, 0)
            fields.addWidget(widget, i, 1)
        fields.addWidget(button("…", self.program_path, "mode"), 2, 2)
        spoken.addStretch(1)
        spoken.addWidget(button("Generate audiobook", self.generate))
        self.side.currentIndexChanged.connect(self.default_voice)
        self.side.currentIndexChanged.connect(self.show_found)
        self.engine.currentIndexChanged.connect(self.list_voices)

    def reload(self) -> None:
        """Show the languages and chapters of the active book."""
        self.found = []
        self.side.clear()
        self.scope.clear()
        book = self.library.book()
        if not book:
            return
        self.scope.addItem("All without audio", "missing")
        self.scope.addItem("Entire book", "all")
        for i, c in enumerate(book["chapters"]):
            self.scope.addItem(f"{i + 1} · {c['title']}", i)
        for lang in book["langs"]:
            count = sum(lang in c["audio"] for c in book["chapters"])
            name = LANGUAGES.get(lang.split("-")[0], (lang.upper(),))[0]
            self.side.addItem(f"{name} · {count}/{len(book['chapters'])}", lang)
        author = author_name(book.get("author", "")).split()
        # LibriVox searches surnames, which catalogues put first.
        surname = author[0 if "," in book.get("author", "") else -1] if author else ""
        self.term.setText(surname or book["title"].split(" / ")[0])
        self.show_found()

    def search(self) -> None:
        """Look for recordings on LibriVox."""
        term = self.term.text().strip()
        if term:
            self.library.task(
                "Searching LibriVox…", Work(jobs.recordings, term), self.show_results
            )

    def show_results(self, found: list[dict[str, Any]]) -> None:
        """Keep the search results and list those in the chosen language."""
        self.found = found
        self.show_found()
        if not self.hits:
            others = f" {len(found)} in other languages." if found else ""
            self.library.status.setText(
                f"No recordings in this language.{others} Try the author's surname,"
                " or generate speech."
            )
        else:
            self.library.status.setText(
                "Recordings of the same text are listed first. Check the title before"
                " downloading."
            )

    def show_found(self) -> None:
        """List recordings in the chosen language, best match first."""
        self.recordings.clear()
        book, lang = self.library.book(), self.side.currentData()
        self.hits = []
        if book and lang:
            name = LANGUAGES.get(lang.split("-")[0], ("",))[0].casefold()
            self.hits = [x for x in self.found if x["language"].casefold() == name]

            def rank(item: dict[str, Any]) -> tuple[float, bool]:
                match = catalog.recording_score(
                    item, book["title"], str(book.get("gutenberg", ""))
                )
                return match, str(item.get("num_sections")) == str(
                    len(book["chapters"])
                )

            self.hits.sort(key=rank, reverse=True)
        self.recordings.addItems(
            [
                f"{x['title']}\n{x['num_sections']} tracks · {x['totaltime']}"
                for x in self.hits
            ]
        )
        self.recordings.setCurrentRow(0 if self.hits else -1)
        self.selected()

    def selected(self) -> None:
        """Enable the recording buttons if one is selected."""
        chosen = self.recordings.currentRow() >= 0
        self.attach.setEnabled(chosen)
        self.page.setEnabled(chosen)

    def detail(self) -> None:
        """Open the page of the selected recording."""
        item = self.hits[self.recordings.currentRow()]
        url = QUrl(item.get("url_librivox") or "")
        if url.host() != "librivox.org" or url.scheme() != "https":
            url = QUrl(f"https://librivox.org/rss/{int(item['id'])}")
        QDesktopServices.openUrl(url)

    def record(self) -> None:
        """Download the selected recording and attach it to the book."""
        if not self.library.need() or self.recordings.currentRow() < 0:
            return
        book = copy.deepcopy(self.library.book())
        lang = self.side.currentData()
        item = self.hits[self.recordings.currentRow()]

        def review(tracks: Sequence[tuple[str | None, str]]) -> None:
            dialog = Mapping(
                self, book["chapters"], tracks, "Download", ("Book", "Recording")
            )
            if dialog.exec() and self.replace_audio(lang):
                self.library.task(
                    "Downloading the recording…",
                    Work(
                        catalog.attach_recording,
                        book,
                        lang,
                        dialog.mapping,
                        report=True,
                    ),
                    self.library.save,
                )

        self.library.task(
            "Loading track list…", Work(catalog.tracks, item["id"]), review
        )

    def narrate_new(self, lang: str) -> None:
        """Generate speech for a book that has just been created."""
        self.side.setCurrentIndex(max(0, self.side.findData(lang)))
        self.scope.setCurrentIndex(self.scope.findData("missing"))
        self.generate()

    def program_path(self) -> None:
        """Choose the Book2Speech command."""
        path = QFileDialog.getOpenFileName(self, "Book2Speech CLI")[0]
        if path:
            self.program.setText(path)

    def replace_audio(self, lang: str) -> bool:
        """Ask before replacing existing audio links."""
        return (
            not any(lang in c["audio"] for c in self.library.book()["chapters"])
            or QMessageBox.question(
                self,
                "Existing narration",
                "Replace the selected audio links? The recording files stay on disk.",
            )
            == QMessageBox.StandardButton.Yes
        )

    def manifest(self) -> None:
        """Attach recordings listed in a Book2Speech manifest."""
        if not self.library.need():
            return
        lang = self.side.currentData()
        path = QFileDialog.getOpenFileName(
            self, "Book2Speech manifest", "", "Manifest (*.json)"
        )[0]
        if path and self.replace_audio(lang):
            book = copy.deepcopy(self.library.book())

            def load(p: Callable[[str], None]) -> Book:
                reader.attach(book, Path(path), lang)
                return book

            self.library.task("Attaching audio…", load, self.library.save)

    def default_voice(self) -> None:
        """Select the best narration engine for the language."""
        lang = self.side.currentData()
        engine = "timed" if lang in VOICES else "omnivoice"
        self.engine.setCurrentIndex(self.engine.findData(engine))
        self.list_voices()

    def list_voices(self) -> None:
        """Offer the Kokoro voices for the language, or the saved narrators."""
        self.voice.clear()
        if self.engine.currentData() in catalog.ENGINES:
            self.voice.addItems(["@" + name for name in narrators.saved()])
        else:
            self.voice.addItems(list(VOICES.get(self.side.currentData(), ())))
        self.voice.setCurrentIndex(-1)
        self.voice.clearEditText()

    def chapter_indices(self, lang: str, align: bool = False) -> list[int]:
        """Return the chapters to narrate, or to align if ``align`` is set."""
        scope = self.scope.currentData()
        result = []
        for i, c in enumerate(self.library.book()["chapters"]):
            recorded = lang in c["audio"]
            if align and not recorded:
                continue
            if scope == "missing":
                if (align and c.get("timings", {}).get(lang)) or (
                    not align and recorded
                ):
                    continue
            elif scope != "all" and scope != i:
                continue
            result.append(i)
        if not result:
            self.library.status.setText(
                "No eligible chapters. Check the language, recording and chapter selection."
            )
        return result

    def align_audio(self) -> None:
        """Add word times to existing recordings."""
        from .align import align

        if not self.library.need():
            return
        lang = self.side.currentData()
        indices = self.chapter_indices(lang, True)
        if indices:
            book = copy.deepcopy(self.library.book())
            self.library.task(
                "Preparing Whisper word alignment…",
                Work(align, book, lang, indices, report=True),
                self.library.save,
            )

    def generate(self) -> None:
        """Narrate the selected chapters."""
        if not self.library.need():
            return
        lang = self.side.currentData()
        indices = self.chapter_indices(lang)
        if not indices or (
            self.scope.currentData() != "missing" and not self.replace_audio(lang)
        ):
            return
        program = self.program.text().strip()
        self.library.host.settings.setValue("speechPath", program)
        engine = self.engine.currentData()
        voice = self.voice.currentText().strip()
        book = copy.deepcopy(self.library.book())

        def completed(book: Book) -> None:
            self.library.save(book)
            self.side.setCurrentIndex(self.side.findData(lang))

        self.library.task(
            "Starting Book2Speech…",
            Work(
                jobs.narrate, book, lang, program, engine, voice, indices, report=True
            ),
            completed,
        )
