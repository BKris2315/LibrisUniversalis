import sys
from pathlib import Path

from PySide6.QtCore import QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .books import CALIBRE_OUTPUTS, INPUTS, OUTPUTS
from .core import Job, convert
from .models import DEVICES, LANGUAGES, MODELS, external


class Worker(QThread):
    update = Signal(int, int, str)

    def __init__(self, job):
        super().__init__()
        self.job = job
        self.error = None

    def run(self):
        try:
            self.paths = convert(
                self.job, self.update.emit, self.isInterruptionRequested
            )
        except Exception as error:
            self.error = str(error) or type(error).__name__


def menu(items, default=None):
    combo = QComboBox()
    for key, label in items.items():
        combo.addItem(label, key)
    if default:
        combo.setCurrentIndex(combo.findData(default))
    return combo


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Libris Universalis")
        self.resize(760, 680)
        self.setStyleSheet("""
        QWidget {background:#f7f6f0;color:#203e39;font: 14px 'Segoe UI', sans-serif}
        QLabel#title {font: bold 30px Georgia, serif}
        QLineEdit,QComboBox,QTextEdit {background:white;border:1px solid #c8d3cd;border-radius:5px;padding:8px}
        QPushButton {border:none;background:#dce9e2;padding:10px 16px;border-radius:6px}
        QPushButton#primary {background:#116052;color:white;font-weight:bold}
        QPushButton:hover {background:#bdd9ce}
        QWidget:disabled {color:#83908b}
        QProgressBar {border:0;background:#e2e8e3;border-radius:4px;max-height:8px}
        QProgressBar::chunk {background:#218374;border-radius:4px}
        """)
        root = QVBoxLayout(self)
        root.setContentsMargins(30, 25, 30, 25)
        root.setSpacing(12)
        title = QLabel("Libris Universalis")
        title.setObjectName("title")
        root.addWidget(title)
        root.addWidget(
            QLabel(
                "Create a translation and a bilingual edition with the original above each translation."
            )
        )
        self.form = QWidget()
        grid = QGridLayout(self.form)
        grid.setContentsMargins(0, 8, 0, 8)
        grid.setSpacing(10)
        root.addWidget(self.form)

        def field(row, label, hint, file=False):
            entry = QLineEdit()
            entry.setPlaceholderText(hint)
            button = QPushButton("Browse…")

            def browse():
                if file:
                    filters = (
                        "Books ("
                        + " ".join("*." + fmt for fmt in INPUTS)
                        + ");;All files (*)"
                    )
                    selected = QFileDialog.getOpenFileName(self, label, "", filters)[0]
                else:
                    selected = QFileDialog.getExistingDirectory(self, label)
                if selected:
                    entry.setText(selected)

            button.clicked.connect(browse)
            grid.addWidget(QLabel(label), row, 0)
            grid.addWidget(entry, row, 1, 1, 3)
            grid.addWidget(button, row, 4)
            return entry, button

        self.path, _ = field(0, "Book", "Select a book", True)
        self.folder, _ = field(1, "Save in", "Same folder as the book")
        langs = {
            code: name
            for code, (name, _) in sorted(LANGUAGES.items(), key=lambda x: x[1])
        }
        self.source = menu(langs, "en")
        self.target = menu(langs, "es")
        self.fmt = menu({x: x.upper() for x in OUTPUTS})
        self.model = menu(MODELS)
        self.device = menu({x: x.upper() for x in DEVICES})
        grid.addWidget(QLabel("Languages"), 2, 0)
        grid.addWidget(self.source, 2, 1)
        swap = QPushButton("⇄")
        swap.setToolTip("Swap languages")
        swap.clicked.connect(self.swap)
        grid.addWidget(swap, 2, 2)
        grid.addWidget(self.target, 2, 3, 1, 2)
        grid.addWidget(QLabel("Model"), 3, 0)
        grid.addWidget(self.model, 3, 1, 1, 3)
        grid.addWidget(self.device, 3, 4)
        self.weights, self.browse_weights = field(
            4, "Weights", "Optional local model folder"
        )
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        grid.addWidget(self.hint, 5, 1, 1, 4)
        grid.addWidget(QLabel("Format"), 6, 0)
        grid.addWidget(self.fmt, 6, 1)
        self.format_hint = QLabel()
        self.format_hint.setWordWrap(True)
        grid.addWidget(self.format_hint, 6, 2, 1, 3)
        self.fmt.currentIndexChanged.connect(self.format_changed)
        self.format_changed()
        self.model.currentIndexChanged.connect(self.model_changed)
        self.model_changed()
        self.resume = QCheckBox("Save plaintext pairs for resuming")
        self.overwrite = QCheckBox("Replace existing editions")
        grid.addWidget(self.resume, 7, 0, 1, 3)
        grid.addWidget(self.overwrite, 7, 3, 1, 2)
        self.status = QLabel("Ready")
        root.addWidget(self.status)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setValue(0)
        root.addWidget(self.bar)
        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText("The latest sentence pair will appear here.")
        root.addWidget(self.preview)
        actions = QGridLayout()
        root.addLayout(actions)
        self.open = QPushButton("Open output folder")
        self.open.clicked.connect(
            lambda: QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(self.worker.paths[0].parent.absolute()))
            )
        )
        self.open.hide()
        actions.addWidget(self.open, 0, 0)
        self.start = QPushButton("Translate book")
        self.start.setObjectName("primary")
        self.start.clicked.connect(self.translate)
        actions.addWidget(self.start, 0, 1)
        self.worker = None

    def swap(self):
        a, b = self.source.currentIndex(), self.target.currentIndex()
        self.source.setCurrentIndex(b)
        self.target.setCurrentIndex(a)

    def format_changed(self):
        fmt = self.fmt.currentData()
        if fmt in CALIBRE_OUTPUTS:
            hint = "Both editions use Calibre (ebook-convert)."
        elif fmt == "txt":
            hint = "Blank lines separate paragraphs in both editions."
        else:
            hint = "Both editions use justified text and paragraph spacing."
        self.format_hint.setText(hint)

    def model_changed(self):
        model = self.model.currentData()
        for widget in (self.weights, self.browse_weights, self.device):
            widget.setEnabled(not external(model))
        if model == "hy-mt3":
            hint = "Start llama-server with Hy-MT3 on port 8080. The server controls the device."
        elif external(model):
            hint = (
                "Start Ollama and run ollama pull translategemma:" + model.split("-")[1]
            )
        elif model == "opus":
            hint = "First use downloads weights. Some language pairs need a different model."
        else:
            hint = "Noncommercial research model. First use downloads weights."
        self.hint.setText(hint)

    def translate(self):
        if self.worker and self.worker.isRunning():
            self.worker.requestInterruption()
            self.status.setText("Stopping after the current operation…")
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
            self.fmt.currentData(),
            Path(self.folder.text()) if self.folder.text() else None,
            Path(self.weights.text())
            if self.weights.text() and not external(model)
            else None,
            self.overwrite.isChecked(),
            self.resume.isChecked(),
        )
        self.worker = Worker(job)
        self.worker.update.connect(self.progress)
        self.worker.finished.connect(self.finished)
        self.open.hide()
        self.form.setEnabled(False)
        self.start.setText("Cancel")
        self.preview.clear()
        self.worker.start()

    def progress(self, done, total, msg):
        self.bar.setRange(0, total)
        self.bar.setValue(done)
        if "\n" in msg:
            self.status.setText(f"{done:,} of {total:,} sentences")
            self.preview.setPlainText(msg)
        else:
            self.status.setText(msg)

    def finished(self):
        self.form.setEnabled(True)
        self.start.setEnabled(True)
        self.start.setText("Translate book")
        self.bar.setRange(0, 100)
        self.bar.setValue(0 if self.worker.error else 100)
        self.status.setText("Stopped" if self.worker.error else "Both editions saved")
        self.preview.setPlainText(
            self.worker.error or "\n".join(map(str, self.worker.paths))
        )
        self.open.setVisible(not self.worker.error)

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.worker.requestInterruption()
            self.status.setText("Stopping… Close again when stopped.")
            event.ignore()
        else:
            event.accept()


def launch():
    app = QApplication(sys.argv[:1])
    window = Window()
    window.show()
    sys.exit(app.exec())
