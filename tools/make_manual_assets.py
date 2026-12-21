#!/usr/bin/env python3
"""Generate the README banner, social preview, icon and Project Facts as SVG.
Use --png for raster exports (resvg, magick).

The artwork reads like a building-instruction booklet page: one flat page, a large
light step number per step, a small white "needed" box with counts, a thin red outline
around what a step adds, hollow arrows between stages and a thin progress bar with a
page number along the bottom. The subject is gitfurl's own: a house assembled in
gitfurl's stages. The prefix is the foundation, the game's files are the walls, and the
roof with an open door means it is ready to play. Colours come only from gitfurl.theme.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from gitfurl import theme as t
from gitfurl.pixelfont import BIG

ROOT = Path(__file__).resolve().parent.parent
FONT = "DejaVu Sans, Liberation Sans, sans-serif"
BRAND_FONT = "'DejaVu Sans', 'Liberation Sans', sans-serif"

# Booklet roles, all taken from the palette.
PAGE = t.PAPER            # the one flat page
BOX = t.PAPER_INPUT       # white boxes
INK = t.CHARCOAL          # thin borders, pictogram outlines, headings
BODY = t.PAPER_TEXT       # running text
NUMBER = t.PAPER_MUTED    # step numbers and page numbers
RULE = t.PAPER_BORDER     # thin rules and the progress track
NEW = t.WORKSHOP_RED      # outline of what a step adds
PROGRESS = t.FOREST_SLATE
# One accent per house part; WORKSHOP_RED is kept for the "what's new" outlines.
INSTALLER = t.WORKSHOP_BLUE    # the installer and its archives
FOUNDATION = t.FOREST_SLATE    # the prefix: the foundation and the prefix folder
WALLS = (t.WORKSHOP_BLUE, t.WORKSHOP_LIME)  # the game's files going in
TICK = t.WORKSHOP_LIME         # the plan's ticks
ROOF = t.WORKSHOP_ORANGE
DOOR = t.WORKSHOP_YELLOW       # the open door: ready to play
START = t.WORKSHOP_ORANGE      # the play triangle in the window
TOTAL_PAGES = 2           # the cover (banner, social preview) and Project Facts


def text(x, y, value, size, ink=BODY, weight=400, anchor="start", heading=False):
    family = "'Exo 2'" if heading else "'Open Sans'"
    pos = "" if anchor == "start" else f' text-anchor="{anchor}"'
    return (f'<text x="{x:g}" y="{y:g}" font-size="{size:g}" font-weight="{weight}" '
            f'font-family="{family}, {BRAND_FONT}" fill="{ink}"{pos}>{escape(value)}</text>')


def svg(w, h, title, body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
            f'width="{w}" height="{h}" role="img" aria-labelledby="title" '
            f'font-family="{FONT}"><title id="title">{escape(title)}</title>{body}</svg>\n')


def rect(x, y, w, h, fill, stroke=None, width=1.5):
    edge = f' stroke="{stroke}" stroke-width="{width:g}"' if stroke else ""
    return (f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" '
            f'fill="{fill}"{edge}/>')


def outline(x, y, w, h, colour=NEW, width=2):
    """A thin square-cornered outline: red marks what the step adds."""
    return rect(x, y, w, h, "none", colour, width)


# --- Pictograms: drawn in a 100 x 100 unit square, placed with place() -----------------

def place(x, y, size, body):
    return f'<g transform="translate({x:g} {y:g}) scale({size / 100:g})">{body}</g>'


def _stroke(size):
    """Unit-space width that renders as about 1.5 px at this size."""
    return f'stroke="{INK}" stroke-width="{1.5 * 100 / size:.3g}" stroke-linejoin="miter"'


def installer(size):
    """The installer the user already has: a file with a label band."""
    s = _stroke(size)
    return (f'<path d="M18 4H62L82 24V96H18Z" fill="{BOX}" {s}/>'
            f'<path d="M62 4V24H82" fill="{RULE}" {s}/>'
            f'<rect x="18" y="40" width="64" height="20" fill="{INSTALLER}" {s}/>'
            f'<rect x="28" y="70" width="44" height="5" fill="{RULE}"/>'
            f'<rect x="28" y="81" width="30" height="5" fill="{RULE}"/>')


def archive(size):
    """An archive that travels with the installer: a smaller file with a zip line."""
    s = _stroke(size)
    teeth = "".join(f'<rect x="{46 if i % 2 else 50}" y="{12 + i * 8}" width="4" height="8" '
                    f'fill="{INK}"/>' for i in range(8))
    return f'<rect x="26" y="4" width="48" height="92" fill="{INSTALLER}" {s}/>{teeth}'


def prefix(size):
    """The prefix: a dedicated folder for this installer."""
    s = _stroke(size)
    return (f'<path d="M6 18H40L48 28H94V90H6Z" fill="{FOUNDATION}" {s}/>'
            f'<path d="M6 36H94" fill="none" {s}/>')


def plan(size, new_row=None):
    """The plan: a sheet of ticked lines. new_row gets the red outline."""
    s = _stroke(size)
    out = [f'<rect x="14" y="4" width="72" height="92" fill="{BOX}" {s}/>']
    for i in range(3):
        y = 18 + i * 26
        out.append(f'<rect x="24" y="{y}" width="14" height="14" fill="{BOX}" {s}/>')
        out.append(f'<path d="M27 {y + 7}l4 4l6 -9" fill="none" stroke="{TICK}" '
                   f'stroke-width="{4 * 100 / size:.3g}"/>')
        out.append(f'<rect x="44" y="{y + 5}" width="{32 - i * 6}" height="5" fill="{NUMBER}"/>')
    if new_row is not None:
        y = 18 + new_row * 26
        out.append(outline(19, y - 5, 62, 24, width=2 * 100 / size))
    return "".join(out)


# --- The house: chunky blocks in simple 30-degree isometric ------------------------------
# World units: x runs right-back, y left-front, z up. A block shows three faces: the lit
# top (the colour mixed 35 % toward PAPER_INPUT), the front in the colour itself and the
# shaded side (mixed 25 % toward CHARCOAL), all with thin CHARCOAL lines.
COS30 = 0.8660254
HOVER_ARROW = 12   # length of the small down-arrow beside a hovering piece
HOVER = 12          # how far a newly added piece floats above its place
LIFT = 0.35         # top-face tint toward PAPER_INPUT
SHADE = 0.25        # side-face tint toward CHARCOAL


def lit_face(colour):
    return t.mix(colour, t.PAPER_INPUT, LIFT)


def shaded_face(colour):
    return t.mix(colour, t.CHARCOAL, SHADE)


def _iso(x, y, z):
    return (x - y) * COS30, (x + y) * 0.5 - z


# The pieces sit on a grid of PITCH units with one round knob per cell. The foundation is
# 6 x 4 cells, the walls 4 x 2 cells (two 2 x 2 blocks) set one cell in from its edge, and
# the roof carries one row of knobs on a flat ridge cap.
PITCH = 20
KNOB_R, KNOB_H = 5.5, 4
FOUNDATION_BOX = (0, 0, 0, 120, 80, 12)
WALLS_BOX = (20, 20, 12, 80, 40, 40)
WALL_TOP = 52
EAVE, RIDGE = 56, 80
ROOF_X = (16, 104)
ROOF_Y = (16, 64)
CAP_Y = (34, 46)

# The finished house's extent (with a hovering roof), used to fit every stage the same way.
_EXTENT = [_iso(x, y, z) for x in (0, 120) for y in (0, 80)
           for z in (0, RIDGE + 4 + KNOB_H + HOVER)]
_X0 = min(p[0] for p in _EXTENT)
_Y0 = min(p[1] for p in _EXTENT)
_FIT = 82 / max(max(p[0] for p in _EXTENT) - _X0, max(p[1] for p in _EXTENT) - _Y0)


def _pt(x, y, z):
    px, py = _iso(x, y, z)
    return 2 + (px - _X0) * _FIT, 8 + (py - _Y0) * _FIT


def _cells(x0, y0, w, d):
    """Knob centres of a piece whose footprint starts at (x0, y0), w x d units."""
    return [(x0 + PITCH / 2 + i * PITCH, y0 + PITCH / 2 + j * PITCH)
            for j in range(round(d / PITCH)) for i in range(round(w / PITCH))]


class _Pen:
    """Collects one drawing in the 100-unit square; tracks each piece's screen extent."""

    def __init__(self, size):
        self.unit = 100 / size
        self.out = []
        self.points = None

    def _line(self):
        return f' stroke="{INK}" stroke-width="{1.5 * self.unit:.3g}" stroke-linejoin="round"'

    def poly(self, points, fill, dz=0, **extra):
        pts = [_pt(x, y, z + dz) for x, y, z in points]
        if self.points is not None:
            self.points.extend(pts)
        d = "M" + "L".join(f"{px:.2f} {py:.2f}" for px, py in pts) + "Z"
        attrs = "".join(f' {k.replace("_", "-")}="{v}"' for k, v in extra.items())
        if "stroke" not in extra:
            attrs += self._line()
        self.out.append(f'<path d="{d}" fill="{fill}"{attrs}/>')

    def block(self, x0, y0, z0, w, d, h, colour, dz=0):
        x1, y1, z1 = x0 + w, y0 + d, z0 + h
        self.poly([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], lit_face(colour), dz)
        self.poly([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], colour, dz)
        self.poly([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)], shaded_face(colour),
                  dz)

    def _ellipse(self, x, y, z):
        cx, cy = _pt(x, y, z)
        return cx, cy, KNOB_R * 1.2247449 * _FIT, KNOB_R * 0.7071068 * _FIT

    def knob(self, x, y, z, colour, dz=0):
        """A short round knob standing on a top face at height z: a side band in the
        shaded tone and a top in the lit tone."""
        cx, top, rx, ry = self._ellipse(x, y, z + KNOB_H + dz)
        bottom = top + KNOB_H * _FIT
        if self.points is not None:
            self.points += [(cx - rx, top), (cx + rx, top), (cx, top - ry), (cx - rx, bottom),
                            (cx + rx, bottom), (cx, bottom + ry)]
        self.out.append(f'<path d="M{cx - rx:.2f} {top:.2f}L{cx - rx:.2f} {bottom:.2f}'
                        f'A{rx:.2f} {ry:.2f} 0 0 0 {cx + rx:.2f} {bottom:.2f}'
                        f'L{cx + rx:.2f} {top:.2f}Z" fill="{shaded_face(colour)}"{self._line()}/>')
        self.out.append(f'<ellipse cx="{cx:.2f}" cy="{top:.2f}" rx="{rx:.2f}" ry="{ry:.2f}" '
                        f'fill="{lit_face(colour)}"{self._line()}/>')

    def sockets(self, centres, z, dz, cls=None):
        """Dashed outlines of the sockets under a hovering piece, over the knobs below."""
        named = f' class="{cls}"' if cls else ""
        for x, y in centres:
            cx, cy, rx, ry = self._ellipse(x, y, z + dz)
            self.out.append(f'<ellipse{named} cx="{cx:.2f}" cy="{cy:.2f}" rx="{rx:.2f}" '
                            f'ry="{ry:.2f}" fill="none" stroke="{INK}" '
                            f'stroke-width="{1.2 * self.unit:.3g}" '
                            f'stroke-dasharray="{2.5 * self.unit:.3g} {2 * self.unit:.3g}"/>')

    def ghost(self, faces):
        for points in faces:
            self.poly(points, "none", stroke=NUMBER, stroke_opacity=".75",
                      stroke_width=f"{1.2 * self.unit:.3g}",
                      stroke_dasharray=f"{4 * self.unit:.3g} {3 * self.unit:.3g}")

    def start(self):
        self.points = []

    def mark(self, cls=None):
        """Trace the outer edge of the piece drawn since start(), knobs included, in red at
        about 1.75 times the line weight."""
        hull = _hull(self.points)
        d = "M" + "L".join(f"{px:.2f} {py:.2f}" for px, py in hull) + "Z"
        named = f' class="{cls}"' if cls else ""
        self.out.append(f'<path{named} d="{d}" fill="none" stroke="{NEW}" '
                        f'stroke-width="{2.6 * self.unit:.3g}" stroke-linejoin="round"/>')
        self.points = None

    def hover_arrow(self, seat, dz, cls=None):
        """A small down-arrow just right of a hovering piece, centred on its hover gap
        (seat: the world point of the piece's rightmost lower corner when seated)."""
        x, y, z = seat
        cx, cy = _pt(x, y, z + dz / 2)
        path = arrow(cx + 14, cy, HOVER_ARROW, stroke=1.5 * self.unit)
        self.out.append(path.replace("<path", f'<path class="{cls}"', 1) if cls else path)

    def group(self, cls):
        if cls:
            self.out.append(f'<g class="{cls}">')

    def end(self, cls):
        if cls:
            self.out.append("</g>")


