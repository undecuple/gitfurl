"""The booklet window: 'Unpack natively instead' when a Setup-only switch chose Setup, the
reason when the native route is not possible, and the 'Mute Setup's sound' switch.
Offscreen; synthetic installers and archives in a temporary folder only; nothing is run.
Skipped when PySide6 is not installed."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    import PySide6  # noqa: F401
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    from farc_writer import F
    from test_qt_parity_gaps import GapBase
except ImportError:  # python -m unittest tests.test_qt_native_offer
    from tests.farc_writer import F
    from tests.test_qt_parity_gaps import GapBase

from gitfurl import installprefs
from gitfurl.prefixes import AUDIO_DRIVERS_OFF, SOUND_LINE
from gitfurl.qt import window as qw


def setUpModule():
    qw.application()


class NativeOfferTests(GapBase):
    def test_offer_switches_this_installer_to_native(self):
        installprefs.save(installprefs.InstallPrefs(show_changes=True))
        self.win.opts.show_changes = True
        self.win.set_installer(str(self.setup))
        self.assertEqual(self.win.page.route, "wine")
        self.assertTrue(self.win.native_btn.isVisibleTo(self.win))
        self.assertIn("gitfurl could unpack these archives itself",
                      self.win.card.details.toPlainText())
        self.assertIsNone(self.win.run)
        self.win.native_btn.click()
        self.assertEqual(self.win.page.route, "native")
        self.assertFalse(self.win.opts.show_changes)
        self.assertFalse(self.win.changes_check.isChecked())
        self.assertFalse(self.win.native_btn.isVisibleTo(self.win))
        self.assertIsNone(self.win.run)  # nothing runs without the approval
        self.assertTrue(installprefs.load().show_changes)  # saved defaults untouched
        # another installer: the switch is back as it was
        other = self.src / "other.exe"
        other.write_bytes(self.setup.read_bytes())
        self.win.set_installer(str(other))
        self.assertTrue(self.win.opts.show_changes)

    def test_proton_runtime_goes_back_to_wine_for_this_installer(self):
        self.win.runtime_radios["proton"].setChecked(True)
        self.win.set_installer(str(self.setup))
        self.assertEqual(self.win.page.route, "wine")
        self.assertIn("'Runtime for Setup: Proton' needs Setup",
                      self.win.card.native_line.text())
        self.win.unpack_natively()
        self.assertEqual(self.win.page.route, "native")
        self.assertTrue(self.win.runtime_radios["wine"].isChecked())
        self.assertEqual(self.win.opts.runtime, "wine")

    def test_bad_index_crc_shows_why_and_the_read_anyway_box(self):
        for p in self.src.glob("*.bin"):
            p.unlink()
        self.arc("NAME-01.bin", ([("storing", [F("a.txt", b"hello")])], ("",)),
                 bad_desc_crc=True)
        self.win.opts.show_changes = True
        self.win.set_installer(str(self.setup))
        self.assertEqual(self.win.page.route, "wine")
        self.assertFalse(self.win.native_btn.isVisibleTo(self.win))
        self.assertIn("The native route is not possible",
                      self.win.card.details.toPlainText())
        self.assertTrue(self.win.crc_box.isVisibleTo(self.win))
        self.win.crc_box.setChecked(True)
        self.assertTrue(self.win.native_btn.isVisibleTo(self.win))

    def test_a_named_method_shows_what_gitfurl_cannot_unpack(self):
        for p in self.src.glob("*.bin"):
            p.unlink()
        self.arc("NAME-01.bin", ([("fmp3", [F("a.dat", b"x")]),
                                  ("storing", [F("b.txt", b"y")])], ("",)))
        self.win.opts.show_changes = True
        self.win.set_installer(str(self.setup))
        self.assertEqual(self.win.page.route, "wine")
        self.assertFalse(self.win.native_btn.isVisibleTo(self.win))
        self.assertEqual([(n.text(), w.text()) for n, w in self.win.card.method_labels],
                         [("fmp3", "not decoded; Setup would be used")])

    def test_default_page_has_no_offer(self):
        self.win.set_installer(str(self.setup))
        self.assertEqual(self.win.page.route, "native")
        self.assertFalse(self.win.native_btn.isVisibleTo(self.win))
        self.assertFalse(self.win.card.details.isVisibleTo(self.win))


class MuteSwitchTests(GapBase):
    def test_switch_on_by_default_and_in_the_plan(self):
        self.assertTrue(self.win.opts.mute_setup)
        self.assertTrue(self.win.switches["mute_setup"].isChecked())
        self.win.opts.setup_instead = True
        self.win.set_installer(str(self.setup))
        self.win.install_clicked()
        full = self.full(self.dialog("Install this game?"))
        self.assertIn(SOUND_LINE, full)
        self.assertIn(AUDIO_DRIVERS_OFF, full)
        self.assertIsNone(self.win.run)

    def test_switch_off_allows_the_sound(self):
        self.win.switches["mute_setup"].setChecked(False)
        self.assertFalse(self.win.opts.mute_setup)
        self.win.opts.setup_instead = True
        self.win.set_installer(str(self.setup))
        self.win.install_clicked()
        full = self.full(self.dialog("Install this game?"))
        self.assertNotIn(SOUND_LINE, full)
        self.assertNotIn("winealsa", full)

    def test_saved_default_and_settings(self):
        settings = self.win.settings
        self.assertTrue(settings.mute.isChecked())
        settings.mute.setChecked(False)
        self.assertTrue(settings.save())
        self.assertFalse(installprefs.load().mute_setup)
        self.assertFalse(self.win.switches["mute_setup"].isChecked())
        self.assertTrue(settings.reset_install())
        self.assertTrue(installprefs.load().mute_setup)
        self.assertTrue(settings.mute.isChecked())


if __name__ == "__main__":
    unittest.main()
