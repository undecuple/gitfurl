"""The booklet window's route card: "Unpack natively" and "Setup under Wine/Proton" side by
side, the chosen one marked, the columns stacked when the card is narrow, the methods with
their status (in a fixed-height scroll box past four), and "Unpack natively instead" only
when the native route is possible but not chosen. Offscreen; synthetic installers and
archives in a temporary folder only; nothing is run. Skipped when PySide6 is not installed."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    import PySide6  # noqa: F401
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

from PySide6.QtGui import QAccessible
from PySide6.QtWidgets import QLabel

try:
    from farc_writer import F
    from test_method_status import several_blocks
    from test_qt_clipping import cut_off
    from test_qt_parity_gaps import GapBase
except ImportError:  # python -m unittest tests.test_qt_route_card
    from tests.farc_writer import F
    from tests.test_method_status import several_blocks
    from tests.test_qt_clipping import cut_off
    from tests.test_qt_parity_gaps import GapBase

from gitfurl import planview
from gitfurl.qt import routecard
from gitfurl.qt import style
from gitfurl.qt import window as qw


def setUpModule():
    qw.application()


class RouteCardTests(GapBase):
    def use(self, blocks=None):
        if blocks is not None:
            for p in self.src.glob("*.bin"):
                p.unlink()
            self.arc("NAME-01.bin", blocks)
        self.win.set_installer(str(self.setup))
        return self.win.card

    def test_both_columns_and_the_native_mark(self):
        card = self.use()
        self.assertEqual(self.win.page.route, "native")
        self.assertTrue(card.isVisibleTo(self.win))
        self.assertTrue(card.native_col.isVisibleTo(self.win))
        self.assertTrue(card.setup_col.isVisibleTo(self.win))
        texts = card.texts()
        for words in (planview.CARD_NATIVE, planview.CARD_SETUP, "Possible",
                      planview.CARD_NATIVE_DOES):
            self.assertIn(words, texts)
        self.assertTrue(any(t.startswith("Setup runs under Wine") for t in texts), texts)
        self.assertTrue(card.native_mark.isVisibleTo(self.win))
        self.assertFalse(card.setup_mark.isVisibleTo(self.win))
        self.assertEqual(card.native_col.property("chosen"), "true")
        self.assertFalse(card.details.isVisibleTo(self.win))  # nothing more to say
        self.assertFalse(self.win.native_btn.isVisibleTo(self.win))

    def test_offer_marks_setup_and_shows_the_button_under_the_card(self):
        self.win.opts.show_changes = True
        card = self.use()
        self.assertEqual(self.win.page.route, "wine")
        self.assertTrue(card.setup_mark.isVisibleTo(self.win))
        self.assertFalse(card.native_mark.isVisibleTo(self.win))
        self.assertEqual(card.native_state.text(), "Possible")
        self.assertTrue(self.win.native_btn.isVisibleTo(self.win))
        lay = self.win.check_box.layout()
        self.assertEqual(lay.indexOf(self.win.native_btn), lay.indexOf(card) + 1)
        self.assertTrue(card.details.isVisibleTo(self.win))
        self.assertEqual(card.details.minimumHeight(), card.details.maximumHeight())  # fixed

    def test_refused_methods_listed_with_their_status_in_a_scroll_box(self):
        self.win.opts.show_changes = True
        card = self.use(several_blocks())
        self.assertEqual(card.native_state.text(), "Not possible")
        self.assertEqual(card.native_line.text(),
                         "The archives use a method gitfurl does not decode.")
        rows = [(n.text(), w.text()) for n, w in card.method_labels]
        self.assertEqual(rows[1], ("msc", "not decoded; Setup would be used"))
        self.assertEqual(rows[0], ("lolz", "not decoded; Setup would be used"))
        self.assertEqual(rows[-1][1], "a method gitfurl does not recognise")
        self.assertTrue(card.methods_scroll.isVisibleTo(self.win))  # five rows: scrolls
        self.assertEqual(card.methods_scroll.minimumHeight(),
                         card.methods_scroll.maximumHeight())
        self.assertFalse(self.win.native_btn.isVisibleTo(self.win))
        self.assertNotIn("secretname", " ".join(card.texts()))

    def test_few_methods_need_no_scroll_box(self):
        self.win.opts.show_changes = True
        card = self.use(([("fmp3", [F("a.dat", b"x")]), ("storing", [F("b.txt", b"y")])],
                         ("",)))
        self.assertEqual(len(card.method_labels), 1)
        self.assertFalse(card.methods_scroll.isVisibleTo(self.win))
        self.assertTrue(card.methods_plain.isVisibleTo(self.win))
        # an installer that unpacks natively: the table goes
        self.win.opts.show_changes = False
        card = self.use(([("storing", [F("a.txt", b"x")])], ("",)))
        self.assertEqual(self.win.page.route, "native")
        self.assertEqual(card.method_labels, [])
        self.assertFalse(card.methods_plain.isVisibleTo(self.win))

    def test_you_chose_setup_no_button(self):
        self.win.opts.setup_instead = True
        card = self.use()
        self.assertEqual(card.native_state.text(), "Not checked")
        self.assertFalse(self.win.native_btn.isVisibleTo(self.win))

    def test_columns_stack_when_narrow(self):
        self.win.opts.show_changes = True  # something to decide: the card shows at any width
        card = self.use()
        card.fit(routecard.STACK_BELOW - 1)
        self.assertTrue(card.stacked)
        card.layout().activate()
        self.assertGreater(card.setup_col.geometry().top(), card.native_col.geometry().top())
        card.fit(950)
        self.assertFalse(card.stacked)
        # through the window's own layout: the card's width decides
        self.win.show()
        for width in (700, 1500):
            self.win.resize(width, 900)
            qw.QApplication.processEvents()
            self.assertTrue(card.isVisibleTo(self.win), width)
            self.assertEqual(cut_off(card), [])

    def test_narrow_window_leaves_out_a_card_with_nothing_to_decide(self):
        card = self.use()
        self.win.show()
        self.win.resize(900, 800)
        qw.QApplication.processEvents()
        self.assertTrue(self.win.narrow)
        self.assertFalse(card.isVisibleTo(self.win))
        self.win.opts.show_changes = True
        self.win.refresh()
        self.assertTrue(card.isVisibleTo(self.win))
        self.assertTrue(self.win.native_btn.isVisibleTo(self.win))
        self.win.resize(1440, 900)
        qw.QApplication.processEvents()
        self.win.opts.show_changes = False
        self.win.refresh()
        self.assertTrue(card.isVisibleTo(self.win))  # wide: always shown

    def test_columns_stack_when_large_headings_would_be_cut_off(self):
        card = self.use(several_blocks())
        self.win.show()
        standalone = routecard.RouteCardView(self.win)
        self.addCleanup(standalone.close)
        style.TEXT_SCALE = 1.2
        standalone.setStyleSheet(style.stylesheet(app_px=16))
        standalone.resize(504, 600)
        standalone.show_card(card.card)
        qw.QApplication.processEvents()
        self.assertTrue(standalone.stacked)
        headings = {planview.CARD_NATIVE, planview.CARD_SETUP, "Not possible",
                    "✓ " + planview.CARD_CHOSEN}
        for label in standalone.findChildren(QLabel):
            if label.text() in headings and label.isVisible():
                self.assertGreaterEqual(label.width(), label.sizeHint().width(), label.text())
        self.assertEqual(cut_off(standalone), [])
        standalone.resize(950, 600)
        qw.QApplication.processEvents()
        self.assertFalse(standalone.stacked)
        self.assertEqual(cut_off(standalone), [])

    def test_focusable_card_controls_have_accessible_names(self):
        self.win.opts.show_changes = True
        card = self.use(several_blocks())
        for control in (card.methods_scroll, card.details):
            with self.subTest(control=type(control).__name__):
                iface = QAccessible.queryAccessibleInterface(control)
                self.assertTrue(iface.text(QAccessible.Name))

    def test_filename_cannot_offer_to_bypass_a_checksum(self):
        self.arc("--accept-bad-index-crc-02.bin", ([("storing", [F("../a", b"a")])], ("",)))
        self.win.opts.show_changes = True
        card = self.use()
        self.assertEqual(card.native_state.text(), "Not possible")
        self.assertFalse(self.win.crc_box.isVisibleTo(self.win))

if __name__ == "__main__":
    unittest.main()
