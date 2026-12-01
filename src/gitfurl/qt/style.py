"""One Qt stylesheet, built only from the colours and sizes in gitfurl.theme.

Text sizes scale from the application's font (the desktop's setting): body text is never
smaller than 14 px, and the other sizes keep the booklet's ratios to it."""
from __future__ import annotations

from gitfurl import theme as t

S = t.SPACE
RATIOS = {"body": 14, "small": 12, "heading": 18, "title": 26, "numeral": 44, "mono": 12,
          "wordmark": 26, "dialoglead": 15, "nav": 15}
TEXT_SCALE = 1.0  # the saved text size (viewprefs.TEXT_SIZES); body text stays at least 14 px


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
    base = max(14.0, (app_px or 14.0) * TEXT_SCALE)
    out = {k: round(base * v / 14) for k, v in RATIOS.items()}
    out["mono"] = max(12, round(base * 0.75))  # the plan box stays small beside the text
    return out


def stylesheet(app_px: float | None = None) -> str:
    z = sizes(app_px)
    yellow = t.PRIMARY_ACTION
    return f"""
QWidget {{ font-family: "Open Sans"; font-size: {z['body']}px; color: {t.PAPER_TEXT}; }}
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
          background: transparent; padding: 0; }}
#numeral {{ font-size: {z['numeral']}px; font-weight: 300; color: {t.PAPER_MUTED}; }}
#steptitle {{ font-size: {z['heading']}px; font-weight: bold; color: {t.FOREST_SLATE}; }}
#needed, #section {{ background: {t.PAPER_INPUT}; border: 1px solid {t.CHARCOAL};
                     border-radius: 3px; }}
#needed QLabel, #section QLabel {{ background: transparent; border: none; }}
#section[card="prefix"]:focus {{ border: {t.FOCUS_WIDTH}px solid {t.PAPER_FOCUS_RING}; }}
#needed QLabel#chip {{ border: 1px solid {t.CHARCOAL}; border-radius: 3px; font-weight: bold;
                       min-width: 30px; padding: 1px 4px; background: {t.PAPER}; }}
#needed QLabel#dest {{ color: {t.PAPER_MUTED}; }}
#banner {{ background: {t.PAPER_INPUT}; border: 2px solid {t.PAPER_WARNING};
            border-radius: 3px; }}
#banner QLabel {{ background: transparent; border: none; }}
#inset {{ background: {t.PAPER}; border: 1px solid {t.PAPER_BORDER}; border-radius: 3px; }}
#inset QLabel {{ background: transparent; border: none; }}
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
QLineEdit, QComboBox {{ background: {t.PAPER_INPUT}; border: 1px solid {t.PAPER_BORDER};
                        padding: {S['xs']}px; }}
QLineEdit:focus, QComboBox:focus {{ border: {t.FOCUS_WIDTH}px solid {t.PAPER_FOCUS_RING}; }}
QPlainTextEdit {{ background: {t.PAPER_INPUT}; border: 1px solid {t.PAPER_BORDER};
                  font-family: "DejaVu Sans Mono", "Noto Sans Mono", monospace;
                  font-size: {z['mono']}px; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea#advanced {{ border: 1px solid {t.PAPER_BORDER}; border-radius: 3px; }}
#advancedinner {{ background: {t.PAPER_INPUT}; }}
QCheckBox, QRadioButton {{ spacing: {S['sm']}px; }}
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
QProgressBar::chunk {{ background: {t.WORKSHOP_LIME}; }}
#footer {{ background: {t.PAPER}; border-top: 1px solid {t.PAPER_BORDER}; }}
QDialog {{ background: {t.PAPER_SURFACE}; }}
QTabWidget::pane {{ border: 1px solid {t.PAPER_BORDER}; }}
QTabBar::tab {{ background: {t.PAPER_HOVER}; padding: {S['xs']}px {S['md']}px; }}
QTabBar::tab:selected {{ background: {t.PAPER_INPUT}; font-weight: bold; }}
QDialog #lead {{ font-size: {z['dialoglead']}px; color: {t.CHARCOAL}; }}
QScrollArea#planbox {{ border: 1px solid {t.PAPER_BORDER}; border-radius: 3px; }}
#planinner {{ background: {t.PAPER_INPUT}; }}
#plansection {{ border-top: 1px solid {t.PAPER_BORDER}; }}
#plansection[first="true"] {{ border-top: none; }}
#plansection[zebra="even"] {{ background: {t.PAPER_INPUT}; }}
#plansection[zebra="odd"] {{ background: {t.CREAM}; }}
#plantitle, #plantoggle {{ font-size: {z['body']}px; font-weight: bold; color: {t.CHARCOAL};
                          background: transparent; border: none; padding: 0; }}
#plantoggle:hover {{ text-decoration: underline; }}
#plantoggle:focus {{ color: {t.SELECTION_INK}; }}
#planitem {{ font-size: {z['body']}px; color: {t.CHARCOAL}; background: transparent; }}
#plandetails {{ background: transparent; border: none; color: {t.CHARCOAL};
                font-family: "DejaVu Sans Mono", "Noto Sans Mono", monospace;
                font-size: {z['mono']}px; }}
"""
