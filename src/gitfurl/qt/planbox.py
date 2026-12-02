"""The approval's plan box: labelled sections (planview.plan_sections) in a fixed-height scroll
area. Each section has a small knobbed block and a bold word; under it one short sentence per
line. Text stays charcoal; only the blocks carry colour. Details (the technical lines) are
last and collapsed, in the small monospace style."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase, QTextOption
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from gitfurl import theme
from gitfurl.qt.blocks import KnobBlock
from gitfurl.qt.access import name as a11y_name
from gitfurl.qt.common import plain
from gitfurl.qt.style import S, sizes

BLOCKS = {  # kind: (colour, knobs, mark)
    "what": (theme.WORKSHOP_BLUE, 2, ""),
    "where": (theme.FOREST_SLATE, 2, ""),
    "skipped": (theme.PAPER_BORDER, 1, ""),
    "check": (theme.WORKSHOP_YELLOW, 1, "!"),
    "details": (theme.PAPER_BORDER, 1, ""),
}
LINES = 9  # lines of body text the box shows before it scrolls


class FitText(QTextEdit):
    """Read-only text that is as tall as its wrapped text (no scroll bar of its own); long
    words such as paths break anywhere instead of widening the box."""

    def __init__(self, text: str):
        super().__init__()
        self.setObjectName("plandetails")
        self.setReadOnly(True)
        self.setPlainText(text)
        font = QFontDatabase.systemFont(QFontDatabase.FixedFont)
        font.setPixelSize(sizes()["mono"])
        self.setFont(font)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.NoFrame)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)

    def _fit(self, *_a):
        self.setFixedHeight(round(self.document().size().height()) + 4)

    def resizeEvent(self, event):  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self.document().setTextWidth(self.viewport().width())
        self._fit()


class PlanView(QScrollArea):
    def __init__(self, sections, parent=None):
        super().__init__(parent)
        self.setObjectName("planbox")
        self.setFocusPolicy(Qt.StrongFocus)  # the keys scroll the plan (its lines are text)
        self.sections = list(sections)
        a11y_name(self, "The plan", " ".join(s.title for s in self.sections))
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("planinner")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.titles: dict[str, QLabel] = {}
        self.items: dict[str, list[QLabel]] = {}
        self.details: FitText | None = None
        self.details_toggle: QToolButton | None = None
        for i, sec in enumerate(self.sections):
            box = QWidget()
            box.setObjectName("plansection")
            box.setProperty("zebra", "odd" if i % 2 else "even")
            box.setProperty("first", "true" if i == 0 else "false")
            col = QVBoxLayout(box)
            col.setContentsMargins(S["md"], S["sm"] + 2, S["md"], S["sm"] + 2)
            col.setSpacing(S["xs"] + 2)
            head = QHBoxLayout()
            head.setSpacing(S["sm"])
            colour, knobs, mark = BLOCKS.get(sec.kind, BLOCKS["details"])
            head.addWidget(KnobBlock(colour, knobs, mark, 26))
            if sec.kind == "details":
                toggle = QToolButton()
                toggle.setObjectName("plantoggle")
                toggle.setText(f"{sec.title} (show)")
                toggle.setCheckable(True)
                toggle.setCursor(Qt.PointingHandCursor)
                toggle.toggled.connect(self.show_details)
                head.addWidget(toggle)
                self.details_toggle = toggle
            else:
                title = plain(QLabel(sec.title))
                title.setObjectName("plantitle")
                head.addWidget(title)
                self.titles[sec.kind] = title
            head.addStretch(1)
            col.addLayout(head)
            if sec.kind == "details":
                self.details = a11y_name(FitText("\n".join(sec.lines)), "Details of the plan")
                self.details.hide()
                col.addWidget(self.details)
            else:
                self.items[sec.kind] = []
                for line in sec.lines:
                    row = QHBoxLayout()
                    row.setSpacing(S["sm"])
                    row.setContentsMargins(S["xs"] + 2, 0, 0, 0)
                    dot = plain(QLabel("•"))
                    dot.setObjectName("planitem")
                    dot.setAlignment(Qt.AlignTop)
                    text = plain(QLabel(line))  # plan lines hold installer text
                    text.setObjectName("planitem")
                    text.setWordWrap(True)
                    text.setTextInteractionFlags(Qt.TextSelectableByMouse)
                    row.addWidget(dot)
                    row.addWidget(text, 1)
                    col.addLayout(row)
                    self.items[sec.kind].append(text)
            lay.addWidget(box)
        lay.addStretch(1)
        self.setWidget(inner)
        inner.ensurePolished()
        self.setFixedHeight(inner.fontMetrics().lineSpacing() * LINES + 8 * S["md"])

    def show_details(self, on: bool) -> None:
        if self.details is None:
            return
        self.details.setVisible(on)
        self.details_toggle.setText(f"Details ({'hide' if on else 'show'})")

    def toPlainText(self) -> str:  # noqa: N802 - the same name as the text boxes'
        """Every section as plain text: headings, then their lines."""
        out = []
        for sec in self.sections:
            out.append(sec.title)
            out += [("  " + ln) if sec.kind == "details" else f"  - {ln}" for ln in sec.lines]
        return "\n".join(out)
