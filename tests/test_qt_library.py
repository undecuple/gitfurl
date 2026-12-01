"""The Qt booklet window's Library (the prefix list, Create now, Delete prefix) and the
"Create the prefix if it does not exist" switch. Offscreen (or under xvfb-run -a). Synthetic
installers and prefixes in a temporary folder only: wineboot is never run (Create now's
prefixes.create_prefix is replaced), and Delete prefix deletes only a synthetic prefix inside
the test's temporary folder. Skipped when PySide6 is not installed."""

import os
import threading
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QLabel  # noqa: F401
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    from test_qt_parity import ParityBase
    from test_qt_window import wait_for
except ImportError:  # python -m unittest tests.test_qt_library
    from tests.test_qt_parity import ParityBase
    from tests.test_qt_window import wait_for

from gitfurl import planview, prefix_delete, prefixes
from gitfurl.qt import model
from gitfurl.qt import window as qw


def setUpModule():
    qw.application()


class LibraryBase(ParityBase):
    def setUp(self):
        super().setUp()
        self.calls = []

        def fake_create(name, tool, extra_env=None, should_stop=None):
            self.calls.append((name, tool, extra_env, should_stop))
            (prefixes.prefixes_root() / name / "drive_c").mkdir(parents=True)
            return 0

        self.win.make_prefix = fake_create
        # the /proc scans (a Wine server, a process using the prefix) are tested in
        # test_prefix_delete; here nothing runs in the synthetic prefix
        def nothing(_path):
            return None

        self.win.plan_delete = lambda name: prefix_delete.plan_delete_prefix(
            name, running=nothing, using=nothing)
        self.win.perform_delete = lambda plan, how: prefix_delete.perform_delete_prefix(
            plan, how=how, running=nothing, using=nothing)

    def lib(self):
        self.win.show_page("library")
        return self.win.library


