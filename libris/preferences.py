"""One set of keyboard bindings and palettes for the desktop pages."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QSettings
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

if TYPE_CHECKING:
    from .gui import Window

SPEC = json.loads(
    (Path(__file__).parent / "reader_assets/preferences.json").read_text()
)
THEMES = SPEC["themes"]
ACTIONS = SPEC["actions"]
DEFAULTS = {name: values[1] for name, values in ACTIONS.items()}


def bindings(settings: QSettings) -> dict[str, str]:
    """Return the key for each action, using defaults where unset."""
    return {
        name: settings.value("keys/" + name, default)
        for name, default in DEFAULTS.items()
    }


class Preferences(QWidget):
    """Settings page for the theme and keyboard shortcuts."""

    def __init__(self, host: Window) -> None:
        super().__init__()
        self.host = host
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 18, 26, 18)
        title = QLabel("SETTINGS")
        title.setObjectName("title")
        layout.addWidget(title)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        box = QWidget()
        scroll.setWidget(box)
        layout.addWidget(scroll)
        form = QFormLayout(box)
        form.setVerticalSpacing(10)
        form.setHorizontalSpacing(32)
        self.palette_choice = QComboBox()
        for key, label in THEMES.items():
            self.palette_choice.addItem(label, key)
        form.addRow("App and reader theme", self.palette_choice)
        form.addRow(
            QLabel("Keyboard shortcuts · Select a field, then press a key combination.")
        )
        self.editors = {}
        for name, (label, _) in ACTIONS.items():
            edit = QKeySequenceEdit()
            edit.setMaximumSequenceLength(1)
            edit.setClearButtonEnabled(True)
            self.editors[name] = edit
            form.addRow(label, edit)
        self.warning = QLabel()
        self.warning.setWordWrap(True)
        layout.addWidget(self.warning)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        for label, action in (
            ("Reset shortcuts", lambda: self.populate(DEFAULTS)),
            ("Cancel", host.close_settings),
            ("Save settings", self.save),
        ):
            button = QPushButton(label)
            button.clicked.connect(action)
            buttons.addWidget(button)
            if label == "Reset shortcuts":
                buttons.addStretch()

    def populate(self, values: Mapping[str, str]) -> None:
        """Show the given shortcuts without saving them."""
        self.warning.clear()
        for name, edit in self.editors.items():
            edit.setKeySequence(QKeySequence(values[name]))

    def refresh(self) -> None:
        """Show the saved settings."""
        self.palette_choice.setCurrentIndex(
            self.palette_choice.findData(self.host.settings.value("theme", "dark"))
        )
        self.populate(bindings(self.host.settings))

    def save(self) -> None:
        """Check the shortcuts for conflicts, then save and apply them."""
        keys = {}
        assigned = {}
        for name, edit in self.editors.items():
            seq = edit.keySequence()
            key = seq.toString(QKeySequence.SequenceFormat.PortableText)
            if key and key in assigned:
                self.warning.setText(
                    f"{key} is assigned to both {assigned[key]} and {ACTIONS[name][0]}. Choose another shortcut."
                )
                return
            if name in ("settings", "translator", "library", "open") and len(key) == 1:
                self.warning.setText(
                    "Use a modifier for global letter or number shortcuts so you can still type."
                )
                return
            assigned[key] = ACTIONS[name][0]
            keys[name] = key
        for name, key in keys.items():
            self.host.settings.setValue("keys/" + name, key)
        self.host.apply_mode(self.palette_choice.currentData())
        self.host.install_keys()
        self.host.close_settings()
