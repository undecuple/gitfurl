"""The house pictures for the booklet window: one per stage, settled ("-plain") or with the
new piece lifted. The files live in gitfurl/art/ and can be replaced by name."""
from __future__ import annotations

from pathlib import Path

ART = Path(__file__).resolve().parent.parent / "art"
STAGES = (1, 2, 3)


def house_file(stage: int, plain: bool = True) -> Path:
    """gitfurl/art/house-<stage>[-plain].svg; the stage is kept within 1 to 3."""
    stage = min(max(stage, STAGES[0]), STAGES[-1])
    return ART / f"house-{stage}{'-plain' if plain else ''}.svg"


def svg_data(stage: int, plain: bool = True) -> bytes:
    return house_file(stage, plain).read_bytes()


def renderer(stage: int, plain: bool = True):
    """A QSvgRenderer for the picture (None when the file cannot be read)."""
    from PySide6.QtCore import QByteArray
    from PySide6.QtSvg import QSvgRenderer

    try:
        return QSvgRenderer(QByteArray(svg_data(stage, plain)))
    except OSError:
        return None
