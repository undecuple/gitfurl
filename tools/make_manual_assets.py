#!/usr/bin/env python3
"""Generate the canonical manual artwork. Use --png for raster exports (resvg, magick)."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from gitfurl import theme as t
from gitfurl.assembly_art import APP_MILESTONES, APP_MODEL, svg_group
from gitfurl.pixelfont import BIG

ROOT = Path(__file__).resolve().parent.parent
FONT = "DejaVu Sans, Liberation Sans, sans-serif"
BRAND_FONT = "'DejaVu Sans', 'Liberation Sans', sans-serif"


def rect(x, y, w, h, fill, radius=0):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}"/>'


def text(x, y, value, size, ink=t.PAPER_TEXT, weight=400):
    return (f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
            f'fill="{ink}">{escape(value)}</text>')


def svg(w, h, title, body):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" '
            f'width="{w}" height="{h}" role="img" aria-labelledby="title" '
            f'font-family="{FONT}"><title id="title">{escape(title)}</title>{body}</svg>\n')


def _layout_text(x, y, value, size, ink, weight):
    family = "'Exo 2'" if weight >= 700 else "'Open Sans'"
    return (f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
            f'font-family="{family}, {BRAND_FONT}" fill="{ink}">{escape(value)}</text>')


def _animation(x, y, scale, background):
    css = [".build-stage{opacity:0}.build-final{opacity:1}",
           "@media (prefers-reduced-motion:no-preference){"]
    groups = []
    for i, count in enumerate(APP_MILESTONES):
        start = i * 16
        final = i == len(APP_MILESTONES) - 1
        end = 100 if final else (i+1) * 16
        name = f"build-{i}"
        css.append(f".{name}{{animation:{name} 12s steps(1,end) infinite}}")
        if i == 0:
            frames = f"0%{{opacity:1}}{end}%{{opacity:0}}100%{{opacity:0}}"
        elif final:
            frames = f"0%{{opacity:0}}{start}%{{opacity:1}}100%{{opacity:1}}"
        else:
            frames = f"0%{{opacity:0}}{start}%{{opacity:1}}{end}%{{opacity:0}}100%{{opacity:0}}"
        css.append(f"@keyframes {name}{{{frames}}}")
        klass = f"build-stage {name}" + (" build-final" if final else "")
        art = svg_group(count, background, lit=final, model=APP_MODEL)
        groups.append(f'<g class="{klass}">{art}</g>')
    css.append("}")
    return (f'<g transform="translate({x} {y}) scale({scale})">'
            + "<style>" + "".join(css) + "</style>" + "".join(groups) + "</g>")


def _brand(name):
    layouts = json.loads((ROOT / "tools" / "manual_layouts.json").read_text(encoding="utf-8"))
    layout = layouts[name]
    out = []
    for kind, *args in layout["items"]:
        if kind == "rect":
            out.append(rect(*args))
        elif kind == "text":
            out.append(_layout_text(*args))
        elif kind == "art":
            count, x, y, scale, background, lit = args
            out.append(f'<g transform="translate({x} {y}) scale({scale})">'
                       + svg_group(count, background, lit=lit, model=APP_MODEL) + "</g>")
        elif kind == "animation":
            out.append(_animation(*args))
        else:
            raise ValueError(f"unknown manual layout item: {kind}")
    return svg(layout["width"], layout["height"], layout["title"], "".join(out))


def banner():
    return _brand("banner")


def social():
    return _brand("social")


def facts():
    return _brand("facts")


def icon():
    """Keep the original block-letter g, now on a warm forest-slate pegged plate."""
    body = rect(0, 0, 256, 256, t.CHARCOAL, 36)
    body += rect(14, 18, 228, 228, "#18221D", 28)
    body += rect(14, 11, 228, 228, t.FOREST_SLATE, 28)
    body += rect(20, 17, 216, 216, "#3D4B44", 23)
    glyph = BIG["g"]

    def circle(x, y, radius, fill):
        return f'<circle cx="{x}" cy="{y}" r="{radius}" fill="{fill}"/>'

    # Pegs are subdued so the letter remains the first read at desktop sizes.
    for row in range(7):
        for col in range(7):
            if 1 <= row <= 5 and 1 <= col <= 5 and glyph[row-1][col-1] == "X":
                continue
            x, y = 38 + col*30, 35 + row*30
            body += circle(x, y+3, 9, "#28332E")
            body += circle(x, y, 9, "#4D6054")
            body += circle(x, y-1, 7, "#54675C")

    # Cover the original glyph with smooth one- and two-cell tiles.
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
        if args.check:
            if target.read_bytes() != data:
                raise SystemExit(f"regenerate {path}")
        else:
            target.write_bytes(data)
    if args.png:
        render_pngs(ROOT)
    elif args.social_png:
        render_social_png(ROOT)


if __name__ == "__main__":
    main()
