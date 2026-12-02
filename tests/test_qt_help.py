"""The Qt booklet window's menu button (Choose installer, Run log, Help, Quit), the window-wide
"Something went wrong" dialog (sys.excepthook) and the language row in Settings. Offscreen
(or under xvfb-run -a); nothing is started. Skipped when PySide6 is not installed."""

import io
import os
import sys
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QPushButton
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    from test_qt_parity import ParityBase
except ImportError:  # python -m unittest tests.test_qt_help
    from tests.test_qt_parity import ParityBase

from gitfurl import __version__, planview, viewprefs
from gitfurl.qt import window as qw


def setUpModule():
    qw.application()


class MenuTests(ParityBase):
    def test_menu_holds_the_classic_menu_bars_rest(self):
        acts = self.win.menu_actions
        self.assertEqual([a.text() for a in self.win.menu.actions()],
                         ["Choose installer…", "New prefix…", "Run log", "Text size", "Help",
                          "Quit"])
        self.assertEqual([a.text() for a in self.win.help_menu.actions()],
                         ["Keyboard shortcuts", "About gitfurl"])
        self.assertEqual(acts["keys"].shortcut().toString(), "F1")
        self.assertEqual(acts["quit"].shortcut().toString(), "Ctrl+Q")
        self.assertEqual(acts["choose"].shortcut().toString(), "Ctrl+O")

    def test_keys_lists_this_windows_keys(self):
        self.win.menu_actions["keys"].trigger()
        text = self.full(self.dialog("Keyboard shortcuts"))
        self.assertIn("Ctrl+1 ... Ctrl+4 Build, Library, History, Settings", text)
        self.assertIn("Up / Down         move between the Library's prefixes", text)
        with mock.patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "niri"}):
            self.win.show_keys()
        self.assertIn("Mod+Shift+F", self.full(self.seen[-1]))
        self.assertEqual(planview.key_help_text(), planview.key_help_text(
            "", planview.CLASSIC_KEYS))

    def test_about(self):
        self.win.menu_actions["about"].trigger()
        dialog = self.dialog("About gitfurl")
        self.assertEqual(dialog.lead.text(), f"gitfurl {__version__}")
        self.assertIn("GPL-3.0-or-later", self.full(dialog))

    def test_choose_goes_to_build_and_is_off_while_busy(self):
        with mock.patch.object(self.win, "choose_installer") as choose:
            self.win.show_page("history")
            self.win.menu_actions["choose"].trigger()
            self.assertEqual(self.win.current_page, "build")
            choose.assert_called_once()
            self.win.run = {"page": self.win.page}
            self.addCleanup(setattr, self.win, "run", None)
            self.win.choose_from_menu()
            choose.assert_called_once()


class CrashTests(ParityBase):
    def setUp(self):
        super().setUp()
        self.err = io.StringIO()
        previous = qw.install_excepthook(self.win, self.err)
        self.addCleanup(setattr, sys, "excepthook", previous)

    def test_an_error_in_a_slot_shows_the_dialog(self):
        def broken():
            raise ValueError("a synthetic error")

        button = QPushButton()
        button.clicked.connect(broken)
        button.click()
        dialog = self.dialog(qw.CRASH_TITLE)
        self.assertTrue(dialog.lead.text().startswith("ValueError: a synthetic error"))
        self.assertIn("Nothing more was started.", dialog.lead.text())
        self.assertIn("Traceback", self.full(dialog))
        self.assertIn("a synthetic error", self.err.getvalue())
        self.assertTrue(dialog.cancel.isDefault())

    def test_an_error_inside_the_dialog_is_only_printed(self):
        calls = []

        def confirm(dialog):
            calls.append(dialog)
            sys.excepthook(RuntimeError, RuntimeError("again"), None)
            return False

        self.win.confirm = confirm
        sys.excepthook(KeyError, KeyError("first"), None)
        self.assertEqual(len(calls), 1)
        self.assertIn("again", self.err.getvalue())


class LanguageTests(ParityBase):
    def test_language_row_saves_and_translates_its_note(self):
        self.win.show_page("settings")
        page = self.win.settings
        self.assertTrue(page.lang_radio["en"].isChecked())
        page.lang_radio["es"].setChecked(True)
        self.assertIn("Se guarda", page.lang_note.text())
        self.assertEqual(page.status.text(), "Not saved yet.")
        self.assertTrue(page.save())
        self.assertEqual(viewprefs.load().language, "es")
