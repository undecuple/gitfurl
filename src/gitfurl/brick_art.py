"""Original interlocking construction model for the instruction manual and branding.

Coordinates are stud pitches, with a consistent orthographic isometric projection.
A brick is 1.2 pitches tall; a plate is 0.4. The painter orders non-overlapping
volumes from far to near and omits studs hidden by the next layer.
"""
from __future__ import annotations

from dataclasses import dataclass

from gitfurl import theme


# Decorative only: used by Workshop art, never by controls or status indicators.
BRICK_RED, BRICK_YELLOW, BRICK_BLUE, BRICK_ORANGE, BRICK_LIME = (
    theme.WORKSHOP_RED, theme.WORKSHOP_YELLOW, theme.WORKSHOP_BLUE,
    theme.WORKSHOP_ORANGE, theme.WORKSHOP_LIME)
WORKSHOP_COLORS = (BRICK_RED, BRICK_YELLOW, BRICK_BLUE, BRICK_ORANGE, BRICK_LIME)
WORKSHOP_PALETTE = {
    theme.BRICK_CORAL: BRICK_RED,
    theme.TANGERINE: "#F35A48",
    theme.SUNSHINE: BRICK_YELLOW,
    theme.SKY_BLUE: BRICK_BLUE,
    theme.LAVENDER: BRICK_ORANGE,
    theme.BRICK_MINT: BRICK_LIME,
}


@dataclass(frozen=True)
class Brick:
    x: int
    y: int
    z: float
    w: int
    d: int
    h: float
    color: str
    terminal: bool = False


# Installer console: each piece is on an integer stud grid and plate-height layer.
# The dark terminal face is a printed brick, not a floating screen or a house.
APP_MODEL = (
    Brick(0, 0, 0, 10, 8, 0.4, theme.WORKSHOP_LIME),
    Brick(0, 0, 0.4, 2, 6, 1.2, theme.WORKSHOP_RED),
    Brick(8, 0, 0.4, 2, 6, 1.2, theme.WORKSHOP_RED),
    Brick(2, 0, 0.4, 6, 2, 1.2, theme.WORKSHOP_YELLOW),
    Brick(2, 4, 0.4, 2, 2, 1.2, theme.WORKSHOP_ORANGE),
    Brick(6, 4, 0.4, 2, 2, 1.2, theme.WORKSHOP_ORANGE),
    Brick(4, 4, 0.4, 2, 2, 0.4, theme.CREAM),
    Brick(3, 0, 1.6, 4, 2, 1.2, theme.WORKSHOP_BLUE),
    Brick(3, 0, 2.8, 4, 2, 1.2, theme.WORKSHOP_BLUE, terminal=True),
    Brick(3, 0, 4, 4, 2, 0.4, theme.WORKSHOP_BLUE),
)
APP_MILESTONES = (1, 4, 7, 8, 10)
# Both application and branding use exactly the same parts and stage order.
MODEL = APP_MODEL
MILESTONES = APP_MILESTONES
WIDTH, HEIGHT = 340, 260
UNIT = 18


def project(x, y, z):
    return 153 + (x - y) * UNIT * .8660254, 85 + (x + y) * UNIT * .5 - z * UNIT


def _behind(a, b):
    """True when a is unambiguously behind b along the projection's viewing ray.

    The ray points toward increasing x, y and z. Opposing separating axes
    imply that the volumes cannot occlude one another along that ray.
    """
    axes = ((a.x, a.x + a.w, b.x, b.x + b.w),
            (a.y, a.y + a.d, b.y, b.y + b.d),
            (a.z, a.z + a.h, b.z, b.z + b.h))
    far = any(a_end <= b_start + 1e-8 for _, a_end, b_start, _ in axes)
    near = any(b_end <= a_start + 1e-8 for a_start, _, _, b_end in axes)
    return far and not near


def paint_order(pieces):
    """Stable topological painter order; assembly order breaks unrelated ties."""
    remaining = list(pieces)
    while remaining:
        for i, brick in enumerate(remaining):
            if not any(_behind(other, brick) for other in remaining if other is not brick):
                yield remaining.pop(i)
                break
        else:
            raise ValueError("brick model has an ambiguous painter cycle")


