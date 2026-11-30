"""Small knobbed blocks as SVG text, in the house art's style (gitfurl/art): an isometric
block with round knobs on top, the lit top, the plain front, the shaded side and a thin
charcoal outline. Used for the window's markers (the rail, the plan sections, the needed box)
and the rail's band of plates. No toolkit here; the windows render the text."""
from __future__ import annotations

from gitfurl import theme

COS30 = 0.8660254
KNOB_RX, KNOB_H = 0.30, 0.20  # a knob's radius and height, in grid pitches


def tones(colour: str) -> tuple[str, str, str]:
    """(top, front, side) for a block of this colour, as the house art paints them."""
    return (theme.mix(colour, theme.PAPER_INPUT, 0.35), colour,
            theme.mix(colour, theme.CHARCOAL, 0.25))


def _f(v: float) -> str:
    return f"{v:.2f}"


def _path(points, fill: str, stroke: float) -> str:
    d = "M" + "L".join(f"{_f(x)} {_f(y)}" for x, y in points) + "Z"
    return (f'<path d="{d}" fill="{fill}" stroke="{theme.CHARCOAL}" '
            f'stroke-width="{_f(stroke)}" stroke-linejoin="round"/>')


def _knob(cx: float, cy: float, unit: float, top: str, side: str, stroke: float) -> str:
    """A round knob standing on the point (cx, cy): its side, then its lit top."""
    rx, ry, h = KNOB_RX * unit, KNOB_RX * unit * 0.577, KNOB_H * unit
    return (f'<path d="M{_f(cx - rx)} {_f(cy - h)}L{_f(cx - rx)} {_f(cy)}'
            f'A{_f(rx)} {_f(ry)} 0 0 0 {_f(cx + rx)} {_f(cy)}L{_f(cx + rx)} {_f(cy - h)}Z" '
            f'fill="{side}" stroke="{theme.CHARCOAL}" stroke-width="{_f(stroke)}" '
            f'stroke-linejoin="round"/>'
            f'<ellipse cx="{_f(cx)}" cy="{_f(cy - h)}" rx="{_f(rx)}" ry="{_f(ry)}" '
            f'fill="{top}" stroke="{theme.CHARCOAL}" stroke-width="{_f(stroke)}"/>')


def block_svg(colour: str, w: int = 2, d: int = 2, h: float = 1.0, size: int = 24) -> str:
    """One block, `w` by `d` knobs, `h` pitches tall, in a square SVG of `size` pixels."""
    unit = 10.0
    stroke = 0.9  # thin, but still a line at 20-24 px
    top, front, side = tones(colour)

    def p(x, y, z):
        return ((x - y) * unit * COS30, (x + y) * unit * 0.5 - z * unit)

    corners = [p(x, y, z) for x in (0, w) for y in (0, d) for z in (0, h + KNOB_H + 0.25)]
    xs, ys = [c[0] for c in corners], [c[1] for c in corners]
    pad = stroke + 0.5
    x0, y0 = min(xs) - pad, min(ys) - pad
    span = max(max(xs) - min(xs), max(ys) - min(ys)) + 2 * pad
    # centre the block in a square view box
    x0 -= (span - (max(xs) - min(xs) + 2 * pad)) / 2
    y0 -= (span - (max(ys) - min(ys) + 2 * pad)) / 2
    parts = [
        _path([p(0, d, 0), p(w, d, 0), p(w, d, h), p(0, d, h)], front, stroke),
        _path([p(w, 0, 0), p(w, d, 0), p(w, d, h), p(w, 0, h)], side, stroke),
        _path([p(0, 0, h), p(w, 0, h), p(w, d, h), p(0, d, h)], top, stroke),
    ]
    for i, j in sorted(((i, j) for i in range(w) for j in range(d)), key=sum):
        cx, cy = p(i + 0.5, j + 0.5, h)
        parts.append(_knob(cx, cy, unit, top, side, stroke))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{_f(x0)} {_f(y0)} {_f(span)} '
            f'{_f(span)}" width="{size}" height="{size}">' + "".join(parts) + "</svg>")


BAND = (theme.WORKSHOP_BLUE, theme.WORKSHOP_LIME, theme.WORKSHOP_YELLOW, theme.WORKSHOP_ORANGE,
        theme.WORKSHOP_RED)


def band_svg(width: int, height: int = 18, colours=BAND) -> str:
    """A row of plates side by side, seen from the front and a little from above, each with
    two knobs on top: the rail's band. `width` and `height` in pixels."""
    plate_w = 20.0
    knob_h, rim = 5.0, 3.0  # the knobs' height and the plate's lit top rim
    stroke = 0.8
    parts = []
    n = int(width // plate_w) + 1
    for i in range(n):
        top, front, side = tones(colours[i % len(colours)])
        x = i * plate_w
        body_top = knob_h + rim
        parts.append(f'<rect x="{_f(x)}" y="{_f(knob_h)}" width="{_f(plate_w)}" '
                     f'height="{_f(rim)}" fill="{top}" stroke="{theme.CHARCOAL}" '
                     f'stroke-width="{_f(stroke)}"/>')
        parts.append(f'<rect x="{_f(x)}" y="{_f(body_top)}" width="{_f(plate_w)}" '
                     f'height="{_f(height - body_top)}" fill="{front}" '
                     f'stroke="{theme.CHARCOAL}" stroke-width="{_f(stroke)}"/>')
        for f in (0.27, 0.73):
            cx, rx = x + plate_w * f, plate_w * 0.16
            cy = knob_h + rim / 2
            parts.append(f'<path d="M{_f(cx - rx)} {_f(cy - knob_h + 1.2)}L{_f(cx - rx)} '
                         f'{_f(cy)}L{_f(cx + rx)} {_f(cy)}L{_f(cx + rx)} '
                         f'{_f(cy - knob_h + 1.2)}Z" fill="{side}" stroke="{theme.CHARCOAL}" '
                         f'stroke-width="{_f(stroke)}"/>')
            parts.append(f'<ellipse cx="{_f(cx)}" cy="{_f(cy - knob_h + 1.2)}" rx="{_f(rx)}" '
                         f'ry="1.2" fill="{top}" stroke="{theme.CHARCOAL}" '
                         f'stroke-width="{_f(stroke)}"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
            f'width="{width}" height="{height}">' + "".join(parts) + "</svg>")
