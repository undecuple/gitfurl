"""Small building blocks drawn in the house art's isometric style: a block with one or two
round knobs on top, in one colour. Used as the plan sections' and the rail's markers; the
colour is always beside a word, never the only cue."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QWidget

from gitfurl import theme

BAND = (theme.WORKSHOP_BLUE, theme.WORKSHOP_LIME, theme.WORKSHOP_YELLOW, theme.WORKSHOP_ORANGE,
        theme.WORKSHOP_RED)  # the rail's band of block colours


def paint_block(p: QPainter, s: float, color: QColor, knobs: int = 2, mark: str = "",
                font: QFont | None = None, outline: str = theme.CHARCOAL) -> None:
    """One knobbed block in an `s` by `s` square at the painter's origin."""
    p.setRenderHint(QPainter.Antialiasing)
    d = s * 0.22  # the depth of the isometric top and side
    knob_h = s * 0.12
    x0, y0 = 1.0, knob_h + 1.5
    w = s - d - 2.5
    h = s - y0 - d - 1.5
    ink = QPen(QColor(outline), 1)
    ink.setJoinStyle(Qt.RoundJoin)
    p.setPen(ink)
    top = QPolygonF([QPointF(x0, y0 + d), QPointF(x0 + d, y0), QPointF(x0 + d + w, y0),
                     QPointF(x0 + w, y0 + d)])
    front = QRectF(x0, y0 + d, w, h)
    side = QPolygonF([QPointF(x0 + w, y0 + d), QPointF(x0 + w + d, y0),
                      QPointF(x0 + w + d, y0 + h), QPointF(x0 + w, y0 + d + h)])
    p.setBrush(color.darker(125))
    p.drawPolygon(side)
    p.setBrush(color)
    p.drawRect(front)
    p.setBrush(color.lighter(118))
    p.drawPolygon(top)
    # knobs: a short cylinder on the top face (its side, then its lit top)
    rx, ry = w * 0.17, d * 0.36
    for f in ([0.5] if knobs <= 1 else [0.3, 0.7]):
        cx = x0 + d / 2 + w * f
        cy = y0 + d / 2
        p.setBrush(color.darker(115))
        p.drawRect(QRectF(cx - rx, cy - knob_h, 2 * rx, knob_h))
        p.drawEllipse(QPointF(cx, cy), rx, ry)
        p.setPen(Qt.NoPen)
        p.drawRect(QRectF(cx - rx + 0.5, cy - knob_h, 2 * rx - 1, knob_h))
        p.setPen(ink)
        p.setBrush(color.lighter(125))
        p.drawEllipse(QPointF(cx, cy - knob_h), rx, ry)
    if mark:
        f = QFont(font) if font is not None else QFont()
        f.setBold(True)
        f.setPixelSize(max(8, round(h * 0.85)))
        p.setFont(f)
        p.drawText(front, Qt.AlignCenter, mark)


def block_pixmap(color: str, knobs: int = 2, size: int = 22, ratio: float = 2.0,
                 outline: str = theme.CHARCOAL) -> QPixmap:
    """A knobbed block as a pixmap (for a button's icon), drawn at `ratio` for sharp edges."""
    pm = QPixmap(round(size * ratio), round(size * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    paint_block(p, size, QColor(color), knobs, outline=outline)
    p.end()
    return pm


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
        paint_block(p, self.side, self.color, self.knobs, self.mark, self.font())
        p.end()


class BlockBand(QWidget):
    """A thin row of flat blocks in the workshop colours, each with two small knobs."""

    def __init__(self, height: int = 10, parent=None):
        super().__init__(parent)
        self.setFixedHeight(height + 3)

    def paintEvent(self, _event):  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        n = len(BAND) * 2
        w = self.width() / n
        knob = 3.0
        for i in range(n):
            color = QColor(BAND[i % len(BAND)])
            x = i * w
            p.setBrush(color)
            p.drawRect(QRectF(x, knob, w - 1, self.height() - knob))
            p.setBrush(color.lighter(125))
            for f in (0.3, 0.7):
                p.drawRoundedRect(QRectF(x + w * f - 2.5, 0, 5, knob + 1), 1.5, 1.5)
        p.end()
