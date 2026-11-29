#!/usr/bin/env python3
"""Generate the canonical manual artwork. Use --png for raster exports (resvg, magick)."""
from __future__ import annotations

import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from gitfurl import theme as t
from gitfurl.brick_art import MODEL, MILESTONES, svg_group
from gitfurl.pixelfont import BIG

ROOT = Path(__file__).resolve().parent.parent
FONT = "DejaVu Sans, Liberation Sans, sans-serif"


def rect(x, y, w, h, fill, radius=0):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}"/>'


def text(x, y, value, size, ink=t.PAPER_TEXT, weight=400):
    return (f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
            f'fill="{ink}">{escape(value)}</text>')


def svg(w, h, title, body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
            f'width="{w}" height="{h}" role="img" aria-labelledby="title" '
            f'font-family="{FONT}"><title id="title">{escape(title)}</title>{body}</svg>\n')


def steps(x, y, size, active=0):
    result = []
    for i in range(5):
        fill = t.MINT_SAGE if i < active else t.APRICOT if i == active else t.FOREST_SLATE
        px = x + i * (size + 7)
        result.extend((rect(px+size*.2, y, size*.23, size*.15, fill, 1),
                       rect(px+size*.57, y, size*.23, size*.15, fill, 1),
                       rect(px, y+size*.15, size, size*.65, fill, 2)))
    return "".join(result)


def animated_model():
    css = [".build-stage{opacity:0}.build-final{opacity:1}",
           "@media (prefers-reduced-motion:no-preference){"]
    groups = []
    for i, count in enumerate(MILESTONES):
        start = i*12
        final = i == len(MILESTONES)-1
        end = 100 if final else (i+1)*12
        name = f"build-{i}"
        css.append(f".{name}{{animation:{name} 12s steps(1,end) infinite}}")
        css.append(f"@keyframes {name}{{0%{{opacity:{int(i == 0)}}}"
                   f"{start}%{{opacity:1}}{end}%{{opacity:{int(final)}}}}}")
        klass = f"build-stage {name}" + (" build-final" if final else "")
        groups.append(f'<g class="{klass}">{svg_group(count, lit=final)}</g>')
    css.append("}")
    return "<style>" + "".join(css) + "</style>" + "".join(groups)


def banner():
    body = rect(0, 0, 960, 320, t.CHARCOAL, 12)
    body += rect(14, 14, 932, 292, t.PAPER, 7)
    body += rect(32, 32, 6, 256, t.APRICOT, 2)
    body += text(56, 63, "LINUX / INSTALLATION GUIDE", 14, t.PAPER_MUTED, 700)
    body += text(51, 133, "gitfurl", 70, t.PAPER_TEXT, 700)
    body += text(56, 174, "Your installer. Your build.", 22, t.PAPER_TEXT, 700)
    body += text(56, 203, "Review the plan before anything runs.", 15)
    body += text(56, 229, "Wine / Proton / supported native extraction", 13, t.PAPER_MUTED)
    body += steps(56, 254, 31, 2)
    body += rect(525, 46, 1, 228, t.PAPER_BORDER)
    body += '<g transform="translate(545 20) scale(1.11)">' + animated_model() + "</g>"
    return svg(960, 320, "gitfurl — your installer, your build", body)


def social():
    body = rect(0, 0, 1280, 640, t.CHARCOAL, 20)
    body += rect(24, 24, 1232, 592, t.PAPER, 12)
    body += rect(53, 55, 8, 530, t.APRICOT, 3)
    body += text(85, 113, "LINUX / INSTALLATION GUIDE", 22, t.PAPER_MUTED, 700)
    body += text(78, 231, "gitfurl", 114, t.PAPER_TEXT, 700)
    body += text(85, 301, "Your installer. Your build.", 34, t.PAPER_TEXT, 700)
    body += text(85, 352, "Review the plan before anything runs.", 24)
    body += text(85, 396, "Wine / Proton / supported native extraction", 20, t.PAPER_MUTED)
    body += steps(85, 485, 47, 2)
    body += rect(705, 82, 1, 475, t.PAPER_BORDER)
    body += '<g transform="translate(715 105) scale(1.48)">' + svg_group(len(MODEL), lit=True) + "</g>"
    body += text(800, 552, "BUILD WITH A PLAN", 20, t.PAPER_MUTED, 700)
    return svg(1280, 640, "gitfurl — your installer, your build", body)