def _hull(points):
    """The convex outline of a piece's projected corners (monotone chain)."""
    pts = sorted(set((round(x, 2), round(y, 2)) for x, y in points))

    def half(seq):
        out = []
        for p in seq:
            while len(out) >= 2 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                     - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out
    lower, upper = half(pts), half(reversed(pts))
    return lower[:-1] + upper[:-1]


def _box_faces(x0, y0, z0, w, d, h):
    x1, y1, z1 = x0 + w, y0 + d, z0 + h
    return [[(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)],
            [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)],
            [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]]


def _roof_faces():
    (x0, x1), (y0, y1), (c0, c1) = ROOF_X, ROOF_Y, CAP_Y
    slope = [(x0, y1, EAVE), (x1, y1, EAVE), (x1, c1, RIDGE), (x0, c1, RIDGE)]
    gable = [(x1, y0, EAVE), (x1, y1, EAVE), (x1, c1, RIDGE), (x1, c0, RIDGE)]
    return slope, gable


FOUNDATION_KNOBS = _cells(*FOUNDATION_BOX[:2], *FOUNDATION_BOX[3:5])
WALL_KNOBS = _cells(*WALLS_BOX[:2], *WALLS_BOX[3:5])
ROOF_KNOBS = [(x, sum(CAP_Y) / 2) for x, _ in _cells(ROOF_X[0] + 4, CAP_Y[0], 80, PITCH)]


