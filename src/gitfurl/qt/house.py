"""The house picture (gitfurl.qt.art) as a widget: faint before anything is built, a red
dashed outline after a failed run. With a name it is a picture a screen reader names, with how
far the build got as its description; without one it only decorates (the words beside it say
the same) and has an empty accessible name."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from gitfurl import theme
from gitfurl.qt import art, model


SMALL = 80  # below this side the settled picture is used: a lifted piece would be muddy


class HouseView(QWidget):
    """The house that builds as the run goes (gitfurl.qt.art); a failed run gets a red outline."""

    def __init__(self, side: int = 220, name: str = ""):
        super().__init__()
        self.house = model.House(1, True, faint=True)
        self.renderer = None
        self.setFocusPolicy(Qt.NoFocus)
        self.setAccessibleName(name)
        self.set_side(side)
        self.show_house(self.house)

    def set_side(self, side: int):
        self.setFixedSize(side, side)
        if self.renderer is not None:
            self.show_house(self.house)

    def show_house(self, house: model.House):
        self.house = house
        self.renderer = art.renderer(house.stage, house.plain or self.width() < SMALL)
        if self.accessibleName():
            self.setAccessibleDescription(house.label)
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(0.3 if self.house.faint else 1.0)
        if self.renderer is not None and self.renderer.isValid():
            self.renderer.render(p, QRectF(self.rect()))
        if self.house.failed:
            p.setOpacity(1.0)
            p.setPen(QPen(QColor(theme.WORKSHOP_RED), 3, Qt.DashLine))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(2, 2, -2, -2), 3, 3)
        p.end()
