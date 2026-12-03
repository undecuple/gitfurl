"""One Qt stylesheet, built only from the colours and sizes in gitfurl.theme.

Text sizes scale from the application's font (the desktop's setting): body text is never
smaller than 14 px, and the other sizes keep the booklet's ratios to it.

Two looks share it: the light page (paper) and the dark rail on the left. CONTRAST lists every
text and background pair the stylesheet draws, and every part of a control that must be seen
(a field's edge, the progress fill, the focus ring), with the WCAG AA level each must reach;
tests/test_qt_access.py checks them. PALETTE pins Qt's own colours to the same light ones, so
a dark desktop theme cannot put dark text on a dark menu, tooltip or list."""
from __future__ import annotations

from gitfurl import theme as t

S = t.SPACE
RATIOS = {"body": 14, "small": 12, "heading": 18, "title": 26, "numeral": 44, "mono": 12,
          "wordmark": 26, "dialoglead": 15, "nav": 15}
TEXT_SCALE = 1.0  # the saved text size (viewprefs.TEXT_SIZES); body text stays at least 14 px

# The window's own colours beside gitfurl.theme's, each the smallest change of a theme colour
# that reaches WCAG AA (3:1 for a part of a control):
INPUT_EDGE = "#8D8679"  # a field's edge: theme.PAPER_BORDER mixed 34 % towards black
PROGRESS_FILL = "#5F7A22"  # the progress fill: theme.WORKSHOP_LIME mixed 39 % towards black
AA = {"text": 4.5, "large": 3.0, "ui": 3.0}  # body text; large text; parts of controls

_PAPERS = (("page", t.PAPER), ("box", t.PAPER_INPUT), ("dialog", t.PAPER_SURFACE))
# (look, what, foreground, background, kind): kind is a key of AA
CONTRAST = [
    # the light page
    *[("light", f"{what} on the {where}", ink, paper, "text")
      for what, ink in (("body text", t.PAPER_TEXT), ("headings", t.CHARCOAL),
                        ("step titles", t.FOREST_SLATE), ("muted text", t.PAPER_MUTED),
                        ("ok text", t.PAPER_OK), ("warning text", t.PAPER_WARNING),
                        ("error text", t.PAPER_ERROR), ("links", t.SELECTION_INK))
      for where, paper in _PAPERS],
    ("light", "button label", t.PAPER_TEXT, t.PAPER_HOVER, "text"),
    ("light", "button label, hover", t.PAPER_TEXT, t.PAPER_BORDER, "text"),
    ("light", "tab label", t.PAPER_TEXT, t.PAPER_HOVER, "text"),
    ("light", "Build it label", t.CHARCOAL, t.PRIMARY_ACTION, "text"),
    ("light", "Build it label, hover", t.CHARCOAL, t.PRIMARY_HOVER, "text"),
    ("light", "current run stage", t.CHARCOAL, t.CREAM, "text"),
    ("light", "selected text", t.PAPER_INPUT, t.SELECTION_INK, "text"),
    ("light", "menu item, highlighted", t.PAPER_INPUT, t.SELECTION_INK, "text"),
    ("light", "tooltip", t.PAPER_TEXT, t.PAPER_INPUT, "text"),
    ("light", "step numeral (44 px)", t.PAPER_MUTED, t.PAPER, "large"),
    *[("light", f"focus ring on the {where}", t.PAPER_FOCUS_RING, paper, "ui")
      for where, paper in (*_PAPERS, ("button", t.PAPER_HOVER))],
    ("light", "focus ring on Build it", t.FOCUS_RING_ON_ACCENT, t.PRIMARY_ACTION, "ui"),
    *[("light", f"field edge on the {where}", INPUT_EDGE, paper, "ui")
      for where, paper in _PAPERS],
    ("light", "switch edge", t.CHARCOAL, t.PAPER_INPUT, "ui"),
    ("light", "switch, on", t.SELECTION_INK, t.PAPER_INPUT, "ui"),
    ("light", "progress fill on its track", PROGRESS_FILL, t.PAPER_BORDER, "ui"),
    ("light", "progress fill on the page", PROGRESS_FILL, t.PAPER, "ui"),
    ("light", "current stage mark", t.WORKSHOP_BLUE, t.CREAM, "ui"),
    # the dark rail
    ("dark", "rail text", t.CREAM, t.CHARCOAL, "text"),
    ("dark", "page tab, selected or hover", t.CREAM, t.FOREST_SLATE, "text"),
    ("dark", "version", t.PAPER_BORDER, t.CHARCOAL, "text"),
    ("dark", "focus ring on the rail", t.CREAM, t.CHARCOAL, "ui"),
    ("dark", "focus ring on a selected tab", t.CREAM, t.FOREST_SLATE, "ui"),
    *[("dark", f"{page} tab mark", colour, t.FOREST_SLATE, "ui")
      for page, colour in (("Build", t.WORKSHOP_BLUE), ("Library", t.WORKSHOP_ORANGE),
                           ("History", t.WORKSHOP_LIME), ("Settings", t.WORKSHOP_YELLOW))],
]
# Qt's palette roles (QPalette.ColorRole names): the light look, whatever the desktop's theme
PALETTE = {
    "Window": t.PAPER, "WindowText": t.PAPER_TEXT, "Base": t.PAPER_INPUT,
    "AlternateBase": t.CREAM, "Text": t.PAPER_TEXT, "Button": t.PAPER_HOVER,
    "ButtonText": t.PAPER_TEXT, "Highlight": t.SELECTION_INK, "HighlightedText": t.PAPER_INPUT,
    "ToolTipBase": t.PAPER_INPUT, "ToolTipText": t.PAPER_TEXT,
    "PlaceholderText": t.PAPER_MUTED, "Link": t.SELECTION_INK, "BrightText": t.PAPER_INPUT,
}
PALETTE_DISABLED = {"WindowText": t.PAPER_MUTED, "Text": t.PAPER_MUTED,
                    "ButtonText": t.PAPER_MUTED}