def scene(count, background=theme.PAPER, *, lit=False, palette=None, model=MODEL):
    """Return simple vector primitives, with realistic raised cylindrical studs."""
    pieces = model[:max(0, min(len(model), count))]
    shapes = []

    def polygon(points, fill, outline=""):
        shapes.append(("polygon", tuple(n for p in points for n in p), fill, outline))

    def ellipse(cx, cy, rx, ry, fill, outline=""):
        shapes.append(("oval", (cx-rx, cy-ry, cx+rx, cy+ry), fill, outline))

    for rx, ry, mix in ((143, 14, .055), (123, 10, .065), (99, 7, .07)):
        ellipse(170, 240, rx, ry, theme.mix(background, theme.CHARCOAL, mix))
    if not pieces:
        polygon([project(x, y, 0) for x, y in ((0, 0), (10, 0), (10, 8), (0, 8))],
                theme.mix(background, theme.PAPER_BORDER, .2), theme.PAPER_BORDER)
        return shapes
    for b in paint_order(pieces):
        g = .025
        x0, y0, x1, y1 = b.x+g, b.y+g, b.x+b.w-g, b.y+b.d-g
        z0, z1 = b.z, b.z+b.h
        p = project
        color = palette.get(b.color, b.color) if palette else b.color
        edge = theme.mix(color, theme.CHARCOAL, .32)
        top = theme.mix(color, "#FFFFFF", .12)
        polygon([p(x0, y1, z0), p(x1, y1, z0), p(x1, y1, z1), p(x0, y1, z1)],
                theme.mix(color, theme.CHARCOAL, .10), edge)
        polygon([p(x1, y0, z0), p(x1, y1, z0), p(x1, y1, z1), p(x1, y0, z1)],
                theme.mix(color, theme.CHARCOAL, .30), edge)
        polygon([p(x0, y0, z1), p(x1, y0, z1), p(x1, y1, z1), p(x0, y1, z1)], top, edge)
        if b.terminal:
            # A printed inset panel on a standard brick face.
            y = y1 + .001
            polygon([p(x0+.24, y, z0+.15), p(x1-.24, y, z0+.15),
                     p(x1-.24, y, z1-.15), p(x0+.24, y, z1-.15)],
                    theme.CHARCOAL, theme.SELECTION_INK)
            ink = theme.CREAM if lit and count >= len(model) else theme.PAPER_BORDER
            polygon([p(x0+.65, y, z0+.9), p(x0+1.35, y, z0+.6),
                     p(x0+.65, y, z0+.3), p(x0+.65, y, z0+.46),
                     p(x0+1.03, y, z0+.6), p(x0+.65, y, z0+.74)], ink)
            polygon([p(x0+1.7, y, z0+.3), p(x0+2.5, y, z0+.3),
                     p(x0+2.5, y, z0+.42), p(x0+1.7, y, z0+.42)], ink)
        studs = ((i, j) for i in range(b.x, b.x+b.w) for j in range(b.y, b.y+b.d))
        for i, j in sorted(studs, key=lambda ij: sum(ij)):
            if any(abs(other.z-z1) < .01 and other.x <= i < other.x+other.w
                   and other.y <= j < other.y+other.d for other in pieces):
                continue
            cx, cy = p(i+.5, j+.5, z1)
            rx, ry, h = UNIT*.30, UNIT*.15, UNIT*.19
            side = theme.mix(color, theme.CHARCOAL, .19)
            ellipse(cx, cy+.8, rx+.5, ry+.3, theme.mix(color, theme.CHARCOAL, .25))
            ellipse(cx, cy, rx, ry, side, edge)
            polygon([(cx-rx, cy-h), (cx+rx, cy-h), (cx+rx, cy), (cx-rx, cy)], side)
            ellipse(cx, cy-h, rx, ry, top, edge)
            ellipse(cx-.8, cy-h-.8, rx*.66, ry*.48, theme.mix(top, "#FFFFFF", .15))
    return shapes


def draw_canvas(canvas, count, *, lit=False):
    """Fit the same scene to a Tk widget, without image dependencies."""
    width, height = max(1, canvas.winfo_width()), max(1, canvas.winfo_height())
    scale = min(width/WIDTH, height/HEIGHT)
    ox, oy = (width-WIDTH*scale)/2, (height-HEIGHT*scale)/2
    canvas.delete("all")
    for kind, points, fill, outline in scene(
            count, theme.WORKSHOP_STAGE, lit=lit, model=APP_MODEL):
        coords = [v*scale+(ox if i % 2 == 0 else oy) for i, v in enumerate(points)]
        draw = canvas.create_polygon if kind == "polygon" else canvas.create_oval
        draw(*coords, fill=fill, outline=outline, width=max(.5, scale*.7))


def _decimal(value):
    """Fixed two decimals, with a stable tie rule for generated vectors."""
    units = int(value * 100 + .500000001)
    return f"{units // 100}.{units % 100:02d}"


def svg_group(count, background=theme.PAPER, *, lit=False, palette=None, model=MODEL):
    """Serialize the same scene for generated SVG artwork."""
    out = []
    for kind, points, fill, outline in scene(count, background, lit=lit, palette=palette, model=model):
        stroke = f' stroke="{outline}" stroke-width=".7" stroke-linejoin="round"' if outline else ""
        if kind == "polygon":
            coords = " ".join(f"{_decimal(points[i])},{_decimal(points[i+1])}"
                              for i in range(0, len(points), 2))
            out.append(f'<polygon points="{coords}" fill="{fill}"{stroke}/>')
        else:
            x, y, x1, y1 = points
            out.append(f'<ellipse cx="{_decimal((x+x1)/2)}" cy="{_decimal((y+y1)/2)}" '
                       f'rx="{_decimal((x1-x)/2)}" ry="{_decimal((y1-y)/2)}" '
                       f'fill="{fill}"{stroke}/>')
    return "".join(out)
