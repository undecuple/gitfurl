"""One Qt stylesheet, built only from the colours and sizes in gitfurl.theme."""
from __future__ import annotations

from gitfurl import theme as t

S = t.SPACE


def stylesheet() -> str:
    return f"""
QWidget {{ font-family: "Open Sans"; font-size: {t.TYPE['body'] + 1}pt; color: {t.PAPER_TEXT}; }}
QMainWindow, #page {{ background: {t.PAPER}; }}
#side {{ background: {t.CHARCOAL}; }}
#side QLabel {{ color: {t.CREAM}; }}
#wordmark {{ font-size: {t.TYPE['title']}pt; font-weight: bold; }}
#version, #side #muted {{ color: {t.PAPER_BORDER}; font-size: {t.TYPE['caption']}pt; }}
#muted {{ color: {t.PAPER_MUTED}; }}
#title {{ font-size: {t.TYPE['title']}pt; font-weight: bold; border: none;
          background: transparent; padding: 0; }}
#heading {{ font-size: {t.TYPE['lead']}pt; font-weight: bold; }}
#needed {{ background: {t.PAPER_INPUT}; border: 1px solid {t.PAPER_TEXT}; }}
#section {{ background: {t.CREAM}; border: 1px solid {t.PAPER_BORDER}; }}
#numeral {{ font-size: 30pt; font-weight: 300; color: {t.PAPER_MUTED}; }}
#numeral[current="true"] {{ color: {t.PAPER_TEXT}; font-weight: 400; }}
#stagename {{ color: {t.PAPER_MUTED}; }}
#stagename[current="true"] {{ color: {t.PAPER_TEXT}; font-weight: bold; }}
#arrow {{ color: {t.PAPER_BORDER}; font-size: 16pt; }}
#ok {{ color: {t.PAPER_OK}; }}
#warn {{ color: {t.PAPER_WARNING}; }}
#fail {{ color: {t.PAPER_ERROR}; }}
#outcome[tone="ok"] {{ color: {t.PAPER_OK}; font-weight: bold; }}
#outcome[tone="warn"] {{ color: {t.PAPER_WARNING}; font-weight: bold; }}
#outcome[tone="fail"] {{ color: {t.PAPER_ERROR}; font-weight: bold; }}
QPushButton {{ background: {t.PAPER_HOVER}; border: 1px solid {t.PAPER_BORDER};
               padding: {S['xs'] + 2}px {S['md']}px; border-radius: {t.RADIUS}px; }}
QPushButton:hover {{ background: {t.PAPER_BORDER}; }}
QPushButton:focus {{ border: {t.FOCUS_WIDTH}px solid {t.PAPER_FOCUS_RING}; }}
QPushButton:disabled {{ color: {t.PAPER_MUTED}; }}
QPushButton#primary {{ background: {t.PRIMARY_ACTION}; color: {t.CHARCOAL}; font-weight: bold;
                       font-size: {t.TYPE['lead']}pt; padding: {S['sm']}px {S['xl']}px;
                       border: 1px solid {t.shade(t.PRIMARY_ACTION)}; }}
QPushButton#primary:hover {{ background: {t.PRIMARY_HOVER}; }}
QPushButton#primary:focus {{ border: {t.FOCUS_WIDTH}px solid {t.FOCUS_RING_ON_ACCENT}; }}
QPushButton#primary:disabled {{ background: {t.mix(t.PRIMARY_ACTION, t.PAPER, 0.6)};
                                color: {t.PAPER_MUTED}; border-color: {t.PAPER_BORDER}; }}
QPushButton#link {{ background: transparent; border: none; color: {t.SELECTION_INK};
                    text-align: left; padding: {S['xs']}px 0; }}
QPushButton#link:focus {{ border-bottom: {t.FOCUS_WIDTH}px solid {t.PAPER_FOCUS_RING}; }}
QLineEdit, QComboBox {{ background: {t.PAPER_INPUT}; border: 1px solid {t.PAPER_BORDER};
                        padding: {S['xs']}px; }}
QLineEdit:focus, QComboBox:focus {{ border: {t.FOCUS_WIDTH}px solid {t.PAPER_FOCUS_RING}; }}
QPlainTextEdit {{ background: {t.PAPER_INPUT}; border: 1px solid {t.PAPER_BORDER};
                  font-family: monospace; font-size: {t.TYPE['body']}pt; }}
QScrollArea {{ border: none; background: transparent; }}
#advanced {{ background: {t.PAPER_INPUT}; border: 1px solid {t.PAPER_BORDER}; }}
QCheckBox, QRadioButton {{ spacing: {S['sm']}px; }}
QCheckBox:focus, QRadioButton:focus {{ color: {t.SELECTION_INK}; }}
QProgressBar {{ background: {t.PAPER_BORDER}; border: none; max-height: 6px; }}
QProgressBar::chunk {{ background: {t.WORKSHOP_BLUE}; }}
#footer {{ background: {t.PAPER}; border-top: 1px solid {t.PAPER_BORDER}; }}
QDialog {{ background: {t.PAPER_SURFACE}; }}
QTabWidget::pane {{ border: 1px solid {t.PAPER_BORDER}; }}
QTabBar::tab {{ background: {t.PAPER_HOVER}; padding: {S['xs']}px {S['md']}px; }}
QTabBar::tab:selected {{ background: {t.PAPER_INPUT}; font-weight: bold; }}
"""
