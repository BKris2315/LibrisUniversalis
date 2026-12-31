"""Desktop window with the translator and embedded reader."""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QObject, QSettings, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QCloseEvent, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

try:
    from PySide6.QtWebEngineCore import QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView
except ImportError:
    QWebEngineView = None

from . import jobs
from .books import CALIBRE_OUTPUTS, INPUTS, OUTPUTS
from .core import Job, confirm_outputs, convert
from .models import DEVICES, LANGUAGES, MODELS, external, ollama_tag
from .preferences import THEMES, Preferences, bindings
from .theme import BookMark, stylesheet


class Worker(QThread):
    """Run a translation outside the interface thread."""

    update = Signal(int, int, str)

    def __init__(self, job: Job) -> None:
        super().__init__()
        self.job = job
        self.error = None

    def run(self) -> None:
        """Translate in a separate process and keep the paths or the error."""
        try:
            self.paths = jobs.run(
                jobs.Work(convert, self.job, report=True),
                self.update.emit,
                self.isInterruptionRequested,
            )
        except Exception as error:
            self.error = str(error) or type(error).__name__


def menu(items: dict[str, str], default: str | None = None) -> QComboBox:
    """Build a drop-down from values and their labels."""
    combo = QComboBox()
    for key, label in items.items():
        combo.addItem(label, key)
    if default:
        combo.setCurrentIndex(combo.findData(default))
    return combo


def label(text: str, style: str = "label") -> QLabel:
    """Build a label that the stylesheet can address by name."""
    widget = QLabel(text)
    widget.setObjectName(style)
    return widget


def panel(parent: QBoxLayout, number: str, title: str) -> QVBoxLayout:
    """Add a numbered frame and return its layout."""
    box = QFrame()
    box.setObjectName("panel")
    layout = QVBoxLayout(box)
    layout.setContentsMargins(20, 16, 20, 18)
    layout.setSpacing(13)
    heading = QHBoxLayout()
    heading.addWidget(label(number, "number"))
    heading.addWidget(label(title, "caption"))
    heading.addStretch()
    layout.addLayout(heading)
    parent.addWidget(box)
    return layout


