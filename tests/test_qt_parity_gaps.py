"""The booklet (Qt) window's last gaps to the classic window: the window icon, the text size
keys and menu (applied and saved at once), Ctrl+N (the Library's New prefix), the Library's
Up / Down / Enter, step 4's timeline preview before a run, Settings' Reset defaults, the
portable-mode refusal shown with Qt, and doctor's PySide6 line. Offscreen (or under
xvfb-run -a); synthetic installers and prefixes in a temporary folder only; nothing is run or
created. Skipped when PySide6 is not installed."""

import contextlib
import io
import os
import sys
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    from test_qt_parity import ParityBase
except ImportError:  # python -m unittest tests.test_qt_parity_gaps
    from tests.test_qt_parity import ParityBase

from gitfurl import app, doctor, installprefs, planview, prefixes, qt, viewprefs
from gitfurl.desktop import PACKAGE_ICON
from gitfurl.qt import style
from gitfurl.qt import window as qw


def setUpModule():
    qw.application()


class GapBase(ParityBase):
    def setUp(self):
        super().setUp()
        # A new stylesheet re-polishes every widget of every window the Qt tests made so
        # far (tens of seconds late in the run): the text size tests check the scale and
        # that the stylesheet is applied, without applying it.
        self.addCleanup(setattr, style, "TEXT_SCALE", style.TEXT_SCALE)
        patcher = mock.patch.object(qw, "apply_stylesheet")
        self.restyled = patcher.start()
        self.addCleanup(patcher.stop)
        self.win.check_env = lambda: None  # Settings' version probes: not needed here

    def show_active(self):
        self.win.show()
        self.win.activateWindow()
        self.win.raise_()
        QTest.qWait(50)


class IconTests(GapBase):
    def test_the_window_and_the_application_have_gitfurls_icon(self):
        self.assertTrue(PACKAGE_ICON.is_file())
        self.assertFalse(self.win.windowIcon().isNull())
        self.assertFalse(QApplication.instance().windowIcon().isNull())
        self.assertFalse(qw.app_icon().pixmap(64, 64).isNull())


class TextSizeTests(GapBase):
    def test_keys_change_the_size_now_save_it_and_move_the_radios(self):
        self.show_active()
        self.assertEqual(viewprefs.load().text_size, "normal")
        settings = self.win.settings
        QTest.keyClick(self.win, Qt.Key_Equal, Qt.ControlModifier)
        self.assertEqual(viewprefs.load().text_size, "larger")
        self.assertEqual(style.TEXT_SCALE, viewprefs.TEXT_SIZES["larger"])
        self.restyled.assert_called_once_with()
        self.assertTrue(settings.size_radio["larger"].isChecked())
        self.assertTrue(self.win.size_actions["larger"].isChecked())
        self.assertEqual(settings.status.text(), "")  # saved already: no "Not saved yet."
        QTest.keyClick(self.win, Qt.Key_Equal, Qt.ControlModifier)  # kept at the end
        self.assertEqual(viewprefs.load().text_size, "larger")
        for _ in range(3):
            QTest.keyClick(self.win, Qt.Key_Minus, Qt.ControlModifier)
        self.assertEqual(viewprefs.load().text_size, "smaller")
        self.assertTrue(settings.size_radio["smaller"].isChecked())
        QTest.keyClick(self.win, Qt.Key_0, Qt.ControlModifier)
        self.assertEqual(viewprefs.load().text_size, "normal")
        self.assertEqual(style.TEXT_SCALE, 1.0)
        self.win.text_size_step(1)  # Ctrl++ (the same step as Ctrl+=)
        self.assertEqual(viewprefs.load().text_size, "larger")

    def test_other_saved_keys_are_kept(self):
        viewprefs.save(viewprefs.ViewPrefs(language="es", remember_size=True, size="1000x700"))
        self.win.set_text_size("smaller")
        saved = viewprefs.load()
        self.assertEqual((saved.text_size, saved.language, saved.remember_size, saved.size),
                         ("smaller", "es", True, "1000x700"))

    def test_the_menu_radios(self):
        self.assertEqual([a.text() for a in self.win.size_menu.actions()],
                         ["Smaller text", "Normal text", "Larger text"])
        self.assertTrue(self.win.size_actions["normal"].isChecked())
        self.win.size_actions["smaller"].trigger()
        self.assertEqual(viewprefs.load().text_size, "smaller")
        self.assertTrue(self.win.settings.size_radio["smaller"].isChecked())
        # Settings' Save moves the menu's radio too
        self.win.settings.size_radio["larger"].setChecked(True)
        self.assertTrue(self.win.settings.save())
        self.assertTrue(self.win.size_actions["larger"].isChecked())

    def test_a_save_that_fails_is_shown_and_changes_nothing(self):
        with mock.patch("gitfurl.viewprefs.save", return_value="the disk is full"):
            self.win.set_text_size("larger")
        self.assertEqual(self.titles(), ["View settings"])
        self.assertEqual(style.TEXT_SCALE, 1.0)
        self.restyled.assert_not_called()
        self.assertTrue(self.win.size_actions["normal"].isChecked())


