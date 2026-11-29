"""Original interlocking construction model for the instruction manual and branding.

Coordinates are stud pitches, with a consistent orthographic isometric projection.
A brick is 1.2 pitches tall; a plate is 0.4. The painter draws bottom to top and
omits studs hidden by the next layer.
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
    window: bool = False
    terminal: bool = False


# Legacy cover illustration: retain the original artwork until the branding pass.
MODEL = (
    Brick(0, 0, 0, 10, 8, 0.4, theme.BRICK_MINT),
    Brick(1, 1, 0.4, 8, 6, 0.4, theme.CREAM),
    Brick(1, 1, 0.8, 8, 1, 1.2, theme.SUNSHINE),
    Brick(1, 2, 0.8, 1, 4, 1.2, theme.SUNSHINE),
    Brick(8, 2, 0.8, 1, 4, 1.2, theme.SUNSHINE),
    Brick(1, 6, 0.8, 3, 1, 1.2, theme.SUNSHINE),
    Brick(4, 6, 0.8, 2, 1, 1.2, theme.LAVENDER),
    Brick(6, 6, 0.8, 3, 1, 1.2, theme.SUNSHINE),
    Brick(1, 1, 2, 8, 1, 1.2, theme.CREAM),
    Brick(1, 2, 2, 1, 4, 1.2, theme.CREAM),
    Brick(8, 2, 2, 1, 1, 1.2, theme.SUNSHINE),
    Brick(8, 3, 2, 1, 2, 1.2, theme.SKY_BLUE, True),
    Brick(8, 5, 2, 1, 1, 1.2, theme.SUNSHINE),
    Brick(1, 6, 2, 1, 1, 1.2, theme.SUNSHINE),
    Brick(2, 6, 2, 2, 1, 1.2, theme.SKY_BLUE, True),
    Brick(4, 6, 2, 2, 1, 1.2, theme.LAVENDER),
    Brick(6, 6, 2, 2, 1, 1.2, theme.SKY_BLUE, True),
    Brick(8, 6, 2, 1, 1, 1.2, theme.SUNSHINE),
    Brick(1, 1, 3.2, 8, 1, 1.2, theme.SUNSHINE),
    Brick(1, 2, 3.2, 1, 4, 1.2, theme.SUNSHINE),
    Brick(8, 2, 3.2, 1, 4, 1.2, theme.CREAM),
    Brick(1, 6, 3.2, 4, 1, 1.2, theme.CREAM),
    Brick(5, 6, 3.2, 4, 1, 1.2, theme.CREAM),
    Brick(1, 1, 4.4, 8, 6, 0.4, theme.BRICK_CORAL),
    Brick(1, 2, 4.8, 8, 4, 0.4, theme.BRICK_CORAL),
    Brick(1, 3, 5.2, 8, 2, 0.4, theme.TANGERINE),
    Brick(7, 3, 5.6, 1, 1, 1.2, theme.LAVENDER),
    Brick(7, 3, 6.8, 1, 1, 0.4, theme.CREAM),
)
# Five instruction-book illustrations; these are not installation percentages.
MILESTONES = (1, 2, 23, 26, 28)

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
WIDTH, HEIGHT = 340, 260
UNIT = 18


def project(x, y, z):
    return 153 + (x - y) * UNIT * .8660254, 85 + (x + y) * UNIT * .5 - z * UNIT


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
    for b in sorted(pieces, key=lambda b: (b.z, b.x + b.y)):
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
        # Inset frames and mullions make glazing readable even at small sizes.
        if b.window:
            glass = "#FFE8A4" if lit and count >= len(model) else "#C9E8F4"
            front = b.w > b.d
            lo, hi = (x0, x1) if front else (y0, y1)
            for pane in range(2):
                a = lo + (hi-lo)*pane/2 + .10
                e = lo + (hi-lo)*(pane+1)/2 - .10
                bottom, upper = z0+.12, z1-.12
                corners = ((a, bottom), (e, bottom), (e, upper), (a, upper))
                polygon([p(u, y1, v) if front else p(x1, u, v)
                         for u, v in corners], glass, "#466B82")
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
        # The door spans two courses; a small handle distinguishes it from a window.
        if b.color == theme.LAVENDER and b.y == 6 and b.z == 2:
            cx, cy = p(x1-.24, y1, z0+.35)
            ellipse(cx, cy, 2.1, 2.1, theme.SAND, "#755D3D")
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


def svg_group(count, background=theme.PAPER, *, lit=False, palette=None, model=MODEL):
    """Serialize the same scene for generated SVG artwork."""
    out = []
    for kind, points, fill, outline in scene(count, background, lit=lit, palette=palette, model=model):
        stroke = f' stroke="{outline}" stroke-width=".7" stroke-linejoin="round"' if outline else ""
        if kind == "polygon":
            coords = " ".join(f"{points[i]:.2f},{points[i+1]:.2f}"
                              for i in range(0, len(points), 2))
            out.append(f'<polygon points="{coords}" fill="{fill}"{stroke}/>')
        else:
            x, y, x1, y1 = points
            out.append(f'<ellipse cx="{(x+x1)/2:.2f}" cy="{(y+y1)/2:.2f}" '
                       f'rx="{(x1-x)/2:.2f}" ry="{(y1-y)/2:.2f}" fill="{fill}"{stroke}/>')
    return "".join(out)
