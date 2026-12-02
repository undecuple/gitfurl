"""Small knobbed blocks (gitfurl.blockicons) as Qt widgets and pixmaps: the plan sections' and
Settings groups' markers, the rail's tab icons, the needed box's blocks and the rail's band.
The colour is always beside a word, never the only cue, so the blocks are decorative: an
empty accessible name, and no keyboard focus."""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QWidget

from gitfurl import blockicons, theme
from gitfurl.qt.access import decorative

SHAPES = {1: (2, 1), 2: (2, 2)}  # knobs: the block's knobs across and deep


def renderer(color: str, knobs: int = 2, size: int = 24) -> QSvgRenderer:
    w, d = SHAPES.get(knobs, SHAPES[2])
    return QSvgRenderer(QByteArray(blockicons.block_svg(color, w, d, 1.3, size).encode()))


def block_pixmap(color: str, knobs: int = 2, size: int = 22, ratio: float = 2.0) -> QPixmap:
    """A knobbed block as a pixmap (for a button's icon), drawn at `ratio` for sharp edges."""
    pm = QPixmap(round(size * ratio), round(size * ratio))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    renderer(color, knobs, size).render(p, QRectF(0, 0, size, size))
    p.end()
    return pm


class KnobBlock(QWidget):
    """A block of `color` with 2 (knobs=1) or 2x2 (knobs=2) round knobs; `mark` (one
    character, such as "!") is drawn on its front face."""

    def __init__(self, color: str, knobs: int = 2, mark: str = "", size: int = 24,
                 parent=None):
        super().__init__(parent)
        self.color = color
        self.knobs = knobs
        self.mark = mark
        self.side = size
        self.svg = renderer(color, knobs, size)
        self.setFixedSize(QSize(size, size))
        self.setAttribute(Qt.WA_TranslucentBackground)
        decorative(self)

    def paintEvent(self, _event):  # noqa: N802 - Qt's name
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self.svg.render(p, QRectF(self.rect()))
        if self.mark:
            font = QFont(self.font())
            font.setBold(True)
            font.setPixelSize(max(8, round(self.side * 0.42)))
            p.setFont(font)
            p.setPen(QColor(theme.CHARCOAL))
            s = self.side
            p.drawText(QRectF(s * 0.12, s * 0.48, s * 0.42, s * 0.4), Qt.AlignCenter, self.mark)
        p.end()


class BlockBand(QWidget):
    """A row of knobbed plates in the workshop colours, seen from the front: the rail's top."""

    def __init__(self, height: int = 18, parent=None):
        super().__init__(parent)
        self.band_h = height
        self.setFixedHeight(height)
        self.svg = None
        decorative(self)

    def resizeEvent(self, event):  # noqa: N802 - Qt's name
        super().resizeEvent(event)
        self.svg = QSvgRenderer(QByteArray(
            blockicons.band_svg(max(1, self.width()), self.band_h).encode()))

    def paintEvent(self, _event):  # noqa: N802 - Qt's name
        if self.svg is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        self.svg.render(p, QRectF(self.rect()))
        p.end()
