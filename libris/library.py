"""Desktop library and catalogue browser."""

import copy
import json
import re
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import catalog, reader
from .books import INPUTS, metadata
from .gui import label, menu
from .models import LANGUAGES, external


def button(name, action):
    b = QPushButton(name)
    b.setAutoDefault(False)
    b.clicked.connect(lambda: action())
    return b


def row(parent, *widgets):
    layout = QHBoxLayout()
    parent.addLayout(layout)
    for widget in widgets:
        layout.addWidget(widget)
    return layout


def choice():
    combo = QComboBox()
    combo.setMinimumContentsLength(12)
    combo.setSizeAdjustPolicy(
        QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
    )
    return combo


class Task(QThread):
    message = Signal(str)

    def __init__(self, parent, job):
        super().__init__(parent)
        self.job = job
        self.error = None

    def progress(self, text):
        if self.isInterruptionRequested():
            raise InterruptedError("Cancelled")
        self.message.emit(text)

    def run(self):
        try:
            self.result = self.job(self.progress)
            self.progress("Done")
        except Exception as e:
            self.error = str(e) or type(e).__name__


class Mapping(QDialog):
    def __init__(self, parent, left, right, action):
        super().__init__(parent)
        self.setObjectName("window")
        self.setWindowTitle("Check chapter order")
        self.setStyleSheet(parent.styleSheet())
        self.resize(820, 520)
        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Only the selected chapters will be used. Check both starts and the last match."
            )
        )
        self.left, self.right, self.count = QSpinBox(), QSpinBox(), QSpinBox()
        row(
            layout,
            label("BOOK START"),
            self.left,
            label("MATCH START"),
            self.right,
            label("COUNT"),
            self.count,
        )
        preview = QTextEdit()
        preview.setReadOnly(True)
        layout.addWidget(preview)
        if isinstance(right[0], dict):
            from .matching import paths

            self.semantic = QCheckBox(
                "Compare meaning with multilingual MiniLM · 122 MiB on first use"
            )
            self.semantic.setChecked(all(p.is_file() for p in paths()))
            layout.addWidget(self.semantic)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        controls.addButton(action, QDialogButtonBox.ButtonRole.AcceptRole)
        controls.accepted.connect(self.accept)
        controls.rejected.connect(self.reject)
        layout.addWidget(controls)
        self.left.setRange(1, len(left))
        self.right.setRange(1, len(right))
        self.count.setRange(1, min(len(left), len(right)))
        if isinstance(right[0], dict):

            def prologue(chapters):
                return next(
                    (
                        i
                        for i, c in enumerate(chapters, 1)
                        if re.search(
                            r"\b(prologue|eloszo|prologo|prolog)\b",
                            catalog.fold(c["title"]),
                        )
                    ),
                    None,
                )

            starts = prologue(left), prologue(right)
            if all(starts):
                self.left.setValue(starts[0])
                self.right.setValue(starts[1])
        self.count.setValue(self.count.maximum())

        def refresh():
            i, j = self.left.value() - 1, self.right.value() - 1
            self.count.setMaximum(min(len(left) - i, len(right) - j))
            self.mapping = [(i + n, right[j + n]) for n in range(self.count.value())]
            preview.setPlainText(
                "\n\n".join(
                    f"{i + n + 1}. {left[i + n]['title']}\n   ↳ {j + n + 1}. {x['title'] if isinstance(x, dict) else x[0]}"
                    for n, (_, x) in enumerate(self.mapping)
                )
            )

        for spin in (self.left, self.right, self.count):
            spin.valueChanged.connect(refresh)
        refresh()