# what the palette draws on what (checked with CONTRAST)
PALETTE_PAIRS = [("WindowText", "Window"), ("Text", "Base"), ("ButtonText", "Button"),
                 ("HighlightedText", "Highlight"), ("ToolTipText", "ToolTipBase"),
                 ("PlaceholderText", "Base"), ("Link", "Base"), ("Text", "AlternateBase")]


def sizes(app_px: float | None = None) -> dict[str, int]:
    """Pixel sizes from the application font's pixel size (None: ask Qt, else 14)."""
    if app_px is None:
        try:
            from PySide6.QtGui import QGuiApplication

            app = QGuiApplication.instance()
            font = app.font() if app is not None else None
            screen = app.primaryScreen() if app is not None else None
            if font is not None and font.pixelSize() > 0:
                app_px = font.pixelSize()
            elif font is not None and font.pointSizeF() > 0:
                dpi = screen.logicalDotsPerInch() if screen is not None else 96.0
                app_px = font.pointSizeF() * dpi / 72
        except ImportError:
            app_px = None
    # The 14 px floor applies before the text size too, so Larger is larger even when the
    # desktop font is small (11 px * 1.2 would stay under the floor).
    base = max(14.0, max(14.0, app_px or 14.0) * TEXT_SCALE)
    out = {k: round(base * v / 14) for k, v in RATIOS.items()}
    out["mono"] = max(12, round(base * 0.75))  # the plan box stays small beside the text
    return out


