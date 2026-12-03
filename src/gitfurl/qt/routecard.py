"""The route card on the Build page's Check step: "Unpack natively" and "Setup under
Wine/Proton" side by side, the chosen one marked. The words and decisions are
planview.route_card's (testable without Qt); this only lays them out. The columns stack when
the card is narrow or cannot fit both columns. Every text is plain text."""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QBoxLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from gitfurl import planview as core
from gitfurl.qt import access
from gitfurl.qt.common import label, mono_box, restyle
from gitfurl.qt.style import S

STACK_BELOW = 440  # stack below this width even when the headings would fit
METHOD_ROWS_SHOWN = core.CARD_METHODS_SCROLL  # the table's fixed height, in rows, when it scrolls
DETAIL_LINES = 3  # the details box's fixed height, in lines


class RouteCardView(QFrame):
    """The card. show_card(card) fills it from a planview.RouteCard (None hides it)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("routecard")
        self.card: core.RouteCard | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(S["xs"])
        self.cols = QBoxLayout(QBoxLayout.LeftToRight)
        self.cols.setSpacing(S["sm"])
        outer.addLayout(self.cols)

        self.native_state = label("", "routestate", wrap=False)
        self.native_col, nl, self.native_mark = self._column(core.CARD_NATIVE,
                                                             self.native_state)
        self.native_line = label("", "muted")
        nl.addWidget(self.native_line)
        # the methods' table: as tall as its rows, or (more than METHOD_ROWS_SHOWN) in a
        # scroll box of a fixed height
        self.methods_plain = QWidget()
        self.methods_holder = QVBoxLayout(self.methods_plain)
        self.methods_holder.setContentsMargins(0, 0, 0, 0)
        nl.addWidget(self.methods_plain)
        self.methods_scroll = access.name(QScrollArea(objectName="routemethods"),
                                          "Unsupported methods")
        self.methods_scroll.setWidgetResizable(True)
        self.methods_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        nl.addWidget(self.methods_scroll)
        self.methods_table: QWidget | None = None
        nl.addStretch(1)

        self.setup_col, sl, self.setup_mark = self._column(core.CARD_SETUP)
        self.setup_line = label("", "muted")
        sl.addWidget(self.setup_line)
        sl.addStretch(1)

        self.cols.addWidget(self.native_col, 1)
        self.cols.addWidget(self.setup_col, 1)
        # the full words (why native is not possible, or what the switch does): a fixed height
        self.details = access.name(mono_box("", DETAIL_LINES), "Route details")
        self.details.setObjectName("routedetails")
        outer.addWidget(self.details)
        self.method_labels: list[tuple[QLabel, QLabel]] = []
        self.hide()

    def _column(self, title: str, state: QLabel | None = None
                ) -> tuple[QFrame, QVBoxLayout, QLabel]:
        """An inset column: its title (and state) and the chosen mark on one row."""
        box = QFrame(objectName="inset")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(S["md"], S["xs"], S["md"], S["xs"])
        lay.setSpacing(2)
        head = QHBoxLayout()
        head.setSpacing(S["sm"])
        head.addWidget(label(title, "subtitle", wrap=False))
        if state is not None:
            head.addWidget(state)
        head.addStretch(1)
        mark = label("✓ " + core.CARD_CHOSEN, "routechosen", wrap=False)
        head.addWidget(mark)
        lay.addLayout(head)
        return box, lay, mark

    @property
    def stacked(self) -> bool:
        return self.cols.direction() == QBoxLayout.TopToBottom

    def fit(self, width: int | None = None) -> None:
        """Stack if the columns' current text and margins will not fit side by side."""
        width = self.width() if width is None else width
        minimum = (self.native_col.minimumSizeHint().width()
                   + self.setup_col.minimumSizeHint().width() + self.cols.spacing())
        stack = width < max(STACK_BELOW, minimum)
        self.cols.setDirection(QBoxLayout.TopToBottom if stack else QBoxLayout.LeftToRight)

    def event(self, event):
        if event.type() == QEvent.LayoutRequest and self.card is not None:
            self.fit()
        return super().event(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit(event.size().width())

    def show_card(self, card: core.RouteCard | None) -> None:
        self.card = card
        if card is None:
            self.hide()
            return
        native = card.chosen == "native"
        for col, mark, on in ((self.native_col, self.native_mark, native),
                              (self.setup_col, self.setup_mark, not native)):
            restyle(col, chosen="true" if on else "false")
            mark.setVisible(on)
        self.native_state.setText(card.native_state.capitalize())
        restyle(self.native_state, state={core.NATIVE_YES: "yes", core.NATIVE_NO: "no"}
                .get(card.native_state, "unchecked"))
        self.native_line.setText(card.native_line)
        self._fill_methods(card.methods)
        self.setup_line.setText(card.setup_line)
        self.details.setPlainText(card.details)
        self.details.setVisible(bool(card.details))
        self.show()
        self.fit()

    def _fill_methods(self, rows) -> None:
        if self.methods_table is not None:  # the last table goes; a new one is made
            old, self.methods_table = self.methods_table, None
            if self.methods_scroll.widget() is old:
                self.methods_scroll.takeWidget()
            old.hide()
            old.deleteLater()
        self.method_labels = []
        scroll = len(rows) > METHOD_ROWS_SHOWN
        self.methods_plain.setVisible(bool(rows) and not scroll)
        self.methods_scroll.setVisible(scroll)
        if not rows:
            return
        table = QWidget(objectName="advancedinner" if scroll else "methods")
        grid = QGridLayout(table)
        grid.setContentsMargins(S["xs"], S["xs"], S["xs"], S["xs"])
        grid.setHorizontalSpacing(S["md"])
        grid.setVerticalSpacing(2)
        for i, row in enumerate(rows):
            name = label(row.name or "—", "methodname", wrap=False)
            words = label(row.words)
            grid.addWidget(name, i, 0, Qt.AlignTop)
            grid.addWidget(words, i, 1)
            self.method_labels.append((name, words))
        grid.setColumnStretch(1, 1)
        self.methods_table = table
        if scroll:  # a fixed height; the other rows scroll
            self.methods_scroll.setWidget(table)
            line = self.fontMetrics().lineSpacing()
            self.methods_scroll.setFixedHeight((METHOD_ROWS_SHOWN + 1) * (line + 2)
                                               + 2 * S["xs"])
        else:
            self.methods_holder.addWidget(table)

    def texts(self) -> list[str]:
        """Every text the card shows now (for tests and the support report's view)."""
        out = [w.text() for w in self.findChildren(QLabel) if w.isVisibleTo(self)]
        if self.details.isVisibleTo(self):
            out.append(self.details.toPlainText())
        return out