class Window(QWidget):
    """Main window with the translator, library, reader and settings."""

    def __init__(self, settings: QSettings | None = None) -> None:
        super().__init__()
        self.settings = (
            settings
            if settings is not None
            else QSettings("LibrisUniversalis", "Desktop")
        )
        self.setObjectName("window")
        self.setWindowTitle("Libris Universalis")
        outer = QVBoxLayout(self)
        outer.setSpacing(0)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        self.pages = QStackedWidget()
        translator = QWidget()
        translator_layout = QVBoxLayout(translator)
        translator_layout.setContentsMargins(0, 0, 0, 0)
        translator_layout.addWidget(scroll)
        self.pages.addWidget(translator)
        nav = QHBoxLayout()
        nav.setSpacing(10)
        nav.setContentsMargins(18, 9, 18, 9)
        self.nav = {}
        for name, title in (
            ("translator", "Translator"),
            ("library", "Library"),
            ("open", "Read file"),
            ("settings", "Settings"),
        ):
            if name == "settings":
                nav.addStretch()
            b = QPushButton(title)
            b.setObjectName("mode")
            b.setCheckable(name != "open")
            b.clicked.connect(lambda checked=False, key=name: self.command(key))
            self.nav[name] = b
            nav.addWidget(b)
        outer.addLayout(nav)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.pages)
        self.preferences = Preferences(self)
        self.stack.addWidget(self.preferences)
        outer.addWidget(self.stack)
        self.pages.currentChanged.connect(self.update_nav)
        self.install_keys()
        self.library = None
        self.reader_page = None
        self.speech_workers = []
        surface = QWidget()
        surface.setObjectName("surface")
        scroll.setWidget(surface)
        root = QVBoxLayout(surface)
        root.setContentsMargins(26, 20, 26, 10)
        root.setSpacing(16)
        top = QHBoxLayout()
        top.setSpacing(16)
        self.emblem = BookMark()
        top.addWidget(self.emblem)
        heading = QVBoxLayout()
        heading.setSpacing(5)
        heading.addWidget(label("LIBRIS UNIVERSALIS", "title"))
        heading.addWidget(label("LOCAL BOOK TRANSLATOR", "caption"))
        top.addLayout(heading)
        top.addStretch()
        self.modes = QButtonGroup(self)
        for key in ("Light", "Dark"):
            button = QPushButton(key.upper())
            button.setObjectName("mode")
            button.setCheckable(True)
            self.modes.addButton(button)
            top.addWidget(button)
        root.addLayout(top)
        self.form = QWidget()
        form = QVBoxLayout(self.form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(16)
        root.addWidget(self.form)

        files = panel(form, "01", "BOOK FILES")
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(12)
        files.addLayout(grid)

        def field(
            layout: QGridLayout, row: int, title: str, hint: str, file: bool = False
        ) -> Any:
            entry = QLineEdit()
            entry.setAccessibleName(title)
            entry.setPlaceholderText(hint)
            button = QPushButton("BROWSE")
            button.setAccessibleName(f"Browse {title.lower()}")

            def browse() -> None:
                if file:
                    filters = (
                        "Books ("
                        + " ".join("*." + fmt for fmt in INPUTS)
                        + ");;All files (*)"
                    )
                    selected = QFileDialog.getOpenFileName(self, title, "", filters)[0]
                else:
                    selected = QFileDialog.getExistingDirectory(self, title)
                if selected:
                    entry.setText(selected)

            button.clicked.connect(browse)
            layout.addWidget(label(title), row, 0)
            layout.addWidget(entry, row, 1)
            layout.addWidget(button, row, 2)
            layout.setColumnStretch(1, 1)
            return entry, button

        self.path, _ = field(grid, 0, "SOURCE", "Choose a book to translate", True)
        self.folder, _ = field(grid, 1, "SAVE IN", "Same folder as the book")
        controls = QHBoxLayout()
        controls.setSpacing(16)
        form.addLayout(controls)
        options = panel(controls, "02", "TRANSLATION")
        controls.setStretch(0, 3)
        langs = {
            code: name
            for code, (name, _) in sorted(LANGUAGES.items(), key=lambda x: x[1])
        }
        self.source = menu(langs, "en")
        self.target = menu(langs, "es")
        self.source.setAccessibleName("Source language")
        self.target.setAccessibleName("Translation language")
        switch = QPushButton("⇄")
        switch.setObjectName("swap")
        switch.setToolTip("Swap languages")
        switch.setAccessibleName("Swap languages")
        switch.clicked.connect(self.swap)
        languages = QHBoxLayout()
        languages.setSpacing(14)
        languages.addWidget(self.source, 1)
        languages.addWidget(switch)
        languages.addWidget(self.target, 1)
        options.addLayout(languages)
        engine = QHBoxLayout()
        engine.setSpacing(14)
        self.model = menu(MODELS)
        self.model.setAccessibleName("Model")
        self.model.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.model.setMinimumContentsLength(20)
        self.device = menu({x: x.upper() for x in DEVICES})
        self.device.setAccessibleName("Device")
        engine.addWidget(self.model, 1)
        engine.addWidget(self.device)
        options.addLayout(engine)
        local = QGridLayout()
        local.setSpacing(14)
        self.weights, self.browse_weights = field(
            local, 0, "WEIGHTS", "Local folder (optional)"
        )
        options.addLayout(local)
        self.hint = label("", "hint")
        self.hint.setWordWrap(True)
        options.addWidget(self.hint)
        self.model.currentIndexChanged.connect(self.model_changed)
        self.model_changed()
        output = panel(controls, "03", "OUTPUT FORMAT")
        controls.setStretch(1, 2)
        self.formats = QButtonGroup(self)
        keys = QGridLayout()
        keys.setSpacing(11)
        for i, fmt in enumerate(OUTPUTS):
            key = QPushButton(fmt.upper())
            key.setObjectName("format")
            key.setCheckable(True)
            self.formats.addButton(key, i)
            keys.addWidget(key, i // 4, i % 4)
        self.formats.button(0).setChecked(True)
        output.addLayout(keys)
        self.format_hint = label("", "hint")
        self.format_hint.setWordWrap(True)
        self.formats.buttonClicked.connect(self.format_changed)
        self.format_changed()
        output.addWidget(self.format_hint)
        output.addStretch()
        flags = QHBoxLayout()
        flags.setContentsMargins(4, 0, 4, 0)
        self.resume = QCheckBox("Save plaintext pairs for resuming")
        flags.addWidget(self.resume)
        flags.addStretch()
        form.addLayout(flags)

        preview = panel(root, "04", "TRANSLATION MONITOR")
        root.setStretch(root.count() - 1, 1)
        self.status = label("Ready", "status")
        preview.itemAt(0).layout().addWidget(self.status)
        self.preview = QTextEdit()
        self.preview.setMinimumHeight(66)
        self.preview.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored
        )
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText(
            "The original and translated sentences will appear here."
        )
        preview.addWidget(self.preview, 1)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setValue(0)
        preview.addWidget(self.bar)
        actions = QHBoxLayout()
        actions.setSpacing(14)
        translator_layout.addLayout(actions)
        actions.setContentsMargins(26, 10, 26, 20)
        self.open = QPushButton("OPEN OUTPUT FOLDER")
        self.open.clicked.connect(
            lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(self.worker.paths[0].parent.absolute()))
            )
        )
        self.open.hide()
        actions.addWidget(self.open)
        self.summary = label("", "caption")
        actions.addWidget(self.summary)
        actions.addStretch()
        self.start = QPushButton("TRANSLATE BOOK")
        self.start.setObjectName("primary")
        self.start.clicked.connect(self.translate)
        actions.addWidget(self.start)
        self.worker = None
        self.source.currentIndexChanged.connect(self.update_summary)
        self.target.currentIndexChanged.connect(self.update_summary)
        self.formats.buttonClicked.connect(self.update_summary)
        self.update_summary()
        self.modes.buttonClicked.connect(
            lambda button: self.apply_mode(button.text().lower())
        )
        self.apply_mode(self.settings.value("theme", "dark"))
        screen = self.screen().availableGeometry()
        self.resize(min(1000, screen.width() - 40), min(848, screen.height() - 70))

    def update_nav(self) -> None:
        """Highlight the current page and limit shortcuts to where they apply."""
        for name, button in self.nav.items():
            button.setChecked(
                name
                == (
                    "settings"
                    if self.stack.currentIndex()
                    else ("translator", "library", "open")[self.pages.currentIndex()]
                )
            )
            button.setEnabled(not self.stack.currentIndex() or name == "settings")

        for name, shortcut in self.shortcuts.items():
            shortcut.setEnabled(
                not self.stack.currentIndex()
                and (name in self.nav or self.pages.currentIndex() == 2)
            )

    def install_keys(self) -> None:
        """Bind the shortcuts chosen in the settings."""
        for shortcut in getattr(self, "shortcuts", {}).values():
            shortcut.setEnabled(False)
            shortcut.deleteLater()
        self.shortcuts = {}
        self.keys = {}
        for name, key in bindings(self.settings).items():
            if name in self.nav:
                self.nav[name].setToolTip(key)
            if not key:
                continue
            sequence = QKeySequence(key)
            self.keys[sequence.toString()] = name
            shortcut = QShortcut(sequence, self)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(lambda action=name: self.command(action))
            self.shortcuts[name] = shortcut
        self.update_nav()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Apply shortcuts that the embedded browser would keep for itself."""
        # Chromium accepts ShortcutOverride for some keys, including Space.
        if (
            event.type() == QEvent.Type.KeyPress
            and self.stack.currentIndex() == 0
            and self.pages.currentIndex() == 2
        ):
            action = self.keys.get(QKeySequence(event.keyCombination()).toString())
            if action:
                if not event.isAutoRepeat():
                    self.command(action)
                return True
        return False

    def close_settings(self) -> None:
        """Return from the settings to the previous page."""
        self.stack.setCurrentIndex(0)
        self.update_nav()
        if self.pages.currentIndex() == 2:
            self.web.setFocus()

    def command(self, name: str) -> None:
        """Run a shortcut or navigation action."""
        if name == "settings":
            if self.stack.currentIndex():
                self.close_settings()
            else:
                self.preferences.refresh()
                self.stack.setCurrentIndex(1)
        elif name in self.nav:
            if not (self.library and self.library.busy()):
                if self.pages.currentIndex() == 2:
                    self.leave_reader()
                if name == "translator":
                    self.show_translator()
                elif name == "open" or self.pages.currentIndex() != 1:
                    self.open_reader(name == "open")
        elif self.pages.currentIndex() == 2:
            self.web.page().runJavaScript(
                "window.readerCommand?.(" + json.dumps(name) + ")"
            )
        self.update_nav()

    def show_translator(self) -> None:
        """Switch to the translator."""
        self.pages.setCurrentIndex(0)

    def open_reader(self, choose: bool = False) -> None:
        """Show the library, optionally importing a file to read."""
        from .library import Library
        from .reader import prepare

        if self.worker and self.worker.isRunning():
            self.status.setText("Stop translation before switching pages.")
            return
        if choose:
            filters = "Books (*.html " + " ".join("*." + fmt for fmt in INPUTS) + ")"
            selected = QFileDialog.getOpenFileName(
                self, "Read a book", self.folder.text(), filters
            )[0]
            if not selected:
                return
        if self.library is None:
            self.library = Library(self)
            container = QScrollArea()
            container.setWidgetResizable(True)
            container.setWidget(self.library)
            self.pages.addWidget(container)
        else:
            self.library.reload()
            self.library.setStyleSheet(self.styleSheet() + self.library.library_style)
        self.pages.setCurrentIndex(1)
        if choose:
            self.library.task(
                "Reading book…",
                jobs.Work(
                    prepare,
                    Path(selected),
                    self.source.currentData(),
                    self.target.currentData(),
                ),
                self.show_reader,
            )

    def show_reader(
        self, index: Path, program: str = "", key: str | None = None
    ) -> None:
        """Open the reader page inside the window.

        Args:
            index: Generated reader page.
            program: Book2Speech command for live narration.
            key: Shelf key of the book to open.
        """
        from .live import reader_url

        if QWebEngineView is None:
            self.library.status.setText(
                "Embedded reader needs Qt WebEngine. Install the updated gui extra or use libris-reader."
            )
            return
        if self.reader_page is None:
            self.reader_page = QWidget()
            layout = QVBoxLayout(self.reader_page)
            layout.setContentsMargins(0, 0, 0, 0)
            self.web = QWebEngineView()
            self.web.loadFinished.connect(self.reader_loaded)
            # Chapter tracks and EPUB overlays are local files in the user's shelf.
            self.web.settings().setAttribute(
                QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True
            )
            self.web.settings().setAttribute(
                QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True
            )
            self.web.settings().setAttribute(
                QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False
            )
            layout.addWidget(self.web)
            self.pages.addWidget(self.reader_page)
        self.pages.setCurrentWidget(self.reader_page)
        self.web.load(
            QUrl(
                reader_url(
                    index,
                    fragment="desktop="
                    + self.settings.value("theme", "dark")
                    + ("&book=" + key if key else ""),
                    program=program or self.settings.value("speechPath", ""),
                    on_start=self.speech_workers.append,
                )
            )
        )

    def reader_loaded(self, ok: bool) -> None:
        """Watch the embedded browser for shortcuts."""
        if ok and self.web.focusProxy():
            self.web.focusProxy().installEventFilter(self)

    def stop_speech(self) -> None:
        """End the live narration workers."""
        for process in self.speech_workers:
            if process.poll() is None:
                process.terminate()
        self.speech_workers.clear()

    def leave_reader(self) -> None:
        """Close the embedded reader and return to the library."""
        self.stop_speech()
        self.web.setUrl(QUrl("about:blank"))
        self.library.reload()
        self.pages.setCurrentIndex(1)

    def apply_mode(self, mode: str) -> None:
        """Apply and save a theme."""
        mode = mode if mode in THEMES else "dark"
        dark = mode in ("dark", "midnight")
        self.modes.buttons()[int(dark)].setChecked(True)
        self.emblem.dark = dark
        self.setStyleSheet(stylesheet(dark, mode))
        if self.library:
            self.library.setStyleSheet(self.styleSheet() + self.library.library_style)
        if self.reader_page:
            self.web.page().runJavaScript(
                "window.desktopTheme?.(" + json.dumps(mode) + ")"
            )
        self.emblem.update()
        self.settings.setValue("theme", mode)

    def format_code(self) -> str:
        """Return the selected output format."""
        return OUTPUTS[self.formats.checkedId()]

    def update_summary(self) -> None:
        """Show the languages and format next to the start button."""
        self.summary.setText(
            f"{self.source.currentData().upper()} → {self.target.currentData().upper()}    /    {self.format_code().upper()}    /    2 EDITIONS"
        )

    def swap(self) -> None:
        """Exchange the source and target languages."""
        a, b = self.source.currentIndex(), self.target.currentIndex()
        self.source.setCurrentIndex(b)
        self.target.setCurrentIndex(a)

    def format_changed(self) -> None:
        """Explain the selected output format."""
        fmt = self.format_code()
        if fmt in CALIBRE_OUTPUTS:
            hint = "Both editions use Calibre (ebook-convert)."
        elif fmt == "txt":
            hint = "Blank lines separate paragraphs in both editions."
        else:
            hint = "Both editions use justified text and paragraph spacing."
        self.format_hint.setText(hint)

    def model_changed(self) -> None:
        """Explain the selected model and disable settings it ignores."""
        model = self.model.currentData()
        for widget in (self.weights, self.browse_weights, self.device):
            widget.setEnabled(not external(model))
        if model == "hy-mt3":
            hint = "Start llama-server with Hy-MT3 on port 8080. Add -c 4096 -np 1 to limit its memory use."
        elif external(model):
            hint = f"Uses {ollama_tag(model)} through local Ollama on port 11434."
        elif model == "opus":
            hint = "First use downloads weights. Some language pairs need a different model."
        else:
            hint = "Noncommercial research model. First use downloads weights."
        self.hint.setText(hint)

    def ask_overwrite(self, paths: Sequence[Path]) -> bool:
        """Ask before replacing existing editions."""
        dialog = QMessageBox(self)
        dialog.setWindowTitle("Overwrite existing files?")
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(
            "Overwrite the existing edition?"
            if len(paths) == 1
            else "Overwrite both existing editions?"
        )
        names = "\n".join(path.name for path in paths)
        dialog.setInformativeText(f"{names}\n\nFolder: {paths[0].absolute().parent}")
        cancel = dialog.addButton(QMessageBox.StandardButton.Cancel)
        overwrite = dialog.addButton(
            "Overwrite", QMessageBox.ButtonRole.DestructiveRole
        )
        overwrite.setObjectName("overwrite")
        dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        return dialog.clickedButton() is overwrite

    def translate(self) -> None:
        """Start a translation, or stop the one that is running."""
        if self.worker and self.worker.isRunning():
            self.worker.requestInterruption()
            self.status.setText("Stopping…")
            self.start.setEnabled(False)
            return
        if not Path(self.path.text()).is_file():
            self.status.setText("Select a book file first.")
            return
        model = self.model.currentData()
        job = Job(
            Path(self.path.text()),
            self.source.currentData(),
            self.target.currentData(),
            model,
            "auto" if external(model) else self.device.currentData(),
            self.format_code(),
            Path(self.folder.text()) if self.folder.text() else None,
            Path(self.weights.text())
            if self.weights.text() and not external(model)
            else None,
            resume=self.resume.isChecked(),
        )
        try:
            job = confirm_outputs(job, self.ask_overwrite)
        except OSError as error:
            self.status.setText("Check output folder")
            self.preview.setPlainText(str(error))
            return
        if job is None:
            self.status.setText("Cancelled · files unchanged")
            return
        self.worker = Worker(job)
        self.worker.update.connect(self.progress)
        self.worker.finished.connect(self.finished)
        self.open.hide()
        self.form.setEnabled(False)
        self.start.setText("CANCEL")
        self.preview.clear()
        self.worker.start()

    def progress(self, done: int, total: int, msg: str) -> None:
        """Show the translation progress and the latest sentence."""
        self.bar.setRange(0, total)
        self.bar.setValue(done)
        if "\n" in msg:
            self.status.setText(f"{done:,} of {total:,} sentences")
            self.preview.setPlainText(msg)
        else:
            self.status.setText(msg)

    def finished(self) -> None:
        """Show the saved editions or the error."""
        self.form.setEnabled(True)
        self.start.setEnabled(True)
        self.start.setText("TRANSLATE BOOK")
        self.bar.setRange(0, 100)
        self.bar.setValue(0 if self.worker.error else 100)
        self.status.setText("Stopped" if self.worker.error else "Both editions saved")
        self.preview.setPlainText(
            self.worker.error or "\n".join(map(str, self.worker.paths))
        )
        self.open.setVisible(not self.worker.error)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Stop running work before the window closes."""
        if self.library and self.library.busy():
            self.library.stop()
            event.ignore()
        elif self.worker and self.worker.isRunning():
            self.worker.requestInterruption()
            self.status.setText("Stopping… Close again when stopped.")
            event.ignore()
        else:
            self.stop_speech()
            event.accept()


def launch() -> None:
    """Start the desktop app."""
    app = QApplication(sys.argv[:1])
    window = Window()
    window.show()
    sys.exit(app.exec())