class NewPrefixTests(GapBase):
    def test_ctrl_n_opens_new_prefix_and_creates_nothing(self):
        self.show_active()
        QTest.keyClick(self.win, Qt.Key_N, Qt.ControlModifier)
        self.assertEqual(self.win.current_page, "library")
        self.assertIs(QApplication.focusWidget(), self.win.library.name)
        self.assertEqual(self.seen, [])
        self.assertEqual(prefixes.list_prefixes(), [])
        self.assertEqual(self.win.menu_actions["new"].shortcut().toString(), "Ctrl+N")

    def test_create_still_asks_with_the_plan(self):
        self.win.menu_actions["new"].trigger()
        self.win.library.name.setText("fresh")
        with mock.patch.object(self.win, "make_prefix") as make:
            self.win.library.create_clicked()
        self.assertEqual(self.titles(), ["Create prefix?"])  # declined: Cancel
        make.assert_not_called()
        self.assertFalse((prefixes.prefixes_root() / "fresh").exists())

    def test_off_while_busy(self):
        self.win.run = {"page": self.win.page}
        self.addCleanup(setattr, self.win, "run", None)
        self.win.new_prefix()
        self.assertEqual(self.win.current_page, "build")


class LibraryKeyTests(GapBase):
    def setUp(self):
        super().setUp()
        for name in ("alpha", "beta"):
            (prefixes.prefixes_root() / name / "drive_c").mkdir(parents=True)
        self.show_active()
        self.win.show_page("library")
        QTest.qWait(20)
        self.cards = list(self.win.library.cards.values())

    def focused(self) -> int:
        focus = QApplication.focusWidget()
        return self.cards.index(focus) if focus in self.cards else -1

    def test_up_down_move_between_cards_and_stop_at_the_ends(self):
        self.assertGreaterEqual(len(self.cards), 2)
        self.win.library.name.setFocus()
        QTest.keyClick(QApplication.focusWidget(), Qt.Key_Down)
        self.assertEqual(self.focused(), 0)
        for _ in range(len(self.cards) + 1):
            QTest.keyClick(QApplication.focusWidget(), Qt.Key_Down)
        self.assertEqual(self.focused(), len(self.cards) - 1)
        QTest.keyClick(QApplication.focusWidget(), Qt.Key_Up)
        self.assertEqual(self.focused(), len(self.cards) - 2)

    def test_enter_uses_a_ready_prefix(self):
        card = self.win.library.cards["beta"]
        card.setFocus()
        QTest.keyClick(card, Qt.Key_Return)
        self.assertEqual(self.win.current_page, "build")
        self.assertEqual(self.win.opts.existing_prefix, "beta")
        self.assertEqual(self.seen, [])

    def test_the_keys_are_only_the_librarys(self):
        self.win.show_page("history")
        QTest.qWait(20)
        focus_before = QApplication.focusWidget()
        QTest.keyClick(self.win, Qt.Key_Down)
        self.assertNotIn(QApplication.focusWidget(), self.cards)
        self.assertIs(QApplication.focusWidget(), focus_before)

    def test_keys_listed_in_help(self):
        text = planview.key_help_text("", planview.BOOKLET_KEYS)
        for line in ("Up / Down", "Ctrl+N", "Ctrl+= / Ctrl+-", "Ctrl+0"):
            self.assertIn(line, text)