def _under_walls(x, y):
    x0, y0, _, w, d, _ = WALLS_BOX
    return x0 < x < x0 + w and y0 < y < y0 + d


def _in_front_of_walls(x, y):
    x0, y0, _, w, d, _ = WALLS_BOX
    return x > x0 + w or y > y0 + d


def _foundation(pen, dz, knobs):
    pen.block(*FOUNDATION_BOX, FOUNDATION, dz)
    for x, y in knobs:
        pen.knob(x, y, FOUNDATION_BOX[5], FOUNDATION, dz)


def _walls(pen, dz, glass, knobs):
    x, y, z, w, d, h = WALLS_BOX
    front = y + d
    pen.block(x, y, z, w / 2, d, h, WALLS[0], dz)
    pen.block(x + w / 2, y, z, w / 2, d, h, WALLS[1], dz)
    pen.poly([(28, front, z), (42, front, z), (42, front, 40), (28, front, 40)], INK, dz)
    pen.poly([(68, front, 28), (90, front, 28), (90, front, 44), (68, front, 44)],
             BOX if glass else INK, dz)
    if glass:
        pen.poly([(75, front, 31), (75, front, 41), (85, front, 36)], START, dz, stroke="none")
    if knobs:
        for kx, ky in WALL_KNOBS:
            pen.knob(kx, ky, WALL_TOP, WALLS[0] if kx < x + w / 2 else WALLS[1], dz)


