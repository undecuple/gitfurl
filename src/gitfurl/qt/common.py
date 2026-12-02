"""Small widget helpers every page of the Qt window uses."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QTextOption
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget

from gitfurl.qt.style import S, sizes

CONTENT_MAX = 1100  # the page's content is at most this wide, centred
BOX_LINES = 9  # the height of every scroll box, in lines


def plain(lab: QLabel) -> QLabel:
    """Show the text as it is: never as rich text. Installer names, Setup's messages, plan
    lines and log text are untrusted; as rich text `<b>` or `<img src=file:...>` would render
    (and could look like gitfurl's own words or Setup's buttons)."""
    lab.setTextFormat(Qt.PlainText)
    return lab


def label(text="", name=None, wrap=True) -> QLabel:
    lab = plain(QLabel(text))
    lab.setWordWrap(wrap)
    lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
    if name:
        lab.setObjectName(name)
    return lab


def mono_box(text: str, lines: int = BOX_LINES) -> QPlainTextEdit:
    """A read-only monospace box of a fixed height; long text scrolls, lines wrap at words."""
    box = QPlainTextEdit(text)
    box.setReadOnly(True)
    font = QFontDatabase.systemFont(QFontDatabase.FixedFont)
    font.setPixelSize(sizes()["mono"])
    box.setFont(font)
    box.setLineWrapMode(QPlainTextEdit.WidgetWidth)
    box.setWordWrapMode(QTextOption.WordWrap)
    box.ensurePolished()  # the stylesheet's monospace size decides the height
    box.setFixedHeight(box.fontMetrics().lineSpacing() * lines + 14)
    return box


def restyle(widget, **props) -> None:
    for key, value in props.items():
        widget.setProperty(key, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def clear(layout) -> None:
    """Remove and delete every item of a layout now (hidden at once, deleted later)."""
    while layout.count():
        item = layout.takeAt(0)
        if item.widget() is not None:
            item.widget().hide()
            item.widget().deleteLater()
        elif item.layout() is not None:
            clear(item.layout())


def scroll_page(title: str, lead: str = "") -> tuple[QWidget, QVBoxLayout]:
    """A rail page: a scroll area with a centred column, its title and a short lead. Returns
    the page and the column's layout."""
    scroll = QScrollArea(objectName="pagescroll")
    scroll.setFocusPolicy(Qt.NoFocus)  # Tab goes to the page's controls; the page follows
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    body = QWidget(objectName="page")
    centre = QHBoxLayout(body)
    centre.setContentsMargins(S["xl"], S["xl"], S["xl"], S["lg"])
    column = QWidget(objectName="page")
    column.setMaximumWidth(CONTENT_MAX)
    centre.addWidget(column, 1)
    lay = QVBoxLayout(column)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(S["md"])
    lay.addWidget(label(title, "pagetitle"))
    if lead:
        lay.addWidget(label(lead, "lead"))
    scroll.setWidget(body)
    return scroll, lay