class PreviewTests(GapBase):
    def test_step_4_shows_the_timeline_rows_before_a_run(self):
        rv = self.win.runview
        self.assertTrue(rv.isHidden())  # no installer: no plan, no preview
        self.win.set_installer(str(self.setup))
        self.assertTrue(self.win.page.ready, self.win.page.problems)
        self.assertFalse(rv.isHidden())
        self.assertTrue(rv.previewing)
        self.assertTrue(rv.timeline.isHidden())  # closed: the page still fits
        self.assertEqual(rv.preview_btn.text(), "Timeline preview \u25b8")
        rv.preview_btn.click()
        self.assertFalse(rv.timeline.isHidden())
        self.assertTrue(all(not lab.isHidden() for lab in rv.stage_labels))
        text = rv.timeline.toPlainText()
        self.assertIn(planview.TIMELINE_PREVIEW_NOTE[0], text)
        self.assertIn(planview.TIMELINE_PREVIEW_NOTE[1], text)
        self.assertTrue(rv.log.isHidden())
        self.assertTrue(rv.activity.isHidden())
        self.assertFalse(rv.preview_note.isHidden())
        self.assertFalse(any(lab.property("state") in ("done", "current")
                             for lab in rv.stage_labels))
        # the same rows as the run's timeline starts with (the shared planview text)
        page = self.win.page
        xplan = page.native_plan.extract
        tl = planview.timeline_preview(page.det, page.choice, xplan.prefix, page.create,
                                       xplan.target)
        self.assertEqual([ln.split(" ", 1)[1] for ln in tl.lines()],
                         [ln.split(" ", 1)[1] for ln in text.splitlines()])
        self.assertFalse(xplan.prefix.exists())  # nothing was made
        self.assertEqual(self.seen, [])

    def test_a_run_replaces_the_preview(self):
        self.win.set_installer(str(self.setup))
        self.win.runview.begin(self.win.page.stages)
        rv = self.win.runview
        self.assertFalse(rv.previewing)
        self.assertFalse(rv.log.isHidden())
        self.assertFalse(rv.header.isHidden())
        self.assertFalse(rv.timeline.isHidden())
        self.assertTrue(rv.preview_bar.isHidden())
        self.assertTrue(rv.preview_note.isHidden())
        self.assertNotIn(planview.TIMELINE_PREVIEW_NOTE[0], rv.timeline.toPlainText())

    def test_the_page_still_fits_with_the_preview_row(self):
        self.win.set_installer(str(self.setup))
        self.win.show()
        self.win.resize(1440, 900)
        QTest.qWait(30)
        self.assertTrue(self.win.runview.preview_bar.isVisible())
        self.assertEqual(self.win.scroll_area.verticalScrollBar().maximum(), 0)
        self.win.resize(900, 800)  # narrow: the row would not fit, so step 4 waits for a run
        QTest.qWait(30)
        self.assertTrue(self.win.runview.isHidden())
        self.win.resize(1440, 900)
        QTest.qWait(30)
        self.assertFalse(self.win.runview.isHidden())

    def test_hidden_again_without_a_plan(self):
        self.win.set_installer(str(self.setup))
        self.win.set_installer("")
        self.assertTrue(self.win.runview.isHidden())


class ClassicDeprecatedTests(GapBase):
    """Settings > Window names the classic window as deprecated; choosing it still saves
    "classic" (stage (b) of removing it: deprecated, not removed)."""

    def test_the_window_choice_reads_classic_deprecated(self):
        self.win.show_page("settings")
        page = self.win.settings
        self.assertEqual(page.window_radio["classic"].text(), "Classic (deprecated)")
        self.assertEqual(page.window_radio["booklet"].text(), "Booklet (Qt)")
        page.window_radio["classic"].setChecked(True)
        self.assertTrue(page.save())
        self.assertEqual(viewprefs.load().window, "classic")


