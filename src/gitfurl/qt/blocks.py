"""Small building blocks drawn in the house art's isometric style: a block with one or two
round knobs on top, in one colour. Used as the plan sections' and the rail's markers; the
colour is always beside a word, never the only cue."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from gitfurl import theme


class KnobBlock(QWidget):
    """A block of `color` with `knobs` (1 or 2) round knobs; `mark` (one character, such as
    "!") is drawn on its front face."""

    def __init__(self, color: str, knobs: int = 2, mark: str = "", size: int = 24,
                 parent=None):
        super().__init__(parent)
        self.color = QColor(color)
        self.knobs = max(1, min(2, knobs))
        self.mark = mark
        self.side = size
        self.setFixedSize(QSize(size, size))
        self.setAttribute(Qt.WA_TranslucentBackground)

    def set_color(self, color: str) -> None:
        self.color = QColor(color)
        self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        s = self.side
        d = s * 0.22  # the depth of the isometric top and side
        knob_h = s * 0.12
        x0, y0 = 1.0, knob_h + 1.5
        w = s - d - 2.5
        h = s - y0 - d - 1.5
        ink = QPen(QColor(theme.CHARCOAL), 1)
        ink.setJoinStyle(Qt.RoundJoin)
        p.setPen(ink)
        top = QPolygonF([QPointF(x0, y0 + d), QPointF(x0 + d, y0), QPointF(x0 + d + w, y0),
                         QPointF(x0 + w, y0 + d)])
        front = QRectF(x0, y0 + d, w, h)
        side = QPolygonF([QPointF(x0 + w, y0 + d), QPointF(x0 + w + d, y0),
                          QPointF(x0 + w + d, y0 + h), QPointF(x0 + w, y0 + d + h)])
        p.setBrush(self.color.darker(125))
        p.drawPolygon(side)
        p.setBrush(self.color)
        p.drawRect(front)
        p.setBrush(self.color.lighter(118))
        p.drawPolygon(top)
        # knobs: a short cylinder on the top face (its side, then its lit top)
        rx, ry = w * 0.17, d * 0.36
        centres = ([0.5] if self.knobs == 1 else [0.3, 0.7])
        for f in centres:
            cx = x0 + d / 2 + w * f
            cy = y0 + d / 2
            p.setBrush(self.color.darker(115))
            p.drawRect(QRectF(cx - rx, cy - knob_h, 2 * rx, knob_h))
            p.drawEllipse(QPointF(cx, cy), rx, ry)
            p.setPen(Qt.NoPen)
            p.drawRect(QRectF(cx - rx + 0.5, cy - knob_h, 2 * rx - 1, knob_h))
            p.setPen(ink)
            p.setBrush(self.color.lighter(125))
            p.drawEllipse(QPointF(cx, cy - knob_h), rx, ry)
        if self.mark:
            font = QFont(self.font())
            font.setBold(True)
            font.setPixelSize(max(8, round(h * 0.85)))
            p.setFont(font)
            p.drawText(front, Qt.AlignCenter, self.mark)
        p.end()
