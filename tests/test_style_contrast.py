"""The booklet window's colours against WCAG AA, computed from gitfurl.qt.style's tokens: no
Qt, no display and no other tool. Every text and background pair the stylesheet draws reaches
4.5:1 (3:1 for large text), and every part of a control that must be seen (a field's edge,
the progress fill, the focus ring) reaches 3:1, on the light page and on the dark rail."""

import re
import unittest

from gitfurl import theme as t
from gitfurl.qt import style

HEX = re.compile(r"#[0-9A-Fa-f]{6}\b")


class ContrastTests(unittest.TestCase):
    def test_every_listed_pair_reaches_aa(self):
        failing = [f"{look} {what}: {t.contrast_ratio(fg, bg):.2f} < {style.AA[kind]}"
                   for look, what, fg, bg, kind in style.CONTRAST
                   if t.contrast_ratio(fg, bg) < style.AA[kind]]
        self.assertEqual(failing, [])

    def test_both_looks_and_every_kind_are_checked(self):
        looks = {(look, kind) for look, _w, _f, _b, kind in style.CONTRAST}
        for look in ("light", "dark"):
            for kind in ("text", "ui"):
                self.assertIn((look, kind), looks)

    def test_every_text_colour_in_the_stylesheet_is_listed(self):
        """A colour the stylesheet uses for text is in CONTRAST as a foreground, so a new
        colour cannot be added without its ratio being checked."""
        sheet = style.stylesheet(14)
        used = {m.upper() for rule in re.findall(r"(?<![-\w])color:\s*([^;]+);", sheet)
                for m in HEX.findall(rule)}
        listed = {fg.upper() for _l, _w, fg, _b, _k in style.CONTRAST}
        self.assertTrue(used)
        self.assertEqual(used - listed, set())

    def test_the_palette_pairs_reach_aa(self):
        for fg, bg in style.PALETTE_PAIRS:
            with self.subTest(pair=(fg, bg)):
                self.assertGreaterEqual(
                    t.contrast_ratio(style.PALETTE[fg], style.PALETTE[bg]), 4.5)
        for role, colour in style.PALETTE_DISABLED.items():
            self.assertEqual(colour, t.PAPER_MUTED, role)

    def test_the_new_colours_are_the_smallest_change_that_passes(self):
        """INPUT_EDGE and PROGRESS_FILL are theme colours mixed towards black just far
        enough: one per cent less fails."""
        surfaces = (t.PAPER, t.PAPER_INPUT, t.PAPER_SURFACE)
        cases = ((style.INPUT_EDGE, t.PAPER_BORDER, 0.34,
                  lambda c: min(t.contrast_ratio(c, s) for s in surfaces)),
                 (style.PROGRESS_FILL, t.WORKSHOP_LIME, 0.39,
                  lambda c: t.contrast_ratio(c, t.PAPER_BORDER)))
        for token, base, share, ratio in cases:
            with self.subTest(token=token):
                self.assertEqual(token, t.mix(base, "#000000", share))
                self.assertGreaterEqual(ratio(token), 3.0)
                self.assertLess(ratio(t.mix(base, "#000000", share - 0.01)), 3.0)
                self.assertLess(ratio(base), 3.0)  # the colour before the change failed

    def test_fields_and_the_progress_fill_use_the_new_colours(self):
        sheet = style.stylesheet(14)
        self.assertIn(f"QLineEdit, QComboBox {{ background: {t.PAPER_INPUT}; border: 1px solid "
                      f"{style.INPUT_EDGE};", sheet)
        self.assertIn(f"QProgressBar::chunk {{ background: {style.PROGRESS_FILL}; }}", sheet)

    def test_every_kind_of_control_has_a_focus_rule(self):
        sheet = style.stylesheet(14)
        for selector in ("QPushButton:focus", "QPushButton#primary:focus",
                         "QPushButton#link:focus", "QPushButton#navtab:focus",
                         "QToolButton#menubtn:focus", "QPushButton#runcard:focus",
                         "QLineEdit:focus", "QComboBox:focus", "QListWidget:focus",
                         "QPlainTextEdit:focus", "QScrollArea#planbox:focus",
                         "QCheckBox:focus", "QRadioButton:focus", "#plantoggle:focus",
                         '#section[card="prefix"]:focus', '#section[card="result"]:focus',
                         "QTabBar::tab:selected:focus", "#title:focus"):
            self.assertIn(selector, sheet)


if __name__ == "__main__":
    unittest.main()


class TextSizeTests(unittest.TestCase):
    """style.sizes() without Qt: each text size gives its own body size, also when the
    desktop font is small (the 14 px floor applies before the text size)."""

    def body(self, app_px: float, scale: float) -> int:
        old = style.TEXT_SCALE
        style.TEXT_SCALE = scale
        try:
            return style.sizes(app_px)["body"]
        finally:
            style.TEXT_SCALE = old

    def test_larger_is_larger_with_a_small_desktop_font(self):
        for app_px in (10.0, 11.0, 12.0, 14.0, 16.0):
            with self.subTest(app_px=app_px):
                self.assertGreater(self.body(app_px, 1.2), self.body(app_px, 1.0))

    def test_never_under_14(self):
        for app_px in (8.0, 12.0, 14.0):
            with self.subTest(app_px=app_px):
                self.assertGreaterEqual(self.body(app_px, 0.9), 14)