def _roof(pen, dz):
    (x0, x1), (y0, y1), (c0, c1) = ROOF_X, ROOF_Y, CAP_Y
    pen.block(x0, y0, WALL_TOP, x1 - x0, y1 - y0, EAVE - WALL_TOP, ROOF, dz)  # the lip
    slope, gable = _roof_faces()
    pen.poly(gable, shaded_face(ROOF), dz)
    pen.poly(slope, ROOF, dz)
    pen.block(x0, c0, RIDGE, x1 - x0, c1 - c0, 4, ROOF, dz)                   # the ridge cap
    for kx, ky in ROOF_KNOBS:
        pen.knob(kx, ky, RIDGE + 4, ROOF, dz)


def house(size, stage, mark=True, seated=False, anim=False):
    """The house after stage 0 (the empty plot) to 3 (roof on, door open), as chunky blocks
    with round knobs on top. The piece a stage adds hovers just above its place, with dashed
    sockets over the knobs it will sit on, a small down-arrow and a red trace of its outline
    (with mark); earlier pieces sit in place, and knobs under a seated piece are not drawn.
    With seated, every piece sits in place and nothing is marked. With anim, the new piece,
    its red trace and sockets, its arrow and the door carry class names (p1-p3, t1-t3,
    a2-a3, d3, td3) for the banner's animation. Until the roof is on, a faint dashed outline
    previews the finished house."""
    pen = _Pen(size)
    if stage == 0:
        pen.ghost([[(0, 80, 0), (120, 80, 0), (120, 0, 0), (0, 0, 0)]])
    if stage <= 1:
        pen.ghost(_box_faces(*WALLS_BOX))
    if stage <= 2:
        pen.ghost(_roof_faces())
    hovering = {n: stage == n and not seated for n in (1, 2, 3)}
    walls_seated = stage >= 2 and not hovering[2]
    roof_seated = stage >= 3 and not hovering[3]
    found_knobs = [k for k in FOUNDATION_KNOBS if not (walls_seated and _under_walls(*k))]
    behind = [k for k in found_knobs if not _in_front_of_walls(*k)] if stage >= 2 else found_knobs
    in_front = [k for k in found_knobs if _in_front_of_walls(*k)] if stage >= 2 else []

    def piece(n, draw, seat=None, sockets=None):
        if stage < n:
            return
        new = mark and not seated and stage == n
        name = anim and new
        dz = HOVER if hovering[n] else 0
        if new:
            pen.group(name and f"p{n}")
            pen.start()
        draw(dz)
        if new:
            pen.mark(name and f"t{n}")
            if sockets:
                pen.sockets(*sockets, dz, name and f"t{n}")
            pen.end(name)
            if seat:
                pen.hover_arrow(seat, HOVER, name and f"a{n}")

    x, y, z, w, d, _ = WALLS_BOX
    piece(1, lambda dz: _foundation(pen, 0, behind))   # the foundation is set, not lowered
    piece(2, lambda dz: _walls(pen, dz, glass=stage >= 3, knobs=not roof_seated),
          seat=(x + w, y, z), sockets=(WALL_KNOBS, z))
    for kx, ky in in_front:
        pen.knob(kx, ky, FOUNDATION_BOX[5], FOUNDATION)
    piece(3, lambda dz: _roof(pen, dz), seat=(ROOF_X[1], ROOF_Y[0], WALL_TOP),
          sockets=(WALL_KNOBS, WALL_TOP))
    if stage >= 3:
        new = mark and not seated and stage == 3
        name = anim and new
        pen.group(name and "d3")
        if new:
            pen.start()
        front = y + d
        pen.poly([(28, front, z), (28, front + 12, z), (28, front + 12, 40), (28, front, 40)],
                 DOOR)
        if new:
            pen.mark(name and "td3")
        pen.end(name)
    return "".join(pen.out)


