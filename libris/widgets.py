"""Building blocks shared by the library pages."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QBoxLayout,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QListWidget,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import catalog, jobs
from .gui import label
from .jobs import Work


def button(name: str, action: Callable[[], object], style: str = "") -> QPushButton:
    """Build a button that calls an action without arguments."""
    b = QPushButton(name)
    b.setAutoDefault(False)
    b.setObjectName(style)
    b.clicked.connect(lambda: action())
    return b


def row(parent: QBoxLayout, *widgets: QWidget | None) -> QHBoxLayout:
    """Add widgets side by side and return their layout. None adds free space."""
    layout = QHBoxLayout()
    layout.setSpacing(10)
    parent.addLayout(layout)
    for widget in widgets:
        if widget is None:
            layout.addStretch(1)
        else:
            layout.addWidget(widget)
    return layout


def choice() -> QComboBox:
    """Build a drop-down that does not grow with long titles."""
    combo = QComboBox()
    combo.setMinimumContentsLength(10)
    combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    combo.setSizeAdjustPolicy(
        QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
    )
    return combo


def note(text: str = "") -> Any:
    """Build a wrapping line of help text."""
    widget = label(text, "hint")
    widget.setWordWrap(True)
    return widget


def results() -> QListWidget:
    """Build a list that takes the free space and wraps long entries."""
    box = QListWidget()
    box.setMinimumHeight(110)
    box.setWordWrap(True)
    box.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    box.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    return box


def card(title: str) -> tuple[QFrame, QVBoxLayout]:
    """Build a titled frame and return it with its layout."""
    box = QFrame()
    box.setObjectName("panel")
    layout = QVBoxLayout(box)
    layout.setContentsMargins(18, 14, 18, 16)
    layout.setSpacing(10)
    layout.addWidget(label(title, "caption"))
    return box, layout


def form(parent: QBoxLayout) -> QGridLayout:
    """Add a grid whose labels line up in the first column."""
    grid = QGridLayout()
    grid.setHorizontalSpacing(14)
    grid.setVerticalSpacing(10)
    grid.setColumnStretch(1, 1)
    parent.addLayout(grid)
    return grid


class Task(QThread):
    """Run a job without blocking the interface."""

    message = Signal(str)

    def __init__(
        self, parent: QWidget, job: Work | Callable[[Callable[[str], None]], Any]
    ) -> None:
        super().__init__(parent)
        self.job = job
        self.error = None

    def progress(self, text: str) -> None:
        """Show a message, or stop here if the user cancelled."""
        if self.isInterruptionRequested():
            raise InterruptedError("Cancelled")
        self.message.emit(text)

    def run(self) -> None:
        """Run the job and keep its result or error."""
        try:
            if isinstance(self.job, Work):
                self.result = jobs.run(
                    self.job, self.progress, self.isInterruptionRequested
                )
            else:
                self.result = self.job(self.progress)
            self.progress("Done")
        except Exception as e:
            self.error = str(e) or type(e).__name__


class Mapping(QDialog):
    """Dialog to match the chapters of a book with an edition or recording."""

    # Book chapter index with its match.
    mapping: list[tuple[int, Any]]

    def __init__(
        self,
        parent: QWidget,
        left: Sequence[Any],
        right: Sequence[Any],
        action: str,
        names: tuple[str, str] = ("Book", "Match"),
    ) -> None:
        """Set up the dialog. ``right`` holds chapters or recording tracks."""
        super().__init__(parent)
        self.setObjectName("window")
        self.setWindowTitle("Check the chapters")
        self.resize(820, 560)
        self.chapters = [
            [x["title"] if isinstance(x, dict) else x[0] or "" for x in side]
            for side in (left, right)
        ]
        self.matches = right
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(12)
        layout.addWidget(label("WHICH CHAPTERS BELONG TOGETHER?", "caption"))
        layout.addWidget(
            note(
                "Each row below becomes one chapter. If the rows are shifted, choose"
                " where the story starts on each side."
            )
        )
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(10)
        self.left, self.right = choice(), choice()
        self.count = QSpinBox()
        self.count.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        for i, (name, combo, titles) in enumerate(
            zip(names, (self.left, self.right), self.chapters)
        ):
            caption = note(f"{name} starts at")
            grid.addWidget(caption, 0, i)
            combo.addItems([f"{n} · {t}" for n, t in enumerate(titles, 1)])
            grid.addWidget(combo, 1, i)
            grid.setColumnStretch(i, 1)
        grid.addWidget(note("Chapters"), 0, 2)
        grid.addWidget(self.count, 1, 2)
        layout.addLayout(grid)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(list(names))
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setShowGrid(False)
        layout.addWidget(self.table, 1)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        accept = controls.addButton(action, QDialogButtonBox.ButtonRole.AcceptRole)
        accept.setObjectName("primary")
        controls.accepted.connect(self.accept)
        controls.rejected.connect(self.reject)
        layout.addWidget(controls)
        sizes = len(left), len(right)
        count = min(sizes)
        self.count.setRange(1, count)
        if isinstance(right[0], dict):
            i, j, count = catalog.story_range(left, right)
            self.left.setCurrentIndex(i)
            self.right.setCurrentIndex(j)
        self.count.setValue(count)
        self.left.currentIndexChanged.connect(self.refresh)
        self.right.currentIndexChanged.connect(self.refresh)
        self.count.valueChanged.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        """Show which chapters the current settings bring together."""
        i, j = self.left.currentIndex(), self.right.currentIndex()
        self.count.setMaximum(min(len(self.chapters[0]) - i, len(self.chapters[1]) - j))
        count = self.count.value()
        self.mapping = [(i + n, self.matches[j + n]) for n in range(count)]
        self.table.setRowCount(count)
        for n in range(count):
            for side, start in enumerate((i, j)):
                title = self.chapters[side][start + n]
                self.table.setItem(
                    n, side, QTableWidgetItem(f"{start + n + 1} · {title}")
                )