def stylesheet(app_px: float | None = None) -> str:
    z = sizes(app_px)
    yellow = t.PRIMARY_ACTION
    return f"""
QWidget {{ font-family: "Open Sans"; font-size: {z['body']}px; color: {t.PAPER_TEXT};
           selection-background-color: {t.SELECTION_INK}; selection-color: {t.PAPER_INPUT}; }}
QToolTip {{ color: {t.PAPER_TEXT}; background: {t.PAPER_INPUT}; border: 1px solid {INPUT_EDGE};
            padding: {S['xs']}px; }}
QMenu {{ color: {t.PAPER_TEXT}; background: {t.PAPER_INPUT}; border: 1px solid {INPUT_EDGE};
         padding: {S['xs']}px 0; }}
QMenu::item {{ padding: {S['xs']}px {S['xl']}px; background: transparent; }}
QMenu::item:selected {{ color: {t.PAPER_INPUT}; background: {t.SELECTION_INK}; }}
QMenu::item:disabled {{ color: {t.PAPER_MUTED}; }}
QMainWindow, #page {{ background: {t.PAPER}; }}
#side {{ background: {t.CHARCOAL}; }}
#side QLabel {{ color: {t.CREAM}; }}
#wordmark {{ font-size: {z['wordmark']}px; font-weight: bold; }}
#version {{ font-size: {z['small']}px; }}
#side #version {{ color: {t.PAPER_BORDER}; }}
QToolButton#menubtn {{ color: {t.CREAM}; background: transparent;
                       border: 1px solid {t.FOREST_SLATE}; border-radius: 3px;
                       padding: 2px {S['sm']}px; }}
QToolButton#menubtn:hover {{ background: {t.FOREST_SLATE}; }}
QToolButton#menubtn:focus {{ border: {t.FOCUS_WIDTH}px solid {t.CREAM}; }}
QToolButton#menubtn::menu-indicator {{ image: none; }}
QPushButton#navtab {{ color: {t.CREAM}; background: transparent; border: none;
                      border-left: 5px solid transparent; text-align: left;
                      font-size: {z['nav']}px; padding: {S['sm']}px {S['md']}px;
                      min-height: 30px; }}
QPushButton#navtab:hover {{ background: {t.FOREST_SLATE}; }}
QPushButton#navtab:focus {{ outline: none; border-right: {t.FOCUS_WIDTH}px solid {t.CREAM}; }}
QPushButton#navtab:checked {{ background: {t.FOREST_SLATE}; }}
QPushButton#navtab[selected="true"] {{ font-weight: bold; }}
QPushButton#navtab[accent="build"]:checked {{ border-left-color: {t.WORKSHOP_BLUE}; }}
QPushButton#navtab[accent="library"]:checked {{ border-left-color: {t.WORKSHOP_ORANGE}; }}
QPushButton#navtab[accent="history"]:checked {{ border-left-color: {t.WORKSHOP_LIME}; }}
QPushButton#navtab[accent="settings"]:checked {{ border-left-color: {t.WORKSHOP_YELLOW}; }}
#grouptitle {{ font-size: {z['heading']}px; font-weight: bold; color: {t.CHARCOAL}; }}
#settingname {{ font-weight: bold; color: {t.CHARCOAL}; }}
#settingvalue {{ color: {t.CHARCOAL}; }}
#savestatus[state="saved"] {{ color: {t.PAPER_OK}; font-weight: bold; }}
#savestatus[state="pending"] {{ color: {t.PAPER_WARNING}; }}
#savestatus[state="error"] {{ color: {t.PAPER_ERROR}; font-weight: bold; }}
#gamescheck {{ color: {t.PAPER_MUTED}; font-size: {z['small']}px; }}
#gamescheck[state="error"] {{ color: {t.PAPER_ERROR}; }}
QPushButton#runcard {{ background: {t.PAPER_INPUT}; border: 1px solid {t.PAPER_BORDER};
                       border-left: 5px solid {t.PAPER_BORDER}; border-radius: 3px;
                       text-align: left; padding: 0; }}
QPushButton#runcard:hover {{ border-color: {t.CHARCOAL}; }}
QPushButton#runcard:focus {{ border: {t.FOCUS_WIDTH}px solid {t.PAPER_FOCUS_RING};
                             border-left: 5px solid {t.PAPER_FOCUS_RING}; }}
#cardname {{ font-weight: bold; color: {t.CHARCOAL}; }}
#cardoutcome {{ color: {t.CHARCOAL}; }}
#cardstate {{ font-size: {z['small']}px; font-weight: bold; padding: 1px 6px;
              border: 1px solid {t.CHARCOAL}; border-radius: 3px; }}
#cardstate[state="built"] {{ color: {t.PAPER_OK}; }}
#cardstate[state="stopped"], #cardstate[state="ended"] {{ color: {t.PAPER_WARNING}; }}
#cardstate[state="failed"] {{ color: {t.PAPER_ERROR}; }}
#cardstate[state="unfinished"] {{ color: {t.PAPER_MUTED}; }}
#cardstate[state="ready"] {{ color: {t.PAPER_OK}; }}
#cardstate[state="incomplete"] {{ color: {t.PAPER_WARNING}; }}
#lead[tone="ok"] {{ color: {t.PAPER_OK}; }}
#lead[tone="warn"] {{ color: {t.PAPER_WARNING}; }}
#lead[tone="fail"] {{ color: {t.PAPER_ERROR}; }}
QPlainTextEdit#steps {{ font-family: "Open Sans"; font-size: {z['body']}px;
                        color: {t.CHARCOAL}; }}
#pagetitle {{ font-size: {z['title']}px; font-weight: bold; color: {t.CHARCOAL}; }}
#muted, #houselabel {{ color: {t.PAPER_MUTED}; font-size: {z['small']}px; }}
#muted[tone="warn"] {{ color: {t.PAPER_WARNING}; }}
#houselabel[failed="true"] {{ color: {t.PAPER_ERROR}; font-weight: bold; }}
#lead {{ font-size: {z['body']}px; }}
#title {{ font-size: {z['title']}px; font-weight: bold; border: none;
          border-bottom: {t.FOCUS_WIDTH}px solid transparent;
          margin-top: -{t.FOCUS_WIDTH}px; background: transparent; padding: 0; }}
#title:focus {{ border-bottom: {t.FOCUS_WIDTH}px solid {t.PAPER_FOCUS_RING}; }}
#numeral {{ font-size: {z['numeral']}px; font-weight: 300; color: {t.PAPER_MUTED}; }}
#steptitle {{ font-size: {z['heading']}px; font-weight: bold; color: {t.FOREST_SLATE}; }}
#needed, #section {{ background: {t.PAPER_INPUT}; border: 1px solid {t.CHARCOAL};
                     border-radius: 3px; }}
#needed QLabel, #section QLabel {{ background: transparent; border: none; }}
#section[card="prefix"]:focus, #section[card="result"]:focus {{
    border: {t.FOCUS_WIDTH}px solid {t.PAPER_FOCUS_RING}; }}
#needed QLabel#chip {{ border: 1px solid {t.CHARCOAL}; border-radius: 3px; font-weight: bold;
                       min-width: 30px; padding: 1px 4px; background: {t.PAPER}; }}
#needed QLabel#dest {{ color: {t.PAPER_MUTED}; }}
#banner {{ background: {t.PAPER_INPUT}; border: 2px solid {t.PAPER_WARNING};
            border-radius: 3px; }}
#banner QLabel {{ background: transparent; border: none; }}
#inset {{ background: {t.PAPER}; border: 1px solid {t.PAPER_BORDER}; border-radius: 3px; }}
#inset QLabel {{ background: transparent; border: none; }}
#inset[chosen="true"] {{ border: 2px solid {t.FOREST_SLATE}; }}
#routechosen {{ color: {t.FOREST_SLATE}; font-size: {z['small']}px; font-weight: bold; }}
#routestate {{ font-weight: bold; color: {t.PAPER_MUTED}; }}
#routestate[state="yes"] {{ color: {t.PAPER_OK}; }}
#routestate[state="no"] {{ color: {t.PAPER_WARNING}; }}
#methodname {{ font-weight: bold; color: {t.CHARCOAL}; }}
#subnum {{ font-weight: bold; color: {t.PAPER_MUTED}; }}
#subtitle {{ font-weight: bold; color: {t.FOREST_SLATE}; }}
#stagenum {{ font-size: {z['heading']}px; font-weight: 300; color: {t.PAPER_MUTED}; }}
#stagename {{ font-size: {z['small']}px; color: {t.PAPER_MUTED}; }}
#stagenum[state="current"], #stagename[state="current"] {{ color: {t.FOREST_SLATE};
    font-weight: bold; }}
#stagenum[state="done"] {{ color: {t.PAPER_OK}; font-weight: bold; }}
#runstage {{ color: {t.PAPER_MUTED}; padding: 1px 4px; }}
#runstage[state="current"] {{ color: {t.CHARCOAL}; font-weight: bold;
    background: {t.CREAM}; border-left: 3px solid {t.WORKSHOP_BLUE}; }}
#runstage[state="done"] {{ color: {t.PAPER_OK}; }}
#arrow {{ color: {t.PAPER_MUTED}; font-size: {z['heading']}px; }}
#ok {{ color: {t.PAPER_OK}; }}
#warn {{ color: {t.PAPER_WARNING}; }}
#fail {{ color: {t.PAPER_ERROR}; }}
#outcome {{ font-size: {z['heading']}px; font-weight: bold; }}
#outcome[tone="ok"] {{ color: {t.PAPER_OK}; }}
#outcome[tone="warn"] {{ color: {t.PAPER_WARNING}; }}
#outcome[tone="fail"] {{ color: {t.PAPER_ERROR}; }}
QPushButton {{ background: {t.PAPER_HOVER}; border: 1px solid {t.PAPER_BORDER};
               border-bottom: 2px solid {t.shade(t.PAPER_HOVER)};
               padding: {S['xs'] + 2}px {S['md']}px; border-radius: 3px; }}
QPushButton:hover {{ background: {t.PAPER_BORDER}; }}
QPushButton:focus {{ border: {t.FOCUS_WIDTH}px solid {t.PAPER_FOCUS_RING}; }}
QPushButton:disabled {{ color: {t.PAPER_MUTED}; }}
QPushButton#primary {{ background: {yellow}; color: {t.CHARCOAL}; font-weight: bold;
    font-size: {z['heading']}px; min-height: 37px; padding: 0 {S['xl'] + S['sm']}px;
    border: 1px solid {t.shade(yellow)}; border-top: 2px solid {t.lit(yellow)};
    border-bottom: 3px solid {t.shade(yellow)}; border-radius: 4px; }}
QPushButton#primary:hover {{ background: {t.PRIMARY_HOVER}; }}
QPushButton#primary:pressed {{ border-bottom-width: 1px; border-top-width: 4px; }}
QPushButton#primary:focus {{ border-left: {t.FOCUS_WIDTH}px solid {t.FOCUS_RING_ON_ACCENT};
    border-right: {t.FOCUS_WIDTH}px solid {t.FOCUS_RING_ON_ACCENT}; }}
QPushButton#primary:disabled {{ background: {t.mix(yellow, t.PAPER, 0.6)};
    color: {t.PAPER_MUTED}; border-color: {t.PAPER_BORDER}; }}
QPushButton#link {{ background: transparent; border: none; color: {t.SELECTION_INK};
                    text-align: left; padding: {S['xs']}px 0; }}
QPushButton#link:focus {{ border-bottom: {t.FOCUS_WIDTH}px solid {t.PAPER_FOCUS_RING}; }}
QLineEdit, QComboBox {{ background: {t.PAPER_INPUT}; border: 1px solid {INPUT_EDGE};
                        padding: {S['xs']}px; }}
QListWidget {{ background: {t.PAPER_INPUT}; border: 1px solid {INPUT_EDGE}; }}
QLineEdit:focus, QComboBox:focus, QListWidget:focus, QPlainTextEdit:focus,
QScrollArea#planbox:focus, QScrollArea#routemethods:focus {{
    border: {t.FOCUS_WIDTH}px solid {t.PAPER_FOCUS_RING}; }}
QPlainTextEdit {{ background: {t.PAPER_INPUT}; border: 1px solid {t.PAPER_BORDER};
                  font-family: "DejaVu Sans Mono", "Noto Sans Mono", monospace;
                  font-size: {z['mono']}px; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea#advanced, QScrollArea#routemethods {{
    border: 1px solid {t.PAPER_BORDER}; border-radius: 3px; }}
#advancedinner {{ background: {t.PAPER_INPUT}; }}
QCheckBox, QRadioButton {{ spacing: {S['sm']}px; padding: 0 2px; border-radius: 3px;
                           border: {t.FOCUS_WIDTH}px solid transparent;
                           margin: -{t.FOCUS_WIDTH}px 0; }}
QCheckBox:focus, QRadioButton:focus {{ border-color: {t.PAPER_FOCUS_RING}; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: 16px; height: 16px;
    border: 1px solid {t.CHARCOAL}; background: {t.PAPER_INPUT}; }}
QCheckBox::indicator {{ border-radius: 2px; }}
QRadioButton::indicator {{ border-radius: 8px; }}
QCheckBox::indicator:checked {{ background: {t.SELECTION_INK}; }}
QRadioButton::indicator:checked {{ background: qradialgradient(cx: 0.5, cy: 0.5, radius: 0.5,
    fx: 0.5, fy: 0.5, stop: 0 {t.SELECTION_INK}, stop: 0.55 {t.SELECTION_INK},
    stop: 0.62 {t.PAPER_INPUT}, stop: 1 {t.PAPER_INPUT}); }}
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{
    border-color: {t.PAPER_BORDER}; background: {t.PAPER}; }}
QCheckBox:disabled, QRadioButton:disabled {{ color: {t.PAPER_MUTED}; }}
QCheckBox:focus, QRadioButton:focus {{ color: {t.SELECTION_INK}; }}
QProgressBar {{ background: {t.PAPER_BORDER}; border: none; max-height: 6px; }}
QProgressBar::chunk {{ background: {PROGRESS_FILL}; }}
#footer {{ background: {t.PAPER}; border-top: 1px solid {t.PAPER_BORDER}; }}
QDialog {{ background: {t.PAPER_SURFACE}; }}
QTabWidget::pane {{ border: 1px solid {t.PAPER_BORDER}; }}
QTabBar::tab {{ background: {t.PAPER_HOVER}; padding: {S['xs']}px {S['md']}px; }}
QTabBar::tab:selected {{ background: {t.PAPER_INPUT}; font-weight: bold; }}
QTabBar:focus {{ outline: none; }}
QTabBar::tab {{ border-bottom: {t.FOCUS_WIDTH}px solid transparent; }}
QTabBar::tab:selected:focus {{ border-bottom: {t.FOCUS_WIDTH}px solid {t.PAPER_FOCUS_RING}; }}
QDialog #lead {{ font-size: {z['dialoglead']}px; color: {t.CHARCOAL}; }}
QScrollArea#planbox {{ border: 1px solid {t.PAPER_BORDER}; border-radius: 3px; }}
#planinner {{ background: {t.PAPER_INPUT}; }}
#plansection {{ border-top: 1px solid {t.PAPER_BORDER}; }}
#plansection[first="true"] {{ border-top: none; }}
#plansection[zebra="even"] {{ background: {t.PAPER_INPUT}; }}
#plansection[zebra="odd"] {{ background: {t.CREAM}; }}
#plantitle, #plantoggle {{ font-size: {z['body']}px; font-weight: bold; color: {t.CHARCOAL};
                          background: transparent; border: none; padding: 0; }}
#plantoggle {{ border-bottom: {t.FOCUS_WIDTH}px solid transparent; }}
#plantoggle:hover {{ text-decoration: underline; }}
#plantoggle:focus {{ color: {t.SELECTION_INK};
                     border-bottom: {t.FOCUS_WIDTH}px solid {t.PAPER_FOCUS_RING}; }}
#planitem {{ font-size: {z['body']}px; color: {t.CHARCOAL}; background: transparent; }}
#plandetails {{ background: transparent; border: none; color: {t.CHARCOAL};
                font-family: "DejaVu Sans Mono", "Noto Sans Mono", monospace;
                font-size: {z['mono']}px; }}
"""