def arrow(cx, cy, length, direction="down", width=None, stroke=1.5):
    """A hollow arrow between stages, centred on (cx, cy)."""
    w = width or length * 0.7
    shaft, head = w * 0.42, length * 0.45
    h = length / 2
    pts = [(-shaft / 2, -h), (shaft / 2, -h), (shaft / 2, h - head), (w / 2, h - head),
           (0, h), (-w / 2, h - head), (-shaft / 2, h - head)]
    if direction == "right":
        pts = [(y, -x) for x, y in pts]
    d = "M" + "L".join(f"{cx + x:.4g} {cy + y:.4g}" for x, y in pts) + "Z"
    return (f'<path d="{d}" fill="{BOX}" stroke="{INK}" stroke-width="{stroke:.3g}" '
            f'stroke-linejoin="miter"/>')


def needed(x, y, parts, icon=34, gap=14, pad=10, label=13):
    """The small white 'needed' box: one pictogram per part with its count below."""
    w = pad * 2 + len(parts) * icon + (len(parts) - 1) * gap
    h = pad * 2 + icon + label + 6
    out = [rect(x, y, w, h, BOX, INK, 1.5)]
    for i, (count, draw) in enumerate(parts):
        px = x + pad + i * (icon + gap)
        out.append(place(px, y + pad, icon, draw(icon)))
        out.append(text(px + icon / 2, y + pad + icon + label + 2, f"{count}x", label, INK, 600,
                        "middle"))
    return "".join(out), w, h


def step_number(x, y, n, size):
    return text(x, y, str(n), size, NUMBER, 300)


def progress(x, y, w, page, size=12, anim=False):
    """The thin progress bar along the bottom edge, with a small page number."""
    fill = rect(x, y, w * page / TOTAL_PAGES, 3, PROGRESS)
    if anim:
        fill = fill.replace("<rect", '<rect class="bar"', 1)
    return (rect(x, y, w, 3, RULE) + fill
            + text(x + w + 14, y + 4, str(page), size, NUMBER, 400))


def page(w, h):
    return rect(0, 0, w, h, PAGE)


# --- Cover: banner and social preview --------------------------------------------------

TAGLINE = "Windows installers on Linux, made child\u2019s play"
SUBLINE = "Your installer. Your plan. Snap it together."
COVER_TITLE = (f"gitfurl: {TAGLINE}. A house built in three steps: foundation, walls, "
               "roof and open door")


CONTENT_W = 0.84  # share of the square a house drawing (with its arrow) actually uses


