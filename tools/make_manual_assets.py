#!/usr/bin/env python3
"""Build the manual-inspired README artwork from the shared construction model.

Run: PYTHONPATH=src python tools/make_manual_assets.py
The SVGs are editable, standalone, and require no external fonts, images or scripts.
"""
from pathlib import Path

from gitfurl import theme
from gitfurl.brick_art import MODEL, svg_group

ROOT = Path(__file__).resolve().parent.parent
FONT = "DejaVu Sans, Liberation Sans, sans-serif"


def label(x, y, value, size, color=theme.PAPER_TEXT, weight=400):
    from xml.sax.saxutils import escape

    return (f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
            f'fill="{color}">{escape(value)}</text>')


def rect(x, y, w, h, color, radius=0):
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" '
            f'rx="{radius}" fill="{color}"/>')


def svg(w, h, title, body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
            f'width="{w}" height="{h}" role="img" aria-labelledby="title" '
            f'font-family="{FONT}"><title id="title">{title}</title>{body}</svg>\n')


def cover(w, h, animated=False):
    """A warm paper instruction-book cover, with the actual shared model."""
    p, bg = theme.PAPER, theme.CHARCOAL
    factor = h / 320
    base = rect(0, 0, w, h, bg, 12)
    base += rect(12*factor, 12*factor, w-24*factor, h-24*factor, p, 8)
    base += rect(25*factor, 25*factor, 7*factor, h-50*factor, theme.APRICOT, 3)
    base += label(49*factor, 65*factor, "LINUX / INSTALLATION GUIDE", 12*factor,
                  theme.PAPER_MUTED, 700)
    base += label(46*factor, 132*factor, "gitfurl", 62*factor, theme.PAPER_TEXT, 700)
    base += label(49*factor, 169*factor, "Your installer. Your build.", 21*factor,
                  theme.PAPER_TEXT, 700)
    base += label(49*factor, 198*factor, "Review the plan before anything runs.", 13*factor)
    base += label(49*factor, 220*factor, "Wine / Proton / supported native extraction", 12*factor)
    base += rect(49*factor, 252*factor, 136*factor, 28*factor, theme.FOREST_SLATE, 4)
    base += label(60*factor, 271*factor, "BUILD WITH A PLAN", 11*factor, theme.CREAM, 700)
    stages = ""
    if animated:
        stages = (
            '<style>.stage{opacity:0}.final{opacity:1}'
            '@media (prefers-reduced-motion:no-preference){'
            '.s1{animation:a 12s infinite}.s2{animation:b 12s infinite}'
            '.final{animation:c 12s infinite}'
            '@keyframes a{0%,19%{opacity:1}20%,100%{opacity:0}}'
            '@keyframes b{0%,19%{opacity:0}20%,39%{opacity:1}40%,100%{opacity:0}}'
            '@keyframes c{0%,39%{opacity:0}40%,100%{opacity:1}}}</style>'
        )
        for count, cls in ((3, "stage s1"), (5, "stage s2"), (len(MODEL), "stage final")):
            stages += f'<g class="{cls}">{svg_group(count)}</g>'
    else:
        stages = svg_group(len(MODEL))
    art_scale = factor * .94
    art_x = w - 340*art_scale - 34*factor
    base += f'<g transform="translate({art_x} {28*factor}) scale({art_scale})">{stages}</g>'
    return svg(w, h, "gitfurl — your installer, your build", base)


def facts():
    body = rect(0, 0, 660, 810, theme.CHARCOAL, 10)
    body += rect(12, 12, 636, 786, theme.PAPER, 6)
    body += label(36, 55, "PROJECT FACTS / QUICK GUIDE", 16, theme.PAPER_MUTED, 700)
    body += label(35, 108, "Build with a plan.", 38, theme.PAPER_TEXT, 700)
    body += label(36, 139, "A Linux helper for software you already have.", 18)
    body += f'<g transform="translate(351 145) scale(.78)">{svg_group(len(MODEL))}</g>'
    entries = (
        ("01", "Choose an installer", ("Use a local Windows installer.", "Keep its archives nearby.")),
        ("02", "Prepare a space", ("Choose a dedicated Wine prefix.", "It is not a security sandbox.")),
        ("03", "Review and approve", ("Review route, options and warnings.", "Nothing runs before approval.")),
        ("04", "Follow the build", ("Watch activity, timeline and logs.", "Check the outcome after the run.")),
    )
    for i, (number, title, lines) in enumerate(entries):
        y = 178 + i*92
        body += rect(36, y, 41, 34, theme.APRICOT, 3)
        body += label(44, y+23, number, 17, theme.CHARCOAL, 700)
        body += label(91, y+19, title, 18, theme.PAPER_TEXT, 700)
        for j, line in enumerate(lines):
            body += label(91, y+42+j*20, line, 14)
    body += rect(36, 557, 588, 145, theme.FOREST_SLATE, 5)
    body += label(53, 586, "KNOW THE LIMITS", 17, theme.SAND, 700)
    for i, line in enumerate((
        "Gitfurl does not find, download or include installers.",
        "Use only installers you trust; a Wine prefix is not isolation.",
        "Compatibility with particular installers is unverified.",
        "A successful exit does not prove the installed program works.",
    )):
        body += label(53, 612+i*22, line, 14, theme.CREAM)
    body += label(36, 734, "Linux x86-64 release / Python 3.11+ / GPL-3.0-or-later", 14)
    body += label(36, 759, "See the user guide and status page for current evidence.", 14)
    body += label(36, 781, "github.com/undecuple/gitfurl", 13, theme.PAPER_MUTED)
    return svg(660, 810, "Gitfurl project facts and quick guide", body)


def assets():
    return {
        "assets/manual-banner.svg": cover(960, 320, animated=True),
        "assets/manual-social-preview.svg": cover(1280, 640),
        "docs/manual-project-facts.svg": facts(),
    }


if __name__ == "__main__":
    for path, content in assets().items():
        (ROOT / path).write_text(content, encoding="utf-8")
