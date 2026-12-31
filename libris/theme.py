"""Colors, keycaps and the book emblem for the desktop reader."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QWidget

ARROW = Path(__file__).with_name("reader_assets").joinpath("arrow.png").as_posix()


class BookMark(QWidget):
    """Draw the page lines on a fixed grid so they stay sharp on high-DPI displays."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(94, 59)
        self.dark = True

    def paintEvent(self, event: QPaintEvent) -> None:
        """Draw the emblem."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paper = "#e4d7a3" if self.dark else "#40382a"
        for side in (-1, 1):
            for i in range(10):
                length = 29 if i % 3 else 32
                x = 39 + side * 2
                y = 17 + i * 3.9
                painter.setPen(QPen(QColor(paper if side < 0 else "#ef542a"), 1.8))
                painter.drawLine(QPointF(x, y), QPointF(x + side * length, y - 10))
            painter.setPen(QPen(QColor(paper), 1.6))
            painter.drawLine(QPointF(39 + side * 37, 12), QPointF(39 + side * 37, 46))
            painter.drawLine(QPointF(39 + side * 37, 46), QPointF(39, 57))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#14aaa3" if self.dark else "#007d78"))
        for x, y in [
            (51, 9),
            (58, 6),
            (65, 3),
            (72, 0),
            (79, 6),
            (79, 13),
            (86, 13),
            (79, 20),
        ]:
            painter.drawRoundedRect(x, y, 4, 4, 1, 1)


def stylesheet(dark: bool, mode: str | None = None) -> str:
    """Return the Qt stylesheet for a theme."""
    if dark:
        base, panel, field, ink, muted, line, edge = (
            "#10100f",
            "#181815",
            "#0d0e0d",
            "#f0e5be",
            "#c0b79b",
            "#746b55",
            "#4e4b40",
        )
        key, shadow, teal, hot = "#e5d7ab", "#918260", "#29c3b9", "#ff6335"
    else:
        base, panel, field, ink, muted, line, edge = (
            "#e6dfc9",
            "#f6efdb",
            "#fffcef",
            "#26241f",
            "#5c5443",
            "#95866a",
            "#b8ac90",
        )
        key, shadow, teal, hot = "#eee2bc", "#a09676", "#27bcb3", "#ff693b"
    if mode == "sage":
        base, panel, field, ink, muted, line, edge = (
            "#dbe6dd",
            "#eff5eb",
            "#f8fbf4",
            "#1f352e",
            "#465d50",
            "#82998c",
            "#afc6b6",
        )
        key, shadow, teal, hot = "#dae9d7", "#889d89", "#78ceb3", "#f3ac69"
    elif mode == "midnight":
        base, panel, field, ink, muted, line, edge = (
            "#131928",
            "#1c2438",
            "#101623",
            "#ecefff",
            "#b1bddb",
            "#65779e",
            "#445379",
        )
        key, shadow, teal, hot = "#d5ddf6", "#7e8fbb", "#93bfef", "#ffa679"
    return f"""
    QWidget {{color:{ink}; background: transparent; font: 14px "Inter", "Segoe UI", sans-serif;}}
    QWidget#window, QMessageBox, QScrollArea, QWidget#surface {{background:{base}; border:0;}}
    QFrame#panel {{background:{panel};border:1px solid {line};border-radius:16px;}}
    QLabel#title {{font: bold 27px "DejaVu Sans Mono", "Consolas", monospace;letter-spacing:1px;}}
    QLabel#caption, QLabel#label, QLabel#status {{font: bold 12px "DejaVu Sans Mono","Consolas",monospace;letter-spacing:1px;color:{muted};}}
    QLabel#status {{color:{("#42cec5" if dark else "#006a66")};letter-spacing:0;}}
    QLabel#hint {{color:{muted}; font-size:13px;}}
    QLabel#number {{color:{("#ff805b" if dark else "#ad310b")};font:bold 13px "DejaVu Sans Mono","Consolas",monospace;}}
    QLineEdit,QComboBox,QTextEdit {{background:{field};border:1px solid {edge};border-radius:7px;padding:10px 14px;selection-background-color:#176e6c;selection-color:white;}}
    QLineEdit,QTextEdit {{placeholder-text-color:{muted};}}
    QComboBox::drop-down {{border:0;width:30px;}}
    QComboBox::down-arrow {{image:url("{ARROW}");width:12px;height:12px;}}
    QComboBox QAbstractItemView::item {{padding:7px 12px;}}
    QComboBox QAbstractItemView {{background:{field};color:{ink};selection-background-color:{teal};selection-color:#10100f;outline:0;}}
    QPushButton {{background:{key};color:#211f17;border:1px solid {shadow};border-bottom:4px solid {shadow};
                   border-radius:8px; padding:9px 16px;font:bold 13px "DejaVu Sans Mono","Consolas",monospace;}}
    QPushButton#mode {{background:{panel};color:{ink};border-color:{line};padding:9px 14px;}}
    QPushButton#mode:checked, QPushButton#format:checked, QPushButton#swap {{background:{teal};color:#0a2522;border-color:#117570;}}
    QPushButton#format {{padding:12px 10px;font-size:14px;}}
    QPushButton#swap {{font-size:18px;padding:5px 15px;}}
    QPushButton#overwrite {{background:{hot};color:#1b130d;border-color:#b23b1e;}}
    QPushButton#primary {{background:{hot};color:#1b130d;border-color:#b23b1e;padding:14px 24px;font-size:15px;}}
    QPushButton:hover, QPushButton#mode:hover, QPushButton#format:hover, QPushButton#swap:hover, QPushButton#primary:hover {{border-color:{ink};}}
    QPushButton:pressed {{border-bottom-width:2px;}}
    QCheckBox {{font-size:13px;spacing:10px;}}
    QCheckBox::indicator {{width:14px;height:14px;border:1px solid {line};background:{field};border-radius:4px;}}
    QCheckBox::indicator:checked {{background:{teal};border:3px solid {field};width:10px;height:10px;}}
    QProgressBar {{border:0;background:{edge};border-radius:3px;max-height:6px;}}
    QProgressBar::chunk {{background:{teal};border-radius:3px;}}
    QLineEdit:focus,QComboBox:focus,QTextEdit:focus,QPushButton:focus,QCheckBox:focus::indicator {{border-color:{teal};}}
    QLineEdit:disabled,QComboBox:disabled,QPushButton:disabled {{color:{muted};background:{panel};border-color:{edge};}}
    QPushButton#primary:disabled {{color:{muted};background:{panel};border-color:{edge};}}
    QSpinBox {{background:{field};border:1px solid {edge};border-radius:7px;padding:9px 12px;min-width:56px;}}
    QScrollBar:vertical {{background:transparent;width:12px;margin:0;}}
    QScrollBar:horizontal {{background:transparent;height:12px;margin:0;}}
    QScrollBar::handle {{background:{edge};border-radius:4px;margin:2px;min-height:28px;min-width:28px;}}
    QScrollBar::handle:hover {{background:{muted};}}
    QScrollBar::add-line,QScrollBar::sub-line {{width:0;height:0;}}
    QScrollBar::add-page,QScrollBar::sub-page {{background:transparent;}}
    QListWidget,QTreeWidget,QTableWidget {{background:{field};border:1px solid {edge};border-radius:8px;outline:0;}}
    QListWidget::item {{padding:8px 10px;border-bottom:1px solid {edge};}}
    QTreeWidget::item,QTableWidget::item {{padding:9px 8px;}}
    QListWidget::item:selected,QTreeWidget::item:selected {{background:#176e6c;color:white;}}
    QHeaderView {{background:{field};}}
    QHeaderView::section {{background:{field};color:{muted};border:0;border-bottom:1px solid {edge};padding:9px 8px;font-size:13px;}}
    QTabWidget::pane {{border:0;border-top:1px solid {line};}}
    QTabBar {{qproperty-drawBase:0;}}
    QTabBar::tab {{color:{muted};border:0;border-bottom:3px solid transparent;padding:10px 14px;margin-right:4px;font-weight:bold;}}
    QTabBar::tab:hover {{color:{ink};}}
    QTabBar::tab:selected {{color:{ink};border-bottom-color:{teal};}}
    QMenu {{background:{field};color:{ink};border:1px solid {line};padding:6px;}}
    QMenu::item {{padding:8px 18px;border-radius:5px;}}
    QMenu::item:selected {{background:#176e6c;color:white;}}
    QMenu::item:disabled {{color:{muted};}}
    QToolTip {{background:{field};color:{ink};border:1px solid {line};padding:5px;}}
    """