def _cover_steps(x, y, width, pic, num, anim=False):
    """Three units in a row, one house being built: foundation, walls, roof and door.
    Each unit is a step number directly above-left of its drawing; the units are spaced
    evenly and the hollow arrows sit centred between them at mid-height of the drawings."""
    out = []
    unit = pic * CONTENT_W
    gap = (width - 3 * unit) / 2
    top = y + round(num * 0.55)
    for i, stage in enumerate((1, 2, 3)):
        px = x + i * (unit + gap)
        out.append(step_number(px, y + round(num * 0.75), i + 1, num))
        out.append(place(px, top, pic, house(pic, stage, anim=anim)))
        if i < 2:
            out.append(arrow(px + unit + gap / 2, top + pic * 0.5, min(gap * 0.6, 40), "right"))
    return "".join(out)


# --- Banner animation (CSS only) ----------------------------------------------------------
# Without CSS animation (resvg, reduced motion) the banner shows its static state: every
# new piece hovering with its red trace and arrow, the bar at page 1. With animation the
# pieces land one after another, the bar fills in three steps, the finished house holds
# and the loop restarts. Only transform and opacity change.
LOOP = 7.5                       # seconds
LANDS = (5.3, 18.7, 32.0)        # % of the loop at which each piece starts to fall
FALL, SETTLE = 6.7, 1.8          # % to fall (ease-out), then to settle after a small overshoot
HOLD_END, HIDDEN, BACK = 77, 82, 90  # finished until 77 %, faded out by 82 %, back by 90 %
ANIMATED = ("p1", "p2", "p3", "t1", "t2", "t3", "td3", "a2", "a3", "d3", "bar")


def _pct(value):
    return f"{value:.1f}%"


def _move(y):
    return f"transform:translateY({y:.2f}px)"


def _fall(name, start, raised, landed):
    """The piece moves from raised to landed (in its own units) and later fades back."""
    over = landed + (landed - raised) * 0.12
    return (f"@keyframes {name}{{0%,{_pct(start)}{{{_move(raised)};opacity:1;"
            f"animation-timing-function:ease-out}}"
            f"{_pct(start + FALL)}{{{_move(over)}}}"
            f"{_pct(start + FALL + SETTLE)},{HOLD_END}%{{{_move(landed)};opacity:1}}"
            f"{HIDDEN - 1}%{{{_move(landed)};opacity:0}}"
            f"{HIDDEN}%{{{_move(raised)};opacity:0}}"
            f"{BACK}%,100%{{{_move(raised)};opacity:1}}}}")


def _trace(name, start):
    """The red trace shows while its piece falls and briefly after it lands."""
    return (f"@keyframes {name}{{0%,{_pct(start - 0.1)}{{opacity:0}}"
            f"{_pct(start + 0.5)},{_pct(start + 16)}{{opacity:1}}"
            f"{_pct(start + 18)},100%{{opacity:0}}}}")


def _arrow_fade(name, start):
    """A hover arrow fades out as its piece lands and returns with the restart."""
    return (f"@keyframes {name}{{0%,{_pct(start + FALL - 1)}{{opacity:1}}"
            f"{_pct(start + FALL + SETTLE)},{HIDDEN}%{{opacity:0}}{BACK}%,100%{{opacity:1}}}}")


def banner_style(lift):
    """The animated banner's <style>. lift: the hover gap in the house's own units."""
    landed = [start + FALL + SETTLE for start in LANDS]
    door = landed[2]
    rules = [
        _fall("p1", LANDS[0], -lift, 0), _fall("p2", LANDS[1], 0, lift),
        _fall("p3", LANDS[2], 0, lift),
        _trace("t1", LANDS[0]), _trace("t2", LANDS[1]), _trace("t3", LANDS[2]),
        _trace("td3", door), _arrow_fade("a2", LANDS[1]), _arrow_fade("a3", LANDS[2]),
        f"@keyframes d3{{0%,{_pct(door)}{{transform:scaleX(0);opacity:1;"
        f"animation-timing-function:ease-out}}"
        f"{_pct(door + 5)},{HOLD_END}%{{transform:scaleX(1);opacity:1}}"
        f"{HIDDEN - 1}%{{transform:scaleX(1);opacity:0}}"
        f"{HIDDEN}%,100%{{transform:scaleX(0);opacity:0}}}}",
        f"@keyframes bar{{0%,{_pct(LANDS[0])}{{transform:scaleX(0)}}"
        f"{_pct(landed[0])},{_pct(LANDS[1])}{{transform:scaleX(.667)}}"
        f"{_pct(landed[1])},{_pct(LANDS[2])}{{transform:scaleX(1.333)}}"
        f"{_pct(landed[2])},{HIDDEN}%{{transform:scaleX(2)}}"
        f"{BACK}%,100%{{transform:scaleX(0)}}}}",
        ".d3,.bar{transform-box:fill-box}.d3{transform-origin:100% 50%}"
        ".bar{transform-origin:0 50%}",
        "".join(f".{n}{{animation:{n} {LOOP:g}s infinite}}" for n in ANIMATED),
        "@media (prefers-reduced-motion: reduce){*{animation:none !important}}",
    ]
    return "<style>" + "".join(rules) + "</style>"


