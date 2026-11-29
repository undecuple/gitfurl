"""Colours, spacing, type sizes, the corner radius and the contrast maths. No tkinter here,
so it can be tested without a display. gitfurl.widgets and gitfurl.gui draw with these."""

from __future__ import annotations

# Warm instruction-manual palette. Existing widget names remain compatible.
CHARCOAL = "#222B29"
FOREST_SLATE = "#303C37"
APRICOT = "#E9A66C"
MINT_SAGE = "#A4D7C2"
CREAM = "#FAF2E5"
CORAL = "#F3A49A"
PAPER = "#F5EBD9"
PAPER_TEXT = "#37483F"
PAPER_MUTED = "#646C60"
PAPER_BORDER = "#D6CBB8"
SAND = "#F2C58A"

# Saturated Workshop interface roles. Keep semantic status and icon colours independent.
WORKSHOP_RED = "#E23839"
WORKSHOP_YELLOW = "#FACC30"
WORKSHOP_BLUE = "#158FC2"
WORKSHOP_ORANGE = "#F65A1D"
WORKSHOP_LIME = "#9BC837"
WORKSHOP_STAGE = "#E4F2F6"
PRIMARY_ACTION = WORKSHOP_YELLOW
PRIMARY_HOVER = "#FFE06B"
SELECTION_INK = "#00678F"

# Legacy model colours (the shared assembly renderer will migrate separately).
TANGERINE = "#F4A261"
SUNSHINE = "#F6CF57"
BRICK_CORAL = "#E77C73"
SKY_BLUE = "#79ADD9"
BRICK_MINT = "#83C5A5"
LAVENDER = "#B5A0D9"

# Light-sheet semantic counterparts, chosen for legibility on cream/paper.
PAPER_SURFACE = CREAM
PAPER_OK = "#365F4D"
PAPER_WARNING = "#754B25"
PAPER_ERROR = "#8B3F36"
PAPER_HOVER = "#E9DECB"
PAPER_INPUT = "#FFFAF0"
PAPER_SURFACES = (PAPER, PAPER_SURFACE, PAPER_INPUT)


def paper_ink(colour):
    """Translate dark-shell semantic ink to accessible ink on a light sheet."""
    return {CREAM: PAPER_TEXT, PAPER_BORDER: PAPER_MUTED, MINT_SAGE: PAPER_OK,
            SAND: PAPER_WARNING, CORAL: PAPER_ERROR}.get(colour, colour)


BG, PANEL, SIDE, LINE, FG = CHARCOAL, FOREST_SLATE, CHARCOAL, "#52645B", CREAM
ORANGE, AMBER, YELLOW, CYAN, MUTED, RED = (
    APRICOT, SAND, SAND, MINT_SAGE, PAPER_BORDER, CORAL)
HOVER, ACCENTS = "#596D62", [APRICOT, SAND, MINT_SAGE, CORAL]
DISABLED_FILL = "#3F4B44"       # a disabled plain button
DISABLED_ACCENT = "#594536"     # a disabled accent button

# One spacing scale (pixels), one type scale (points), one corner radius (0: bricks are square).
SPACE = {"xs": 4, "sm": 8, "md": 12, "lg": 16, "xl": 24}
TYPE = {"caption": 9, "body": 10, "lead": 12, "title": 22}
RADIUS = 0
STUD_H = 4  # how far a brick's studs stand above its top edge (pixels)
FOCUS_WIDTH = 2

# Every text colour on every background it is drawn on: (name, text, background).
# Body text must reach 4.5:1 (WCAG AA); tests/test_gitfurl.py checks the list.
TEXT_PAIRS = [
    ("body on page", FG, BG), ("body on card", FG, PANEL), ("body on sidebar", FG, SIDE),
    ("muted on page", MUTED, BG), ("muted on card", MUTED, PANEL),
    ("muted on sidebar", MUTED, SIDE),
    ("accent button label", BG, PRIMARY_ACTION), ("accent button label hover", BG, PRIMARY_HOVER),
    ("selected option label", SELECTION_INK, WORKSHOP_STAGE),
    ("plain button label", FG, LINE), ("plain button label hover", FG, HOVER),
    ("ghost button label hover", FG, HOVER),
    ("disabled plain label", MUTED, DISABLED_FILL),
    ("disabled accent label", MUTED, DISABLED_ACCENT),
    ("ok on card", CYAN, PANEL), ("ok on page", CYAN, BG), ("ok on footer", CYAN, SIDE),
    ("warning on card", AMBER, PANEL), ("warning on page", AMBER, BG),
    ("warning on footer", AMBER, SIDE),
    ("notice on page", YELLOW, BG),
    ("error on card", RED, PANEL), ("error on page", RED, BG), ("error on footer", RED, SIDE),
    ("selected nav label", FG, LINE),
    ("instruction text", PAPER_TEXT, PAPER),
    ("instruction secondary text", PAPER_MUTED, PAPER),
    ("instruction accent label", CHARCOAL, PRIMARY_ACTION),
    ("instruction active label", CHARCOAL, PRIMARY_ACTION),
    *[(f"paper {name} on {surface}", ink, surface)
      for name, ink in (("body", PAPER_TEXT), ("muted", PAPER_MUTED),
                        ("ok", PAPER_OK), ("warning", PAPER_WARNING), ("error", PAPER_ERROR))
      for surface in PAPER_SURFACES],
    ("finished step label", CHARCOAL, MINT_SAGE),
    ("upcoming step label", FG, LINE),
]
# Non-text parts that must stay visible (3:1, WCAG 1.4.11): the focus ring on the surfaces
# a control can sit on.
FOCUS_RING = ORANGE
FOCUS_RING_ON_ACCENT = CHARCOAL
PAPER_FOCUS_RING = PAPER_TEXT
FOCUS_SURFACES = [BG, PANEL, SIDE]


def preferred_font(families, size=10, bold=False):
    """Choose installed open fonts by role without downloading or registering anything."""
    headings = ("Exo 2", "Open Sans", "Noto Sans", "Roboto")
    body = ("Open Sans", "Noto Sans", "Roboto", "Exo 2")
    preference = headings if size >= TYPE["title"] or (bold and size >= TYPE["lead"]) else body
    available = {name.casefold(): name for name in families}
    for name in (*preference, "Adwaita Sans", "Cantarell", "Inter", "DejaVu Sans"):
        if name.casefold() in available:
            return available[name.casefold()]
    return "sans-serif"


def _channel(c: int) -> float:
    s = c / 255
    return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4


def luminance(colour: str) -> float:
    """Relative luminance of '#rrggbb' (WCAG 2.x)."""
    h = colour.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _channel(r) + 0.7152 * _channel(g) + 0.0722 * _channel(b)


def contrast_ratio(a: str, b: str) -> float:
    """WCAG contrast ratio between two '#rrggbb' colours, 1.0 to 21.0."""
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def mix(colour: str, other: str, t: float) -> str:
    """'#rrggbb' moved a fraction t (0 to 1) of the way towards other."""
    a = [int(colour[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(a, b))


def lit(colour: str) -> str:
    """The lit edge of a brick of this colour."""
    return mix(colour, "#FFFFFF", 0.3)


def shade(colour: str) -> str:
    """The shaded edge of a brick of this colour."""
    return mix(colour, "#000000", 0.4)