def icon():
    """Keep the original block-letter g, now on a warm forest-slate studded plate."""
    body = rect(0, 0, 256, 256, t.CHARCOAL, 36)
    body += rect(14, 18, 228, 228, "#18221D", 28)
    body += rect(14, 11, 228, 228, t.FOREST_SLATE, 28)
    body += rect(20, 17, 216, 216, "#3D4B44", 23)
    glyph = BIG["g"]

    def circle(x, y, radius, fill):
        return f'<circle cx="{x}" cy="{y}" r="{radius}" fill="{fill}"/>'

    # Studs are subdued so the letter remains the first read at desktop sizes.
    for row in range(7):
        for col in range(7):
            if 1 <= row <= 5 and 1 <= col <= 5 and glyph[row-1][col-1] == "X":
                continue
            x, y = 38 + col*30, 35 + row*30
            body += circle(x, y+3, 9, "#28332E")
            body += circle(x, y, 9, "#4D6054")
            body += circle(x, y-1, 7, "#54675C")

    # Cover the original glyph with smooth one- and two-stud tiles.
    for row, line in enumerate(glyph):
        col = 0
        while col < len(line):
            if line[col] != "X":
                col += 1
                continue
            length = 2 if col+1 < len(line) and line[col+1] == "X" else 1
            x, y = 54 + col*30, 51 + row*30
            width = length*30 - 2
            body += rect(x, y+3, width, 28, "#AD794E", 3)
            body += rect(x, y, width, 27, t.APRICOT, 3)
            body += rect(x+2, y+2, width-4, 3, t.SAND, 1)
            col += length
    return svg(256, 256, "gitfurl g application icon", body)


def facts():
    body = rect(0, 0, 660, 820, t.CHARCOAL, 10)
    body += rect(12, 12, 636, 796, t.PAPER, 6)
    body += text(36, 59, "PROJECT FACTS / QUICK GUIDE", 15, t.PAPER_MUTED, 700)
    body += text(34, 113, "Build with a plan.", 36, t.PAPER_TEXT, 700)
    body += text(36, 144, "A Linux helper for software you already have.", 18)
    body += rect(36, 167, 588, 1, t.PAPER_BORDER)
    body += '<g transform="translate(370 183) scale(.69)">' + svg_group(len(MODEL), lit=True) + "</g>"
    entries = (
        ("01", "Choose an installer", "Use a local Windows installer.", "Keep its archives nearby."),
        ("02", "Prepare a space", "Use a dedicated Wine prefix.", "It is not a security sandbox."),
        ("03", "Review and approve", "Check the route and options.", "Nothing runs before approval."),
        ("04", "Follow the build", "Watch activity and logs.", "Review the result afterward."),
    )
    for i, (number, title, line1, line2) in enumerate(entries):
        y = 193 + i*82
        body += rect(36, y, 40, 31, t.APRICOT, 3)
        body += text(44, y+22, number, 16, t.CHARCOAL, 700)
        body += text(90, y+19, title, 18, t.PAPER_TEXT, 700)
        body += text(90, y+41, line1, 14) + text(90, y+60, line2, 14)
    body += rect(36, 536, 588, 150, t.FOREST_SLATE, 5)
    body += text(52, 568, "KNOW THE LIMITS", 17, t.SAND, 700)
    for i, line in enumerate((
        "Gitfurl does not find, download or include installers.",
        "Use only trusted installers; a Wine prefix is not isolation.",
        "Compatibility with particular installers is unverified.",
        "A successful exit does not prove the program works.",
    )):
        body += text(52, 595+i*22, line, 14, t.CREAM)
    body += text(36, 726, "Linux x86-64 release / Python 3.11+ / GPL-3.0-or-later", 14)
    body += text(36, 752, "See the user guide and status page for current evidence.", 14)
    body += text(36, 780, "github.com/undecuple/gitfurl", 13, t.PAPER_MUTED)
    return svg(660, 820, "Gitfurl project facts and quick guide", body)


def assets():
    animated, preview, guide = banner(), social(), facts()
    return {"assets/banner.svg": animated, "assets/manual-banner.svg": animated,
            "assets/social-preview.svg": preview, "assets/manual-social-preview.svg": preview,
            "assets/icon.svg": icon(), "docs/project-facts.svg": guide,
            "docs/manual-project-facts.svg": guide}


def render_pngs(root):
    assets_dir = root / "assets"
    for size in (64, 128, 256, 512):
        subprocess.run(["resvg", "-w", str(size), str(assets_dir / "icon.svg"),
                        str(assets_dir / f"icon-{size}.png")], check=True)
    shutil.copyfile(assets_dir / "icon-64.png", root / "src/gitfurl/icon.png")
    subprocess.run(["resvg", str(assets_dir / "social-preview.svg"),
                    str(assets_dir / "social-preview.png")], check=True)
    with tempfile.TemporaryDirectory() as directory:
        files = []
        for size in (16, 32, 48):
            path = Path(directory) / f"icon-{size}.png"
            subprocess.run(["resvg", "-w", str(size), str(assets_dir / "icon.svg"), str(path)],
                           check=True)
            files.append(str(path))
        subprocess.run(["magick", *files, str(assets_dir / "favicon.ico")], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--png", action="store_true")
    args = parser.parse_args()
    for path, content in assets().items():
        (ROOT / path).write_text(content, encoding="utf-8")
    if args.png:
        render_pngs(ROOT)


if __name__ == "__main__":
    main()