def banner(animated=True):
    """The README banner, 1280 x 320 (4:1). Profile cards show it about 0.26x, so the name
    is 96 px and nothing that must be read is under 24 px; the needed box and the subline
    stay on the social preview."""
    w, h = 1280, 320
    body = [banner_style(HOVER * _FIT) if animated else "",
            page(w, h),
            text(46, 128, "gitfurl", 96, INK, 700, heading=True),
            text(50, 186, "Windows installers on Linux,", 30, BODY),
            text(50, 226, "made child\u2019s play", 30, BODY),
            rect(500, 36, 2, 236, RULE),
            _cover_steps(540, 20, 690, 224, 56, anim=animated),
            progress(50, 290, 1150, 1, 24, anim=animated)]
    return svg(w, h, COVER_TITLE, "".join(body))


def social():
    w, h = 1280, 640
    parts = [(1, installer), (2, archive), (1, prefix)]
    box, bw, _ = needed(0, 0, parts, icon=48, gap=20, pad=14, label=17)
    box, _, _ = needed(1200 - bw, 72, parts, icon=48, gap=20, pad=14, label=17)
    body = [page(w, h),
            text(76, 150, "gitfurl", 96, INK, 700, heading=True),
            text(80, 196, TAGLINE, 24, BODY),
            text(80, 226, SUBLINE, 17, NUMBER),
            box,
            rect(80, 250, 1120, 1, RULE),
            _cover_steps(110, 262, 1060, 308, 52),
            progress(80, 594, 1090, 1, 16)]
    return svg(w, h, COVER_TITLE, "".join(body))


# --- Project Facts: the second page ------------------------------------------------------

FACT_STEPS = (  # title, line, needed parts, house stage, small object beside the drawing
    ("Choose an installer", "One you already have.", [(1, installer), (2, archive)], 0, None),
    ("Prepare a space", "Its own Wine prefix.", [(1, prefix)], 1, None),
    ("Review and approve", "Nothing runs before this.", [], 2, plan),
    ("Follow the build", "Then check the result.", [], 3, None),
)
LIMITS = (
    "Gitfurl does not find, download or include installers.",
    "Use only trusted installers; a Wine prefix is not isolation.",
    "Compatibility with particular installers is unverified.",
    "A successful exit does not prove the program works.",
)


def _fact_panel(x, y, n, step, pic=190):
    """A step number with its title beside it, the drawing underneath and the needed
    box, if any, to the right of the drawing."""
    title, line, parts, stage, extra = step
    out = [step_number(x - 2, y + 44, n, 56),
           text(x + 44, y + 22, title, 18, INK, 700, heading=True),
           text(x + 44, y + 44, line, 13, NUMBER),
           place(x, y + 40, pic, house(pic, stage))]
    if parts:
        box, _, _ = needed(x + pic * CONTENT_W + 14, y + 40 + pic * 0.9 - 58, parts, icon=26, gap=10, pad=8,
                           label=11)
        out.append(box)
    if extra:
        out.append(place(x + pic * CONTENT_W + 14, y + 40 + pic * 0.9 - 64, 60, extra(60)))
    return "".join(out)


def facts():
    w, h = 660, 1040
    body = [page(w, h),
            text(40, 70, "Project facts", 32, INK, 700, heading=True),
            text(40, 98, "A Linux helper for software you already have.", 15, BODY)]
    rows = (126, 420)
    for r, top in enumerate(rows):
        for c in range(2):
            n = r * 2 + c
            body.append(_fact_panel(40 + c * 310, top, n + 1, FACT_STEPS[n]))
        body.append(rect(w / 2, top, 1, 226, RULE))
    body.append(arrow(w / 2, 386, 30))
    body.append(arrow(w / 2, 680, 30))
    top = 710
    body.append(rect(40, top, w - 80, 168, BOX, INK, 1.5))
    body.append(text(60, top + 34, "Limits", 17, INK, 700, heading=True))
    for i, line in enumerate(LIMITS):
        y = top + 66 + i * 26
        body.append(rect(62, y - 9, 7, 7, INK))
        body.append(text(80, y, line, 15, BODY))
    body.append(text(40, 920, "Linux x86-64 release / Python 3.11+ / GPL-3.0-or-later", 13, BODY))
    body.append(text(40, 942, "See the user guide and status page for current evidence.", 13,
                     BODY))
    body.append(text(40, 964, "github.com/undecuple/gitfurl", 13, NUMBER, 600))
    body.append(progress(40, 998, 554, 2))
    return svg(w, h, "Gitfurl Project Facts: four steps and the limits", "".join(body))