class ResetDefaultsTests(GapBase):
    def test_reset_saves_the_defaults_and_resets_the_switches(self):
        installprefs.save(installprefs.InstallPrefs(True, True, True, True))
        self.win.settings.load()
        self.win.show_page("settings")
        page = self.win.settings
        self.assertTrue(page.detailed.isChecked())
        self.assertTrue(page.reset_btn.isVisibleTo(self.win))
        page.reset_btn.click()
        self.assertEqual(installprefs.load(), installprefs.InstallPrefs())
        for box in (page.detailed, page.scan, page.changes, page.find_box):
            self.assertFalse(box.isChecked())
        self.assertEqual(page.status.text(), "Defaults reset.")
        self.assertFalse(self.win.switches["detailed_log"].isChecked())

    def test_the_games_folder_is_kept(self):
        games = self.base / "games"
        games.mkdir()
        self.assertIsNone(installprefs.save_games_folder(str(games)))
        installprefs.save(installprefs.InstallPrefs(scan=True))
        self.assertTrue(self.win.settings.reset_install())
        self.assertEqual(installprefs.load_games_folder(), str(games))
        self.assertEqual(installprefs.load(), installprefs.InstallPrefs())

    def test_not_while_a_run_is_in_progress(self):
        installprefs.save(installprefs.InstallPrefs(detailed_log=True))
        self.win.run = {"page": self.win.page}
        self.addCleanup(setattr, self.win, "run", None)
        self.assertFalse(self.win.settings.reset_install())
        self.assertTrue(installprefs.load().detailed_log)


class PortableRefusalTests(unittest.TestCase):
    def test_the_refusal_is_a_qt_dialog_when_qt_can_load(self):
        """With tkinter blocked out of sys.modules: the Qt message box is used, exit 2."""
        blocked = {"tkinter": None, "tkinter.messagebox": None}
        with mock.patch.dict(sys.modules, blocked), \
                mock.patch("gitfurl.paths.refusal", return_value="portable mode: x"), \
                mock.patch("PySide6.QtWidgets.QMessageBox.critical") as critical, \
                mock.patch("gitfurl.qt.main") as qt_main, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(app.main([]), 2)
        critical.assert_called_once()
        parent, title, text = critical.call_args.args
        self.assertIsNone(parent)  # no main window
        self.assertEqual((title, text), ("gitfurl", "portable mode: x.\n\nNothing was run."))
        qt_main.assert_not_called()
        self.assertEqual(err.getvalue(), "gitfurl: portable mode: x. Nothing was run.\n")

    def test_without_a_display_no_qt_dialog(self):
        with mock.patch("gitfurl.qt.start_problem", return_value="no display"), \
                mock.patch("gitfurl.qt.show_error") as shown, \
                mock.patch.dict(sys.modules, {"tkinter": None}):
            app.refusal_dialog("x")
        shown.assert_not_called()

    def test_the_command_line_shows_no_dialog(self):
        with mock.patch("gitfurl.paths.refusal", return_value="portable mode: x"), \
                mock.patch("gitfurl.qt.show_error") as shown, \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(app.main(["cli", "doctor"]), 2)
        shown.assert_not_called()


class DoctorTests(unittest.TestCase):
    def test_pyside6_line_with_its_version(self):
        import PySide6

        r = doctor.probe_pyside6()
        self.assertIsNone(r.problem)
        self.assertIn(PySide6.__version__, r.version)
        tool = doctor.ToolReport("x", "/x", "1", None)
        text = doctor.format_report({"platform": "p", "wine": tool, "pyside6": r,
                                     "tkinter": doctor.probe_tkinter()})
        self.assertIn(f"PySide6: {PySide6.__version__} (importable) (the booklet window)\n",
                      text)

    def test_pyside6_missing_gives_the_hint(self):
        with mock.patch.object(qt, "load_problem", return_value="PySide6 is not installed"):
            r = doctor.probe_pyside6()
        self.assertEqual(r.problem, "PySide6 is not installed; try pip install "
                                    "PySide6-Essentials")
        self.assertIn("PySide6: unavailable (PySide6 is not installed; try pip install "
                      "PySide6-Essentials) (the booklet window)",
                      doctor.format_report({"platform": "p", "pyside6": r}))


if __name__ == "__main__":
    unittest.main()