class Library(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.host = parent
        self.setWindowTitle("Libris Universalis · Library")
        self.setObjectName("window")
        self.resize(980, 740)
        self.setStyleSheet(
            parent.styleSheet()
            + """
        QTabWidget::pane {border:1px solid #888888;padding:12px}
        QListWidget {border:1px solid #808080;border-radius:6px;outline:0}
        QListWidget::item {padding:6px}
        QListWidget::item:selected {background:#176e6c;color:white}
        QTabBar::tab {padding:12px 18px;font-weight:bold}
        QTabBar::tab:selected {border-bottom:3px solid #27bcb3}
        """
        )
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(14)
        self.controls = QWidget()
        root.addWidget(self.controls)
        layout = QVBoxLayout(self.controls)
        layout.setSpacing(12)
        self.worker = None
        self.catalogue = []
        self.reference = ("", "")
        self.pages = [0, 0]
        self.results = [[], []]
        self.audio = [[], []]
        languages = {k: v[0] for k, v in LANGUAGES.items()}
        self.lang = [
            menu(languages, x.currentData()) for x in (parent.source, parent.target)
        ]
        row(
            layout,
            label("LIBRARY", "title"),
            label("SOURCE"),
            self.lang[0],
            label("TARGET"),
            self.lang[1],
            button("Add local file", self.local),
        )
        self.shelf = choice()
        row(
            layout,
            label("ACTIVE BOOK"),
            self.shelf,
            button("Read", self.read),
            button("Export shelf", self.export_shelf),
        ).setStretch(1, 1)
        self.summary = label("", "hint")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        books = self.tab("Gutenberg")
        self.query = QLineEdit()
        self.query.setPlaceholderText(
            "Title, author or Gutenberg number · blank lists all"
        )
        self.query.returnPressed.connect(self.search)
        row(
            books,
            self.query,
            button("Search", self.search),
            button("Find for active book", self.use_title),
            button("Refresh", lambda: self.search(True)),
        )
        self.editions = []
        self.captions = []
        for i in range(2):
            box = QListWidget()
            box.setMinimumHeight(80)
            box.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            caption = label("")
            self.editions.append(box)
            self.captions.append(caption)
            row(
                books,
                caption,
                button("‹", lambda i=i: self.page(i, -1)),
                button("›", lambda i=i: self.page(i, 1)),
                button("Add edition", lambda i=i: self.add(i)),
                button("Find related", lambda i=i: self.related(i)),
            ).setStretch(0, 1)
            books.addWidget(box)
        books.addWidget(
            label(
                "Find related searches both languages by author and checks LibriVox.",
                "hint",
            )
        )

        audio = self.tab("LibriVox")
        self.term = QLineEdit()
        self.term.setPlaceholderText("Surname or title")
        self.by = menu({"author": "Author", "title": "Title"})
        self.term.returnPressed.connect(self.find_audio)
        row(
            audio,
            self.by,
            self.term,
            button("Find recordings", self.find_audio),
            button("Use active book", self.active_audio),
        )
        self.recordings = []
        self.labels = []
        for i in range(2):
            box = QListWidget()
            box.setMinimumHeight(80)
            box.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            caption = label("")
            self.recordings.append(box)
            self.labels.append(caption)
            row(
                audio,
                caption,
                button("LibriVox page", lambda i=i: self.detail(i)),
                button("Match and download", lambda i=i: self.record(i)),
            ).setStretch(0, 1)
            audio.addWidget(box)
        audio.addWidget(
            label(
                "Select an active book containing the recording language. Review chapters before download.",
                "hint",
            )
        )

        create = self.tab("Pair and create")
        self.other = choice()
        create.addWidget(
            label("PAIR THE ACTIVE BOOK WITH ANOTHER EDITION ON YOUR SHELF")
        )
        row(create, self.other, button("Pair chapters", self.combine)).setStretch(0, 1)
        self.destination = menu(languages, self.lang[1].currentData())
        row(
            create,
            label("TRANSLATE INTO"),
            self.destination,
            button("Translate book", self.translate),
            button("Translate + narrate", lambda: self.translate(True)),
        )
        create.addWidget(
            label(
                "Uses the main window’s model and device · "
                + parent.model.currentText(),
                "hint",
            )
        )
        self.side = choice()
        self.engine = menu(
            {"timed": "Kokoro · timed EN", "kokoro": "Kokoro", "omnivoice": "OmniVoice"}
        )
        self.side.currentIndexChanged.connect(self.default_voice)
        self.scope = choice()
        self.voice = QLineEdit()
        self.voice.setPlaceholderText("Voice ID or OmniVoice style (optional)")
        self.program = QLineEdit(parent.settings.value("speechPath", ""))
        self.program.setPlaceholderText("Book2Speech CLI · default searches PATH")
        create.addWidget(label("AUDIOBOOK FOR THE ACTIVE BOOK"))
        row(create, self.side, self.engine, self.voice)
        row(create, self.program, button("Browse", self.program_path))
        row(
            create,
            label("CHAPTERS"),
            self.scope,
            button("Align recording", self.align_audio),
        ).setStretch(1, 1)
        row(
            create,
            button("Attach manifest", self.manifest),
            button("Generate audiobook", self.generate),
        )
        create.addStretch()
        lookup = self.tab("Editions")
        self.edition_page = lookup.parentWidget()
        self.foreign_title = QLineEdit()
        self.foreign_title.setPlaceholderText("Published title in the other language")
        self.writer = QLineEdit()
        self.writer.setPlaceholderText("Author")
        self.foreign_lang = menu(languages, self.lang[1].currentData())
        lookup.addWidget(label("FIND A PUBLISHED EDITION FOR THE ACTIVE BOOK"))
        row(
            lookup,
            self.foreign_title,
            self.writer,
            self.foreign_lang,
            button("Find editions", self.find_editions),
        )
        self.foreign_title.returnPressed.connect(self.find_editions)
        self.hits = QListWidget()
        lookup.addWidget(self.hits)
        row(
            lookup,
            button("Open listing", self.open_listing),
            button("Download and pair", self.acquire),
            button("Pair local file", self.local_pair),
        )
        lookup.addWidget(
            label(
                "Loans open at the provider. Pair a DRM-free file or use Pair and create for machine translation.",
                "hint",
            )
        )
        words = self.tab("Word tools")
        self.foreign_lang.currentIndexChanged.connect(self.hits.clear)
        self.foreign_title.textEdited.connect(self.hits.clear)
        self.writer.textEdited.connect(self.hits.clear)
        self.direction = choice()
        self.resources = QTextEdit()
        self.resources.setReadOnly(True)
        words.addWidget(
            label("DICTIONARY DIRECTION · THESAURUS USES THE FIRST LANGUAGE")
        )
        words.addWidget(self.direction)
        row(
            words,
            button("Download FreeDict", self.free),
            button("Load dictionary", lambda: self.import_words(False)),
            button("Load thesaurus", lambda: self.import_words(True)),
        )
        row(
            words,
            button("Download English thesaurus", self.english),
            button("Clear dictionary", lambda: self.clear_words(False)),
            button("Clear thesaurus", lambda: self.clear_words(True)),
        )
        words.addWidget(self.resources)
        words.addWidget(
            label(
                "Supports FreeDict source archives, MyThes .dat and JSON word lists. Reopen the reader after changes.",
                "hint",
            )
        )
        self.status = label("", "status")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.cancel = button("Stop", self.stop)
        self.cancel.hide()
        row(root, self.status, self.cancel).setStretch(0, 1)
        self.shelf.currentIndexChanged.connect(self.selected)
        for combo in self.lang:
            combo.currentIndexChanged.connect(self.languages)
        self.reload()
        self.languages()
        self.selected()
        self.status.setText(
            "Search Gutenberg or add a local book. Catalogue downloads start on request."
        )

    def tab(self, title):
        widget = QWidget()
        self.tabs.addTab(widget, title)
        layout = QVBoxLayout(widget)
        layout.setSpacing(12)
        return layout

    def busy(self):
        return self.worker is not None

    def reject(self):
        if self.busy():
            self.stop()
        else:
            super().reject()

    def stop(self):
        if self.worker:
            self.worker.requestInterruption()
            self.cancel.setEnabled(False)
            self.status.setText("Stopping after the current operation…")

    def task(self, message, job, done):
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

    def task_finished(self):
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

    def codes(self):
        return [v.currentData() for v in self.lang]

    def languages(self):
        a, b = self.codes()
        self.direction.clear()
        for x, y in [(a, b), (b, a)]:
            self.direction.addItem(
                f"{LANGUAGES[x][0]} → {LANGUAGES[y][0]}", x + "-" + y
            )
        self.destination.setCurrentIndex(self.destination.findData(b))
        self.foreign_lang.setCurrentIndex(self.foreign_lang.findData(b))
        self.results = [[], []]
        self.show_audio([])
        self.status.setText("Choose Search to list Gutenberg books in these languages.")
        for i in range(2):
            self.page(i, 0)

    def reload(self):
        file = reader.LIBRARY / "library.json"
        data = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
        self.books = data.get("books", {})
        self.installed = {key for key, v in data.get("words", {}).items() if v}
        self.resources.setPlainText(
            "\n".join(
                f"{k}    {len(v):,} entries"
                for k, v in data.get("words", {}).items()
                if v
            )
            or "No word lists installed"
        )
        self.shelf.clear()
        for key, b in self.books.items():
            self.shelf.addItem(
                " + ".join(b["langs"]).upper() + "  ·  " + b["title"], key
            )
        if self.books:
            self.shelf.setCurrentIndex(self.shelf.findData(data["current"]))
        self.selected()

    def book(self):
        return self.books.get(self.shelf.currentData())

    def selected(self):
        self.hits.clear()
        self.other.clear()
        self.side.clear()
        self.scope.clear()
        book = self.book()
        if not book:
            self.summary.setText("No books yet")
            return
        self.writer.setText(book.get("author", ""))
        self.foreign_title.setText(
            book.get("publishedTitle", book["title"].split(" · ")[0])
        )
        lang = (
            self.codes()[1] if book["langs"][0] == self.codes()[0] else self.codes()[0]
        )
        if book["langs"][0] != "en" and lang == book["langs"][0]:
            lang = "en"
        self.foreign_lang.setCurrentIndex(self.foreign_lang.findData(lang))
        n = len(book["chapters"])
        self.scope.addItem("All missing chapters", "missing")
        self.scope.addItem("Entire book", "all")
        for index, c in enumerate(book["chapters"]):
            self.scope.addItem(f"{index + 1} · {c['title']}", index)
        parts = [f"{n} chapters"]
        for lang in book["langs"]:
            self.side.addItem(lang.upper(), lang)
            count = sum(lang in c["audio"] for c in book["chapters"])
            parts.append(f"{lang.upper()} audio {count}/{n}")
        self.summary.setText("    ·    ".join(parts))
        self.summary.setToolTip(book.get("author", ""))
        for key, b in self.books.items():
            if len(b["langs"]) == 1 and b["langs"] != book["langs"]:
                self.other.addItem(b["langs"][0].upper() + " · " + b["title"], key)
        if len(book["langs"]) == 1:
            a, b = self.codes()
            self.destination.setCurrentIndex(
                self.destination.findData(a if book["langs"][0] == b else b)
            )

    def save(self, book):
        reader.publish(reader.LIBRARY, book)
        self.reload()
        self.status.setText("Saved to library · Choose Read to open the active book.")

    def need(self):
        if not self.book():
            self.status.setText("Add a book to the library first.")
        return bool(self.book())

    def export_shelf(self):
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
                lambda p: export(Path(path)),
                lambda value: self.status.setText(f"Saved {value}"),
            )

    def read(self):
        if self.need():
            book = self.book()

            def launch(index):
                from .live import reader_url

                if not QDesktopServices.openUrl(
                    QUrl(reader_url(index, program=self.program.text().strip()))
                ):
                    self.status.setText(str(index))

            self.task(
                "Opening reader…",
                lambda p: reader.publish(reader.LIBRARY, book),
                launch,
            )

    def local(self):
        path = QFileDialog.getOpenFileName(
            self,
            "Add local book",
            self.host.path.text(),
            "Books (*.html " + " ".join("*." + fmt for fmt in INPUTS) + ")",
        )[0]
        if not path:
            return
        a, b = self.codes()

        def load(progress):
            reader.LIBRARY.mkdir(parents=True, exist_ok=True)
            book = reader.load_book(Path(path), a, b, reader.LIBRARY)
            book["author"] = metadata(Path(path)).author
            return book

        def review(book):
            if not book["chapters"]:
                self.status.setText("No readable text. This PDF may need OCR.")
                return
            dialog = QDialog(self)
            dialog.setObjectName("window")
            dialog.setWindowTitle("Import and look up editions")
            layout = QVBoxLayout(dialog)
            stem = book["title"]
            author = book.get("author", "")
            if not author and " - " in stem:
                stem, author = stem.rsplit(" - ", 1)
                stem = re.sub(r"^.*?\s-\d+-\s+", "", stem)
            name = QLineEdit(stem)
            writer = QLineEdit(author)
            layout.addWidget(label("TITLE"))
            layout.addWidget(name)
            layout.addWidget(label("AUTHOR"))
            layout.addWidget(writer)
            alt = QLineEdit()
            alt.setPlaceholderText("Optional title in the other language")
            layout.addWidget(label("PUBLISHED TITLE IN TARGET LANGUAGE"))
            layout.addWidget(alt)
            check = QCheckBox("Search catalogues using author and title")
            check.setChecked(True)
            layout.addWidget(check)
            buttons = QDialogButtonBox(
                QDialogButtonBox.StandardButton.Ok
                | QDialogButtonBox.StandardButton.Cancel
            )
            buttons.accepted.connect(dialog.accept)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            if not dialog.exec():
                return
            book["title"] = name.text().strip() or book["title"]
            book["author"] = writer.text().strip()
            if alt.text().strip():
                book["publishedTitle"] = alt.text().strip()
            self.save(book)
            if check.isChecked():
                self.use_title()

        self.task("Reading local book…", load, review)

    def use_title(self):
        if not self.need():
            return
        book = self.book()
        title = book["title"].split(" · ")[0]
        self.query.setText(title)
        author = book.get("author", "").strip()

        def suggest():
            options = [x for group in self.results for x in group]
            original = next((x for x in options if x[0] == book.get("gutenberg")), None)
            if original:
                self.show_related(original)
            elif author:
                names = catalog.tokens(author.split(";")[0])
                for i, group in enumerate(self.results):
                    self.results[i] = [
                        x
                        for x in group
                        if names <= catalog.tokens(x[2])
                        or catalog.score(title, x[1]) >= 0.35
                    ]
                    self.page(i, 0)
                self.active_audio()
            elif options:
                match = max(options, key=lambda x: catalog.score(title, x[1]))
                self.show_related(match)
            else:
                self.active_audio()

        self.search(
            then=suggest, author=author.split(",")[0].split()[-1] if author else ""
        )

    def search(self, refresh=False, then=None, author=""):
        query = self.query.text().strip()

        def display(entries):
            self.catalogue = entries
            self.results = []
            for lang in self.codes():
                found = catalog.matches(entries, lang, "" if author else query, author)
                if then:
                    found.sort(key=lambda x: catalog.score(query, x[1]), reverse=True)
                self.results.append(found)
            for i in range(2):
                self.page(i, 0)
            self.status.setText(
                f"{len(entries):,} Gutenberg books indexed · Choose an edition or refine the search."
            )
            if then:
                then()

        if self.catalogue and not refresh:
            display(self.catalogue)
        else:
            self.task(
                "Loading Gutenberg catalogue…",
                lambda p: catalog.gutenberg(refresh),
                display,
            )

    def page(self, i, step):
        items = self.results[i]
        page = self.pages[i] = min(
            max(0, self.pages[i] + step if step else 0), max(0, (len(items) - 1) // 100)
        )
        combo = self.editions[i]
        combo.clear()
        for x in items[page * 100 : page * 100 + 100]:
            combo.addItem(f"#{x[0]} · {x[1]} — {x[2]}")
            item = combo.item(combo.count() - 1)
            item.setToolTip(item.text())
        combo.setCurrentRow(0)
        self.captions[i].setText(
            f"{self.lang[i].currentText()} · {len(items):,} books · page {page + 1}"
        )

    def add(self, i):
        if not self.editions[i].count():
            return
        x = self.results[i][self.pages[i] * 100 + self.editions[i].currentRow()]
        a, b = self.codes()
        self.task(
            "Downloading and reading EPUB…",
            lambda p: catalog.edition(x, [a, b][i], [b, a][i]),
            self.save,
        )

    def related(self, i):
        if not self.editions[i].count():
            return
        x = self.results[i][self.pages[i] * 100 + self.editions[i].currentRow()]
        self.show_related(x)

    def show_related(self, x):
        surname = x[2].split(",")[0].strip()
        if not surname:
            self.term.setText(x[1])
            self.by.setCurrentIndex(1)
            self.find_audio((x[1], x[0]))
            return
        self.results = [
            catalog.related(self.catalogue, lang, x) for lang in self.codes()
        ]
        for side in range(2):
            self.page(side, 0)
        self.query.setText(surname)
        self.term.setText(surname)
        self.by.setCurrentIndex(0)
        self.find_audio((x[1], x[0]))

    def active_audio(self):
        if not self.need():
            return
        book = self.book()
        author = book.get("author", "")
        self.by.setCurrentIndex(0 if author else 1)
        self.term.setText(
            author.split(",")[0].split()[-1] if author.strip() else book["title"]
        )
        self.find_audio((book["title"], book.get("gutenberg", "")))

    def find_audio(self, reference=None):
        self.reference = reference or ("", "")
        term = self.term.text().strip()
        if not term:
            return
        author = self.by.currentData() == "author"
        self.show_audio([])
        self.task(
            "Checking LibriVox…",
            lambda p: catalog.recordings(term, author),
            self.source_results if reference else self.show_audio,
        )

    def source_results(self, items):
        self.show_audio(items)
        if (
            self.book()
            and self.book().get("publishedTitle")
            and self.reference[0] == self.book()["title"]
        ):
            self.find_editions()
            return
        title, number = self.reference
        proposed = sum(
            catalog.recording_score(x, title, number) > 0
            for group in self.audio
            for x in group
        )
        other = self.results[1]
        if proposed:
            self.tabs.setCurrentIndex(1)
            self.status.setText(
                f"{proposed} suggested recordings · Review the language, edition and tracks before downloading."
            )
        elif other:
            self.tabs.setCurrentIndex(0)
            self.status.setText(
                "Check the editions below. No clear audio match. Use Pair and create for missing text or narration."
            )
        else:
            self.tabs.setCurrentIndex(2)
            self.status.setText(
                "No target edition or clear narration match found. Translate the book, then select the narration language."
            )

    def show_audio(self, items):
        for i, combo in enumerate(self.recordings):
            name = self.lang[i].currentText()
            self.audio[i] = [
                x for x in items if x["language"].casefold() == name.casefold()
            ]
            combo.clear()

            def rank(item):
                return catalog.recording_score(item, *self.reference)

            active = self.book()
            chapters = len(active["chapters"]) if active else 0
            self.audio[i].sort(
                key=lambda x: (rank(x), str(x.get("num_sections")) == str(chapters)),
                reverse=True,
            )
            for x in self.audio[i]:
                match = rank(x)
                hint = (
                    "Gutenberg link · "
                    if match == 2
                    else ("Similar title · " if match else "")
                )
                combo.addItem(
                    f"{hint}{x['title']} · {x['num_sections']} tracks · {x['totaltime']} · #{x['id']}"
                )
            combo.setCurrentRow(0)
            similar = sum(rank(x) > 0 for x in self.audio[i])
            suffix = f" · {similar} suggested" if self.reference[0] else ""
            self.labels[i].setText(f"{name} · {combo.count()} recordings{suffix}")
        self.tabs.setTabText(1, f"LibriVox ({sum(map(len, self.audio))})")
        self.status.setText(
            " · ".join(x.text() for x in self.labels)
            + (" · First 500 projects" if len(items) == 500 else "")
            + (
                " · Try the author’s surname or a different title."
                if not any(self.audio)
                else ""
            )
        )

    def detail(self, i):
        if self.audio[i]:
            item = self.audio[i][self.recordings[i].currentRow()]
            url = QUrl(item.get("url_librivox") or "")
            if url.host() != "librivox.org" or url.scheme() != "https":
                url = QUrl(f"https://librivox.org/rss/{int(item['id'])}")
            QDesktopServices.openUrl(url)

    def record(self, i):
        lang = self.codes()[i]
        if not self.need() or not self.audio[i]:
            return
        book = copy.deepcopy(self.book())
        if lang not in book["langs"]:
            self.status.setText("Choose an active book with text in " + lang.upper())
            return
        item = self.audio[i][self.recordings[i].currentRow()]

        def review(tracks):
            dialog = Mapping(self, book["chapters"], tracks, "Download and attach")
            if dialog.exec() and self.replace_audio(lang):
                self.task(
                    "Fetching audio…",
                    lambda p: catalog.attach_recording(book, lang, dialog.mapping, p),
                    self.save,
                )

        self.task("Loading chapter list…", lambda p: catalog.tracks(item["id"]), review)

    def find_editions(self):
        from .published import find

        title = self.foreign_title.text()
        author = self.writer.text()
        lang = self.foreign_lang.currentData()
        entries = self.catalogue
        self.hits.clear()

        def search(p):
            try:
                data = entries or catalog.gutenberg()
            except (OSError, ValueError) as exc:
                hits, warning = find(title, author, lang, [])
                return [], (hits, f"Gutenberg unavailable ({exc}). " + warning)
            return data, find(title, author, lang, data)

        def done(result):
            self.catalogue, (self.found, warning) = result
            for hit in self.found:
                self.hits.addItem(hit["label"] + "   ·   " + hit["name"])
            self.hits.setCurrentRow(0)
            self.status.setText(
                warning
                or (
                    f"{len(self.found)} results · Check the edition and access type."
                    if self.found
                    else "No edition found. Import a local file or choose Pair and create."
                )
            )
            self.tabs.setCurrentWidget(self.edition_page)

        self.task("Looking up published editions…", search, done)

    def open_listing(self):
        if self.hits.currentRow() >= 0:
            QDesktopServices.openUrl(QUrl(self.found[self.hits.currentRow()]["url"]))

    def pair_base(self):
        active = self.book()
        if not active:
            return None
        if len(active["langs"]) == 1:
            return active
        # A previous machine translation can be replaced without editing its shelf entry.
        if active.get("sourceKey") in self.books:
            return self.books[active["sourceKey"]]
        self.status.setText(
            "Select the original single-language book on the shelf first."
        )
        return None

    def acquire(self):
        if self.hits.currentRow() < 0:
            return
        entry = self.found[self.hits.currentRow()].get("entry")
        if not entry:
            self.status.setText(
                "This result is a listing. Open it at the provider and pair a downloadable file if available."
            )
            return
        base = self.pair_base()
        if base:
            lang = self.foreign_lang.currentData()
            self.task(
                "Downloading published EPUB…",
                lambda p: catalog.edition(entry, lang, base["langs"][0]),
                lambda other: self.review_pair(base, other),
            )

    def local_pair(self):
        base = self.pair_base()
        if not base:
            return
        lang = self.foreign_lang.currentData()
        file = QFileDialog.getOpenFileName(
            self,
            "Select the other edition",
            "",
            "Books (" + " ".join("*." + fmt for fmt in INPUTS) + ")",
        )[0]
        if file:
            self.task(
                "Reading second edition…",
                lambda p: reader.load_book(
                    Path(file), lang, base["langs"][0], reader.LIBRARY
                ),
                lambda other: self.review_pair(base, other),
            )

    def review_pair(self, base, other):
        if other["langs"] == base["langs"] or not other["chapters"]:
            self.status.setText("Choose a readable edition in a different language.")
            return
        self.save(other)
        dialog = Mapping(self, base["chapters"], other["chapters"], "Pair editions")
        if dialog.exec():
            semantic = dialog.semantic.isChecked()
            self.task(
                "Aligning existing editions…",
                lambda p: catalog.pair(base, other, dialog.mapping, semantic, p),
                self.save,
            )

    def combine(self):
        if not self.need() or not self.other.count():
            self.status.setText(
                "Add two single-language editions in different languages first."
            )
            return
        a, b = self.book(), self.books[self.other.currentData()]
        dialog = Mapping(self, a["chapters"], b["chapters"], "Pair chapters")
        if dialog.exec():
            semantic = dialog.semantic.isChecked()
            self.task(
                "Matching paragraphs…",
                lambda p: catalog.pair(a, b, dialog.mapping, semantic, p),
                self.save,
            )

    def translate(self, narrate=False):
        if not self.need():
            return
        book = copy.deepcopy(self.book())
        book["sourceKey"] = self.shelf.currentData()
        target = self.destination.currentData()
        model = self.host.model.currentData()
        device = "auto" if external(model) else self.host.device.currentData()
        weights = self.host.weights.text()
        path = Path(weights) if weights and not external(model) else None
        selection = self.scope.currentData()

        def ready(translated):
            self.save(translated)
            self.side.setCurrentIndex(self.side.findData(target))
            if narrate:
                self.scope.setCurrentIndex(self.scope.findData(selection))
                self.generate()

        if (
            narrate
            and self.scope.currentData() in ("all", "missing")
            and QMessageBox.question(
                self,
                "Translate and narrate",
                "Translate the whole book and generate narration for the selected chapters? Full-book narration can take hours and use gigabytes of storage.",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.task(
            "Loading translation model…",
            lambda p: catalog.translate(book, target, model, device, path, p),
            ready,
        )

    def program_path(self):
        path = QFileDialog.getOpenFileName(self, "Book2Speech CLI")[0]
        if path:
            self.program.setText(path)

    def replace_audio(self, lang):
        return (
            not any(lang in c["audio"] for c in self.book()["chapters"])
            or QMessageBox.question(
                self,
                "Existing narration",
                "Replace the selected audio links? The recording files stay on disk.",
            )
            == QMessageBox.StandardButton.Yes
        )

    def manifest(self):
        if not self.need():
            return
        lang = self.side.currentData()
        path = QFileDialog.getOpenFileName(
            self, "Book2Speech manifest", "", "Manifest (*.json)"
        )[0]
        if path and self.replace_audio(lang):
            book = copy.deepcopy(self.book())

            def load(p):
                reader.attach(book, Path(path), lang)
                return book

            self.task("Attaching audio…", load, self.save)

    def default_voice(self):
        lang = self.side.currentData()
        engine = (
            "kokoro"
            if lang in ("es", "fr", "hi", "it", "ja", "pt", "zh")
            else "omnivoice"
        )
        self.engine.setCurrentIndex(
            self.engine.findData("timed" if lang == "en" else engine)
        )

    def chapter_indices(self, lang, align=False):
        scope = self.scope.currentData()
        result = []
        for i, c in enumerate(self.book()["chapters"]):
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
            self.status.setText(
                "No eligible chapters. Check the language, recording and chapter selection."
            )
        return result

    def align_audio(self):
        from .align import align

        if not self.need():
            return
        lang = self.side.currentData()
        indices = self.chapter_indices(lang, True)
        if indices:
            book = copy.deepcopy(self.book())
            self.task(
                "Preparing Whisper word alignment…",
                lambda p: align(book, lang, indices, p),
                self.save,
            )

    def generate(self):
        if not self.need():
            return
        lang = self.side.currentData()
        indices = self.chapter_indices(lang)
        if not indices or (
            self.scope.currentData() != "missing" and not self.replace_audio(lang)
        ):
            return
        program = self.program.text().strip()
        self.host.settings.setValue("speechPath", program)
        engine = self.engine.currentData()
        voice = self.voice.text().strip()
        book = copy.deepcopy(self.book())

        def render(progress):
            for i in indices:
                catalog.generate(
                    book, lang, program, engine, voice, progress, selected={i}
                )
                reader.publish(reader.LIBRARY, book)
            return book

        def completed(book):
            self.save(book)
            self.side.setCurrentIndex(self.side.findData(lang))

        self.task("Starting Book2Speech…", render, completed)

    def lexicon(self, thesaurus):
        code = self.direction.currentData()
        return "synonyms-" + code.split("-")[0] if thesaurus else code

    def install(self, key, fetch):
        if (
            key in self.installed
            and QMessageBox.question(
                self, "Existing word list", f"Replace the installed {key} word list?"
            )
            != QMessageBox.StandardButton.Yes
        ):
            return

        def done(words):
            if not words:
                raise ValueError("No readable entries.")
            reader.publish(reader.LIBRARY, dictionaries={key: words})
            self.reload()
            self.status.setText(
                f"Installed {len(words):,} entries for {key}. Reopen the reader."
            )

        self.task("Loading word list…", lambda p: catalog.wordlist(fetch()), done)

    def free(self):
        a, b = self.direction.currentData().split("-")
        self.install(self.lexicon(False), lambda: catalog.freedict(a, b))

    def english(self):
        url = "https://raw.githubusercontent.com/LibreOffice/dictionaries/master/en/th_en_US_v2.dat"
        self.install(
            "synonyms-en", lambda: catalog.download(url, catalog.CACHE / "en.dat")
        )

    def import_words(self, thesaurus):
        path = QFileDialog.getOpenFileName(
            self,
            "Load word list",
            "",
            "Word lists (*.json *.dat *.tar.xz *.tar.gz *.tar.bz2)",
        )[0]
        if path:
            self.install(self.lexicon(thesaurus), lambda: Path(path))

    def clear_words(self, thesaurus):
        key = self.lexicon(thesaurus)
        if (
            QMessageBox.question(
                self, "Clear word list", f"Clear {key} from the reader?"
            )
            == QMessageBox.StandardButton.Yes
        ):
            reader.publish(reader.LIBRARY, dictionaries={key: {}})
            self.reload()