# --- Icon ---------------------------------------------------------------------------------

def icon():
    """The block-letter g in flat one- and two-cell apricot tiles on the forest-slate plate."""
    body = rect(0, 0, 256, 256, t.CHARCOAL)
    body += rect(12, 12, 232, 232, t.FOREST_SLATE)
    cell, gap, x0 = 40, 6, 28
    for row, line in enumerate(BIG["g"]):
        col = 0
        while col < len(line):
            if line[col] != "X":
                col += 1
                continue
            length = 2 if col + 1 < len(line) and line[col + 1] == "X" else 1
            body += rect(x0 + col * cell + gap / 2, x0 + row * cell + gap / 2,
                         length * cell - gap, cell - gap, t.APRICOT)
            col += length
    return svg(256, 256, "gitfurl g application icon", body)


APP_ART_SIZE = 256


def app_house(stage, plain=False):
    """A standalone house stage for the app: square, transparent, no text."""
    body = house(APP_ART_SIZE, stage, mark=not plain, seated=plain)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" '
            f'width="{APP_ART_SIZE}" height="{APP_ART_SIZE}" aria-hidden="true">{body}</svg>\n')


def app_art():
    return {f"src/gitfurl/art/house-{stage}{'-plain' if plain else ''}.svg": app_house(stage, plain)
            for stage in (1, 2, 3) for plain in (False, True)}


def assets():
    return {**app_art(), "assets/banner.svg": banner(), "assets/social-preview.svg": social(),
            "assets/icon.svg": icon(), "docs/project-facts.svg": facts()}


def render_pngs(root):
    assets_dir = root / "assets"
    for size in (64, 128, 256, 512):
        subprocess.run(["resvg", "-w", str(size), str(assets_dir / "icon.svg"),
                        str(assets_dir / f"icon-{size}.png")], check=True)
    shutil.copyfile(assets_dir / "icon-64.png", root / "src/gitfurl/icon.png")
    render_social_png(root)
    with tempfile.TemporaryDirectory() as directory:
        files = []
        for size in (16, 32, 48):
            path = Path(directory) / f"icon-{size}.png"
            subprocess.run(["resvg", "-w", str(size), str(assets_dir / "icon.svg"), str(path)],
                           check=True)
            files.append(str(path))
        subprocess.run(["magick", *files, str(assets_dir / "favicon.ico")], check=True)


def render_social_png(root):
    """Use the pinned font inputs, not machine-dependent installed font families."""
    version = subprocess.check_output(["resvg", "--version"], text=True).strip()
    if version not in ("0.50.0", "resvg 0.50.0"):
        raise SystemExit(f"Use resvg 0.50.0, not {version}")
    fonts = root / "src" / "gitfurl" / "fonts"
    font_args = ["--skip-system-fonts"]
    for name in ("Exo2.ttf", "OpenSans.ttf", "PressStart2P.ttf"):
        font_args += ["--use-font-file", str(fonts / name)]
    result = subprocess.run(
        ["resvg", *font_args, str(root / "assets" / "social-preview.svg"),
         str(root / "assets" / "social-preview.png")],
        check=True, capture_output=True, text=True,
    )
    if result.stderr.strip():
        raise SystemExit(f"Unexpected social artwork renderer diagnostics:\n{result.stderr}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--png", action="store_true")
    parser.add_argument("--check", action="store_true", help="verify tracked SVG bytes")
    parser.add_argument("--social-png", action="store_true", help="render only the social PNG")
    args = parser.parse_args()
    if args.check and (args.png or args.social_png):
        parser.error("--check cannot be combined with raster export")
    for path, content in assets().items():
        target = ROOT / path
        data = content.encode("utf-8")
        if not args.check:
            target.parent.mkdir(parents=True, exist_ok=True)
        if args.check:
            if not target.exists() or target.read_bytes() != data:
                raise SystemExit(f"regenerate {path}")
        else:
            target.write_bytes(data)
    if args.png:
        render_pngs(ROOT)
    elif args.social_png:
        render_social_png(ROOT)


if __name__ == "__main__":
    main()