class LibraryTests(LibraryBase):
    def test_lists_prefixes_with_their_state(self):
        self.make_prefix()
        broken = prefixes.prefixes_root() / "half"
        broken.mkdir()
        (broken / prefixes.INCOMPLETE_MARKER).touch()
        lib = self.lib()
        self.assertEqual(list(lib.cards), ["half", "p1"])
        self.assertEqual(lib.cards["p1"].state_label.text(), "ready")
        self.assertEqual(lib.cards["half"].state_label.text(), "incomplete")
        self.assertIn("use", lib.cards["p1"].buttons)
        self.assertNotIn("use", lib.cards["half"].buttons)
        self.assertIn("delete", lib.cards["half"].buttons)
        self.assertEqual(planview.library_rows()[1][2], "ready")

    def test_empty_library_says_so(self):
        lib = self.lib()
        self.assertTrue(lib.empty.isVisibleTo(self.win))
        self.assertFalse(lib.list_box.isVisibleTo(self.win))

    def test_create_now_shows_the_plan_and_needs_the_approval(self):
        lib = self.lib()
        lib.name.setText("newone")
        lib.create_clicked()
        dialog = self.dialog("Create prefix?")
        self.assertIn('Create the prefix "newone" with Wine?', dialog.lead.text())
        text = dialog.box.toPlainText()
        self.assertIn("/nonexistent/wine wineboot --init", text)
        self.assertIn("Your ~/.wine is not used or changed.", text)
        self.assertTrue(dialog.cancel.isDefault())
        self.assertEqual(self.calls, [])  # Cancel: nothing ran
        self.assertIsNone(self.win.task)

    def test_create_now_runs_after_the_approval(self):
        self.answers = {"Create prefix?": True}
        lib = self.lib()
        lib.name.setText("newone")
        lib.create_clicked()
        wait_for(lambda: self.win.task is None and self.calls)
        name, tool, env, should_stop = self.calls[0]
        self.assertEqual((name, tool), ("newone", "/nonexistent/wine"))
        self.assertIn("WINEDLLOVERRIDES", env)
        self.assertFalse(should_stop())
        self.assertIn("exited with status 0", lib.status.text())
        self.assertIn("newone", lib.cards)
        self.assertGreater(self.win.prefix_pick.findData("newone"), 0)

    def test_create_now_refusals(self):
        lib = self.lib()
        lib.name.setText("../bad")
        lib.create_clicked()
        self.assertEqual(self.titles(), ["Prefix name"])
        self.win.which = lambda _n: None
        lib.name.setText("ok")
        lib.create_clicked()
        self.assertEqual(self.titles()[-1], "Runtime not found")
        with mock.patch("gitfurl.qt.window.running_as_root", return_value=True):
            lib.create_clicked()
        self.assertEqual(self.titles()[-1], "Not as root")
        with mock.patch("gitfurl.planview.games_blocked_text", return_value="Lost drive."):
            lib.create_clicked()
        self.assertEqual(self.titles()[-1], "Games folder")
        self.assertEqual(self.calls, [])

    def test_stop_while_creating(self):
        gate = threading.Event()

        def slow(name, tool, extra_env=None, should_stop=None):
            while not should_stop():
                gate.wait(0.02)
            raise prefixes.PrefixStopped("wineboot was stopped; the folder is kept")

        self.win.make_prefix = slow
        self.answers = {"Create prefix?": True, "Stop creating the prefix?": True}
        lib = self.lib()
        lib.name.setText("slow")
        lib.create_clicked()
        self.assertTrue(lib.stop_btn.isVisibleTo(self.win))
        self.assertFalse(self.win.install.isEnabled())
        self.assertFalse(lib.create_btn.isEnabled())
        self.win.task_stop_clicked()
        self.assertIn(planview.PREFIX_STOP_TEXT,
                      self.full(self.dialog("Stop creating the prefix?")))
        wait_for(lambda: self.win.task is None)
        self.assertTrue(lib.status.text().startswith("Stopped:"))
        self.assertFalse(lib.stop_btn.isVisibleTo(self.win))

    def test_delete_shows_the_plan_and_cancel_keeps_it(self):
        self.make_prefix()
        lib = self.lib()
        lib.cards["p1"].buttons["delete"].click()
        dialog = self.dialog("Delete prefix?")
        self.assertIn("Delete the prefix p1? This cannot be undone.", dialog.lead.text())
        self.assertIn(f"Folder: {self.prefix}", dialog.box.toPlainText())
        self.assertIn("Menu entries to remove: none", dialog.box.toPlainText())
        self.assertTrue(dialog.cancel.isDefault())
        self.assertTrue(self.prefix.is_dir())

    def test_delete_after_the_approval(self):
        self.make_prefix()
        self.win.opts.existing_prefix = "p1"
        self.answers = {"Delete prefix?": True}
        lib = self.lib()
        lib.cards["p1"].buttons["delete"].click()
        wait_for(lambda: self.win.task is None)
        self.assertFalse(self.prefix.exists(), lib.status.text())
        self.assertEqual(self.win.opts.existing_prefix, "")
        self.assertNotIn("p1", lib.cards)
        self.assertIn("p1", lib.status.text())

    def test_delete_refusal_names_the_reason(self):
        (prefixes.prefixes_root() / "plain").mkdir(parents=True)  # not a Wine prefix
        lib = self.lib()
        lib.cards["plain"].buttons["delete"].click()
        self.assertEqual(self.titles(), ["Cannot delete this prefix"])
        self.assertIn("Nothing was deleted.", self.seen[-1].lead.text())
        self.assertTrue((prefixes.prefixes_root() / "plain").is_dir())

    def test_delete_is_refused_while_a_run_goes_on(self):
        self.make_prefix()
        self.lib()
        self.win.run = {"page": self.win.page}
        self.addCleanup(setattr, self.win, "run", None)
        self.win.delete_prefix("p1")
        self.assertEqual(self.titles(), ["Delete prefix"])
        self.assertTrue(self.prefix.is_dir())

    def test_use_in_build_picks_the_prefix(self):
        self.make_prefix()
        lib = self.lib()
        lib.cards["p1"].buttons["use"].click()
        self.assertEqual(self.win.current_page, "build")
        self.assertEqual(self.win.opts.existing_prefix, "p1")
        self.assertEqual(self.win.prefix_pick.currentData(), "p1")


class CreateSwitchTests(LibraryBase):
    def test_switch_is_on_and_in_advanced(self):
        self.assertTrue(self.win.opts.create_prefix)
        self.assertTrue(self.win.switches["create_prefix"].isChecked())
        self.assertEqual(self.win.switches["create_prefix"].text(), planview.CREATE_TITLE)

    def test_off_with_a_missing_prefix_stops_build(self):
        self.win.set_installer(str(self.setup))
        self.win.switches["create_prefix"].setChecked(False)
        self.assertIn(model.PREFIX_MISSING, self.win.page.problems)
        self.assertEqual(sum("does not exist" in p for p in self.win.page.problems), 1)
        self.assertFalse(self.win.install.isEnabled())
        self.win.show_page("library")
        self.assertEqual(self.win.library.name.text(), "name-game")

    def test_off_with_an_existing_prefix_builds(self):
        self.make_prefix()
        self.win.opts.existing_prefix = "p1"
        self.win.set_installer(str(self.setup))
        self.win.switches["create_prefix"].setChecked(False)
        self.assertTrue(self.win.install.isEnabled(), self.win.page.problems)

    def test_off_on_the_wine_route_also_stops(self):
        self.win.opts.setup_instead = True
        self.win.opts.create_prefix = False
        self.win.set_installer(str(self.setup))
        self.assertEqual(self.win.page.route, "wine")
        self.assertIn(model.PREFIX_MISSING, self.win.page.problems)
        self.assertFalse(self.prefix.exists())
