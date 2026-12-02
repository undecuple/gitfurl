"""The Qt booklet window's parity with the classic window: the ClamAV scan (step 2's callout),
the cleanup and the disc image's delete (step 3's options), what changed and the installed
program (the result), and disc images (a part in step 1, attached as sub-step 1a). Offscreen
(or under xvfb-run -a). Synthetic installers, archives and disc images only; udisksctl and
findmnt are faked as in tests/test_media.py (FakeUdisks), clamscan is never run (its path and
its version probe are mocked), and no Wine runs. Skipped when PySide6 is not installed."""

import os
import shutil
import subprocess
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel  # noqa: F401
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    from test_media import FakeUdisks, image
    from test_qt_window import QtBase, fake_which, wait_for
except ImportError:  # python -m unittest tests.test_qt_parity
    from tests.test_media import FakeUdisks, image
    from tests.test_qt_window import QtBase, fake_which, wait_for

from gitfurl import planview, route, scan
from gitfurl.changes import ChangeReport
from gitfurl.cleanup import DISC_REFUSAL
from gitfurl.extract import ExtractResult
from gitfurl.qt import window as qw
from gitfurl.runner import TrackedResult

CLAMSCAN = "/nonexistent/bin/clamscan"
DB = scan.DbInfo("ClamAV 1.4.1/27000/Mon Nov 30 08:00:00 2026", "1.4.1", "27000")


def setUpModule():
    qw.application()


def with_clamscan(path):
    """The window's PATH lookup with clamscan at `path` (fake_which for everything else)."""
    return lambda name: path if name == "clamscan" else fake_which(name)


def fake_clamscan(folder: Path, when: datetime) -> str:
    """A fake clamscan whose --version names a database dated `when`; it scans nothing."""
    folder.mkdir(exist_ok=True)
    fake = folder / "clamscan"
    fake.write_text('#!/bin/sh\n[ "$1" = "--version" ] || exit 2\n'
                    f'echo "ClamAV 1.4.3/27780/{when.strftime("%a %b %d %H:%M:%S %Y")}"\n')
    fake.chmod(0o700)
    return str(fake)


class ParityBase(QtBase):
    def setUp(self):
        super().setUp()
        self.answers: dict[str, bool] = {}
        self.answer = lambda d: self.answers.get(d.windowTitle(), False)

    def titles(self):
        return [d.windowTitle() for d in self.seen]

    def dialog(self, title):
        return next(d for d in reversed(self.seen) if d.windowTitle() == title)

    def full(self, dialog):
        return dialog.plan.details.toPlainText() if dialog.plan else dialog.box.toPlainText()

    def with_clamscan(self):
        for p in (mock.patch("gitfurl.scan.find_clamscan", return_value=CLAMSCAN),
                  mock.patch("gitfurl.scan.database_info", return_value=DB)):
            p.start()
            self.addCleanup(p.stop)
        self.win.refresh()


def checked(win):
    """Wait until the window's background database check has delivered its result."""
    wait_for(lambda: win.scan_start.reason != planview.SCAN_CHECKING, 20)
    return win


class FakeRunner:
    """A scan.StoppableRunner stand-in: each call blocks until `release` is set (or stop()),
    then answers as a clamscan --version with a database dated `when`. Runs nothing."""

    release = None
    when = None
    calls: list = []

    def __init__(self):
        self.stopped = False

    def __call__(self, argv, **kw):
        FakeRunner.calls.append((list(argv), kw.get("timeout")))
        while not FakeRunner.release.wait(0.02):
            if self.stopped:
                raise OSError("stopped")
        line = f"ClamAV 1.4.3/27780/{FakeRunner.when.strftime('%a %b %d %H:%M:%S %Y')}\n"
        return subprocess.CompletedProcess(argv, 0, line.encode(), b"")

    def stop(self):
        self.stopped = True


class ScanStartTests(ParityBase):
    """The switch's first state: on when ClamAV is usable and its database at most 7 days old
    (a fake clamscan's --version, checked in the background by planview.ScanStartCheck), else
    off with the reason; a saved choice wins. Offscreen."""

    def window(self, days_old: float, wait: bool = True):
        fake = fake_clamscan(self.base / "bin", datetime.now() - timedelta(days=days_old))
        patcher = mock.patch("gitfurl.scan.find_clamscan", return_value=fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        win = qw.BookletWindow(which=with_clamscan(fake))
        self.addCleanup(win.close)
        win.set_installer(str(self.setup))
        return checked(win) if wait else win

    def blocked(self, days_old: float):
        """Start checks answered by FakeRunner, held until the returned Event is set."""
        release = threading.Event()
        self.addCleanup(release.set)
        FakeRunner.release, FakeRunner.calls = release, []
        FakeRunner.when = datetime.now() - timedelta(days=days_old)
        patcher = mock.patch("gitfurl.scan.StoppableRunner", FakeRunner)
        patcher.start()
        self.addCleanup(patcher.stop)
        return release

    def test_the_window_shows_before_the_check_ends(self):
        release = self.blocked(1)
        win = self.window(1, wait=False)
        win.show()
        QTest.qWait(50)
        self.assertTrue(win.isVisible())
        self.assertEqual(win.scan_start.reason, planview.SCAN_CHECKING)
        self.assertEqual(win.scan_note.text(), planview.SCAN_CHECKING)
        self.assertFalse(win.opts.scan)  # "checking" is never on
        self.assertFalse(win.scan_check.isChecked())
        self.assertTrue(win.scan_check.isEnabled())
        self.assertNotEqual(win.page.stages[0], "Scan the installer")
        self.assertEqual(FakeRunner.calls[0][1], scan.START_TIMEOUT_S)
        release.set()
        checked(win)  # the switch follows when the check ends
        self.assertTrue(win.opts.scan)
        self.assertTrue(win.scan_check.isChecked())
        self.assertEqual(win.scan_note.text(), planview.SCAN_NOTE)
        self.assertTrue(win.settings.scan.isChecked())
        self.assertIsNone(qw.installprefs.load().scan)

    def test_a_stale_result_turns_nothing_on(self):
        release = self.blocked(30)
        win = self.window(30, wait=False)
        release.set()
        checked(win)
        self.assertFalse(win.opts.scan)
        self.assertIn("ClamAV database 30 days old (over 7)", win.scan_note.text())

    def test_turning_the_switch_during_the_check_wins(self):
        release = self.blocked(1)
        win = self.window(1, wait=False)
        win.scan_check.click()  # on, yours
        win.scan_check.click()  # and off again: saved as your choice
        self.assertIs(qw.installprefs.load().scan, False)
        release.set()
        QTest.qWait(300)  # the result, if any, has arrived: it must not turn the switch on
        self.assertFalse(win.opts.scan)
        self.assertFalse(win.scan_check.isChecked())

    def test_a_running_task_keeps_the_switch_and_takes_only_the_reason(self):
        release = self.blocked(1)
        win = self.window(1, wait=False)
        win.task = {"control": None, "worker": None}
        try:
            release.set()
            checked(win)
            self.assertFalse(win.opts.scan)
            self.assertFalse(win.scan_start.on)
            self.assertEqual(win.scan_start.reason, planview.SCAN_NOTE)
        finally:
            win.task = None

    def test_approving_while_checking_uses_the_switch_as_it_is(self):
        release = self.blocked(1)
        win = self.window(1, wait=False)
        win.confirm = self.win.confirm  # the recorded dialogs, answered No
        win.opts.memory_limit = False
        with mock.patch("gitfurl.route.perform_native", side_effect=AssertionError("ran")):
            win.install_clicked()
        full = self.full(self.dialog("Install this game?"))
        self.assertNotIn("ClamAV scan first", full)
        release.set()

    def test_a_result_after_close_is_ignored(self):
        release = self.blocked(1)
        win = self.window(1, wait=False)
        probe = win.db_check
        win.close()
        self.assertTrue(probe.closed)
        release.set()
        QTest.qWait(300)
        self.assertEqual(win.scan_start.reason, planview.SCAN_CHECKING)
        self.assertFalse(win.opts.scan)

    def test_settings_reset_and_save_check_again_in_the_background(self):
        release = self.blocked(1)
        release.set()
        win = checked(self.window(1, wait=False))
        self.assertTrue(win.opts.scan)
        release.clear()
        FakeRunner.calls = []
        win.settings.scan.setChecked(False)
        win.settings.save()  # your choice: decided at once, no check
        self.assertEqual(FakeRunner.calls, [])
        self.assertFalse(win.opts.scan)
        win.settings.reset_install()  # no choice again: checked in the background
        self.assertEqual(win.scan_start.reason, planview.SCAN_CHECKING)
        self.assertFalse(win.scan_check.isChecked())
        release.set()
        checked(win)
        self.assertTrue(win.scan_check.isChecked())
        self.assertTrue(win.settings.scan.isChecked())
        release.clear()
        win.settings.detailed.setChecked(True)
        win.settings.save()  # still no choice: Save checks again the same way
        self.assertEqual(win.scan_start.reason, planview.SCAN_CHECKING)
        release.set()
        checked(win)
        self.assertTrue(win.scan_check.isChecked())
        self.assertIsNone(qw.installprefs.load().scan)

    def test_a_saved_choice_runs_no_check(self):
        release = self.blocked(1)
        qw.installprefs.save_scan_choice(True)
        win = self.window(30, wait=False)
        self.assertTrue(win.scan_check.isChecked())
        self.assertEqual(win.scan_start.reason, planview.SCAN_NOTE)
        self.assertEqual(FakeRunner.calls, [])
        release.set()

    def test_fresh_database_starts_on(self):
        win = self.window(1)
        self.assertTrue(win.opts.scan)
        self.assertTrue(win.scan_check.isChecked())
        self.assertTrue(win.scan_check.isEnabled())
        self.assertEqual(win.scan_note.text(), planview.SCAN_NOTE)
        self.assertEqual(win.page.stages[0], "Scan the installer")
        self.assertTrue(win.settings.scan.isChecked())  # Settings shows the same start
        self.assertIsNone(qw.installprefs.load().scan)  # nothing saved by starting

    def test_stale_database_starts_off_with_the_reason(self):
        win = self.window(8)
        self.assertFalse(win.opts.scan)
        self.assertFalse(win.scan_check.isChecked())
        self.assertTrue(win.scan_check.isEnabled())
        self.assertIn("ClamAV database 8 days old (over 7)", win.scan_note.text())

    def test_without_clamscan_it_starts_off(self):
        self.assertFalse(self.win.opts.scan)  # QtBase's window: no clamscan on its PATH
        self.assertFalse(self.win.scan_start.available)

    def test_a_saved_choice_wins_and_turning_the_switch_saves_it(self):
        qw.installprefs.save_scan_choice(False)
        win = self.window(1)
        self.assertFalse(win.scan_check.isChecked())
        win.scan_check.click()  # yours: saved as the choice
        self.assertTrue(win.opts.scan)
        self.assertIs(qw.installprefs.load().scan, True)
        self.assertTrue(win.settings.scan.isChecked())
        win.scan_check.click()
        self.assertIs(qw.installprefs.load().scan, False)
        qw.installprefs.save_scan_choice(True)
        self.assertTrue(self.window(8).scan_check.isChecked())  # stale, but chosen

    def test_settings_save_keeps_no_choice_unless_the_scan_box_changed(self):
        win = self.window(1)
        win.settings.detailed.setChecked(True)
        win.settings.save()
        self.assertIsNone(qw.installprefs.load().scan)
        win.settings.scan.setChecked(False)
        win.settings.save()
        self.assertIs(qw.installprefs.load().scan, False)
        self.assertFalse(win.scan_check.isChecked())
        win.settings.reset_install()  # back to no choice: the automatic start again
        self.assertIsNone(qw.installprefs.load().scan)
        checked(win)
        self.assertTrue(win.scan_check.isChecked())
        self.assertTrue(win.settings.scan.isChecked())


class ScanTests(ParityBase):
    def test_callout_is_off_without_clamscan(self):
        with mock.patch("gitfurl.scan.find_clamscan", return_value=None):
            self.win.opts.scan = True
            self.win.set_installer(str(self.setup))
        self.assertTrue(self.win.scan_box.isVisibleTo(self.win))
        self.assertFalse(self.win.opts.scan)
        self.assertFalse(self.win.scan_check.isChecked())
        self.assertFalse(self.win.scan_check.isEnabled())
        self.assertIn("ClamAV (clamscan) not found", self.win.scan_note.text())

    def test_native_scan_is_a_stage_and_in_the_approval(self):
        self.with_clamscan()
        self.win.set_installer(str(self.setup))
        self.assertTrue(self.win.scan_check.isEnabled())
        self.win.scan_check.setChecked(True)
        self.assertEqual(self.win.page.stages[0], "Scan the installer")
        self.assertIn("Also: ClamAV scans the installer first.", self.win.summary.text())
        with mock.patch("gitfurl.route.perform_native", side_effect=AssertionError("ran")):
            self.win.install_clicked()
        dialog = self.dialog("Install this game?")
        self.assertIn("Also: ClamAV scans the installer first.", dialog.lead.text())
        full = self.full(dialog)
        self.assertIn("ClamAV scan first", full)
        self.assertIn(f"scan command: {CLAMSCAN} --no-summary --stdout", full)
        self.assertIn("ClamAV version line: ClamAV 1.4.1", full)
        self.assertIsNone(self.win.run)

    def test_wine_scan_lines(self):
        self.with_clamscan()
        self.win.opts.setup_instead = True
        self.win.opts.scan = True
        self.win.set_installer(str(self.setup))
        self.win.install_clicked()
        full = self.full(self.dialog("Install this game?"))
        self.assertIn(planview.SCAN_RUNS_FIRST, full)
        self.assertIn("ClamAV version line: ClamAV 1.4.1", full)
        self.assertIn("scan command:", full)

    def test_the_scan_passing_moves_to_the_next_stage(self):
        self.with_clamscan()
        self.win.opts.scan = True
        self.win.set_installer(str(self.setup))
        self.win.run = {"page": self.win.page, "stopping": False, "stage": 0, "notes": []}
        self.addCleanup(setattr, self.win, "run", None)
        self.win._show_stage(0)
        self.assertIn("Scan the installer", self.win.stage_line.text())
        self.win._sample("ClamAV scan: no known signature matched (ClamAV, database dated x).")
        self.assertEqual(self.win.run["stage"], 1)
        self.assertIn("Create the prefix", self.win.stage_line.text())

    def blocked(self, status):
        res = scan.ScanResult(status, hits=[("/x/setup.exe", "Win.Test-1")])
        return scan.ScanBlocked("ClamAV scan: a known signature matched", res)

    def run_scanned(self, status, override):
        self.with_clamscan()
        self.make_prefix()
        self.win.opts.existing_prefix = "p1"
        self.win.opts.scan = True
        self.win.set_installer(str(self.setup))
        calls = []

        def fake(plan, control, **kw):
            calls.append(kw)
            if len(calls) == 1:
                raise self.blocked(status)
            return route.NativeOutcome(130, None, route.NativeResult(
                130, ExtractResult(plan.extract.dest, stopped=True), Path("native.log"), None,
                ["stopped"]))

        self.answers = {"Install this game?": True, "Unpack it anyway?": override}
        with mock.patch("gitfurl.route.perform_native", fake):
            self.win.install_clicked()
            wait_for(lambda: self.win.run is None and self.win.last is not None)
        return calls

    def test_a_match_asks_a_second_time_and_cancel_is_the_default(self):
        calls = self.run_scanned(scan.HIT, False)
        second = self.dialog("Unpack it anyway?")
        self.assertTrue(second.cancel.isDefault())
        self.assertEqual(second.ok.text(), "Unpack anyway")
        self.assertIn("This is a second confirmation", second.lead.text())
        self.assertEqual(len(calls), 1)
        self.assertIn("The ClamAV scan stopped the run", self.win.outcome.text())

    def test_a_match_you_override_runs_the_same_plan_again(self):
        calls = self.run_scanned(scan.HIT, True)
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[1]["allow_scan_hit"])
        self.assertIsNotNone(calls[1]["scan_result"])

    def test_a_scan_error_is_never_overridden(self):
        calls = self.run_scanned(scan.ERROR, True)
        self.assertNotIn("Unpack it anyway?", self.titles())
        self.assertEqual(len(calls), 1)


class CleanupTests(ParityBase):
    def test_choice_is_in_the_summary_and_the_plan(self):
        self.win.set_installer(str(self.setup))
        self.assertTrue(self.win.after_box.isVisibleTo(self.win))
        self.assertEqual([self.win.cleanup_pick.itemData(i)
                          for i in range(self.win.cleanup_pick.count())],
                         ["none", "installer", "folder"])
        self.win.cleanup_pick.setCurrentIndex(1)
        self.assertEqual(self.win.opts.cleanup, "installer")
        self.assertIn("the installer is deleted after a good run", self.win.summary.text())
        self.win.install_clicked()
        full = self.full(self.dialog("Install this game?"))
        self.assertIn("will delete 1 file(s):", full)
        self.assertIn(str(self.setup), full)

    def test_wine_plan_says_when(self):
        self.win.opts.setup_instead = True
        self.win.opts.cleanup = "folder"
        self.win.set_installer(str(self.setup))
        self.win.install_clicked()
        full = self.full(self.dialog("Install this game?"))
        self.assertIn("If the installer exits with status 0, will delete", full)

    def test_a_good_run_deletes_and_the_choice_goes_back_to_keep(self):
        self.win.opts.cleanup = "installer"
        self.win.set_installer(str(self.setup))
        self.answers = {"Install this game?": True}
        self.win.install_clicked()
        self.assertEqual(self.win.cleanup_pick.currentData(), "none")  # one run at a time
        wait_for(lambda: self.win.run is None)
        self.assertFalse(self.setup.exists())
        self.assertTrue((self.src / "NAME-01.bin").exists())
        self.assertIn("Cleanup: deleted 1 file(s)", self.win.after_lines.text())
        self.assertIn("Cleanup: deleted 1 file(s)", self.win.last["result"])

    def test_the_guards_refuse_before_anything_runs(self):
        self.win.opts.cleanup = "folder"
        self.win.set_installer(str(self.setup))
        with mock.patch("gitfurl.qt.window.protected_roots", return_value=[self.src / "x"]):
            self.win.install_clicked()
        self.assertEqual(self.titles(), ["Cleanup not allowed"])
        self.assertIn("which gitfurl needs", self.seen[-1].lead.text())
        self.assertTrue(self.setup.exists())

    def test_a_read_only_mount_is_refused(self):
        self.win.opts.cleanup = "installer"
        self.win.set_installer(str(self.setup))
        with mock.patch("gitfurl.cleanup.on_read_only_mount", return_value=True):
            self.win.install_clicked()
        self.assertEqual(self.titles(), ["Cleanup not allowed"])
        self.assertEqual(self.seen[-1].lead.text(), f"{DISC_REFUSAL}. Nothing was run.")


class ChangesFindTests(ParityBase):
    def test_changes_take_the_setup_route_and_both_are_in_the_plan(self):
        self.win.set_installer(str(self.setup))
        self.assertEqual(self.win.page.route, "native")
        self.win.changes_check.setChecked(True)
        self.assertEqual(self.win.page.route, "wine")
        self.win.find_check.setChecked(True)
        self.win.install_clicked()
        full = self.full(self.dialog("Install this game?"))
        self.assertIn(planview.CHANGES_PLAN_LINE, full)
        self.assertIn(planview.FIND_PLAN_LINE, full)

    def test_the_result_step_shows_the_report(self):
        self.win.opts.show_changes = self.win.opts.find_program = True
        self.win.set_installer(str(self.setup))
        log = self.base / "fake.log"
        tracked = []
        report = ChangeReport(prefix_new=["drive_c/Games/Demo/demo.exe"],
                              executables=[("drive_c/Games/Demo/demo.exe", 4096)])

        def fake_run_tracked(plan, tool, create, track, env=None, run=None, options=None):
            tracked.append(track)
            return TrackedResult(0, log, exit_status=0, changes=report)

        self.answers = {"Install this game?": True}
        with mock.patch("gitfurl.runner.run_tracked", fake_run_tracked):
            self.win.install_clicked()
            wait_for(lambda: self.win.run is None)
        self.assertEqual(tracked, [True])
        self.assertTrue(self.win.report_btn.isVisibleTo(self.win))
        tabs = dict(self.win.details_tabs())
        self.assertIn(planview.AFTER_INSTALL_TITLE, tabs)
        self.assertIn("demo.exe", tabs[planview.AFTER_INSTALL_TITLE])
        self.seen.clear()
        self.win.show_after_report()
        self.assertIn("demo.exe", self.seen[-1].box.toPlainText())
        self.assertTrue(self.seen[-1].cancel.isDefault())

    def test_without_the_switches_nothing_is_tracked(self):
        self.win.opts.setup_instead = True
        self.win.set_installer(str(self.setup))
        tracked = []

        def fake_run_tracked(plan, tool, create, track, env=None, run=None, options=None):
            tracked.append(track)
            return TrackedResult(0, self.base / "fake.log", exit_status=0)

        self.answers = {"Install this game?": True}
        with mock.patch("gitfurl.runner.run_tracked", fake_run_tracked):
            self.win.install_clicked()
            wait_for(lambda: self.win.run is None)
        self.assertEqual(tracked, [False])
        self.assertFalse(self.win.report_btn.isVisibleTo(self.win))

    def test_saved_settings_start_new_windows(self):
        with mock.patch("gitfurl.scan.find_clamscan", return_value=CLAMSCAN):
            page = self.win.settings
            page.scan.setChecked(True)
            page.changes.setChecked(True)
            page.find_box.setChecked(True)
            page.save()
            self.assertTrue(self.win.opts.scan and self.win.opts.show_changes
                            and self.win.opts.find_program)
            other = qw.BookletWindow(which=fake_which)
            self.addCleanup(other.close)
            other.set_installer(str(self.setup))
            self.assertTrue(other.scan_check.isChecked())
            self.assertTrue(other.changes_check.isChecked())
        on_page = " ".join(w.text() for w in page.widget.findChildren(QLabel))
        self.assertNotIn("does not scan yet", on_page)
        self.assertNotIn("Used by the classic window", on_page)


class SmallParityTests(ParityBase):
    def test_install_folder_browse_inside_the_prefix(self):
        self.win.set_installer(str(self.setup))
        self.assertFalse(self.win.dest_browse.isEnabled())  # the prefix does not exist yet
        self.assertEqual(self.win.dest_browse.toolTip(), planview.DEST_NO_BROWSE)
        self.make_prefix()
        self.win.opts.existing_prefix = "p1"
        self.win.refresh()
        self.assertTrue(self.win.dest_browse.isEnabled())
        (self.prefix / "drive_c" / "Apps").mkdir()
        asked = []

        def ask(title, initialdir, mustexist=True):
            asked.append(initialdir)
            return str(self.prefix / "drive_c" / "Apps")

        self.win.ask_dir = ask
        self.win.browse_dest()
        self.assertEqual(asked, [str(self.prefix / "drive_c")])
        self.assertEqual(self.win.opts.destination, "C:\\Apps\\p1")
        self.assertEqual(self.win.dest.text(), "C:\\Apps\\p1")
        self.win.ask_dir = lambda *_a, **_k: str(self.base)  # outside drive C:
        self.win.browse_dest()
        self.assertEqual(self.titles()[-1], "Install folder")
        self.assertIn("is not inside this prefix's drive C:", self.seen[-1].lead.text())
        self.assertEqual(self.win.opts.destination, "C:\\Apps\\p1")

    def test_proton_folder_has_a_folder_button(self):
        self.win.toggle_advanced()
        inner = self.win.advanced.widget()
        self.assertFalse(self.win.proton_row.isVisibleTo(inner))
        self.win._runtime("proton")
        self.assertTrue(self.win.proton_btn.isVisibleTo(inner))
        with mock.patch.object(qw.QFileDialog, "getExistingDirectory",
                               return_value=str(self.base)):
            self.win.proton_btn.click()
        self.assertEqual(self.win.opts.proton_path, str(self.base))

    def test_footer_shows_the_rate_and_keeps_a_stall_note(self):
        self.win.set_installer(str(self.setup))
        self.win.run = {"page": self.win.page, "stopping": False, "stage": 0, "notes": []}
        self.addCleanup(setattr, self.win, "run", None)
        self.win._sample(planview.NativeSample(512, 1024, 2.0))
        self.assertEqual(self.win.bar.value(), 50)
        self.assertTrue(self.win.rate.text())
        self.win._sample("possibly stalled: nothing has moved for 2 minutes")
        self.assertEqual(self.win.rate.text(), "possibly stalled: nothing has moved for 2 minutes")
        self.assertEqual(self.win.rate.property("tone"), "warn")
        self.win._sample(planview.NativeSample(1000, 1024, 3.0))
        self.assertIn("stalled", self.win.rate.text())  # it stays until the run ends


class DiscBase(ParityBase):
    def setUp(self):
        super().setUp()
        isos = self.base / "isos"
        isos.mkdir(mode=0o700)
        self.iso = image(isos / "disc.iso", [b"BEA01", b"NSR02"])
        self.mnt = self.base / "media" / "NAME game"  # the archives are named after it
        self.mnt.mkdir(parents=True)
        for path in self.src.iterdir():  # the same synthetic installer and archives
            shutil.copy(path, self.mnt / path.name)
        self.other = self.base / "other" / "setup.exe"
        self.other.parent.mkdir()
        shutil.copy(self.setup, self.other)
        self.fake = FakeUdisks(self.iso, self.mnt)
        self.fake.__enter__()
        self.addCleanup(self.fake.__exit__)
        self.addCleanup(self.win.close)  # detaches before the fake goes

    def attach(self, path=None):
        self.answers["Attach the disc image?"] = True
        self.win.use_installer(str(path or self.iso))
        self.assertTrue(self.fake.mounted, self.fake.calls)


class DiscTests(DiscBase):
    def test_declining_the_approval_attaches_nothing(self):
        self.win.use_installer(str(self.iso))
        dialog = self.dialog("Attach the disc image?")
        self.assertIn("read-only", dialog.lead.text())
        self.assertIn("disc.iso", dialog.lead.text())
        self.assertIn("udisksctl loop-setup", dialog.box.toPlainText())
        self.assertTrue(dialog.cancel.isDefault())
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(self.win.installer, "")

    def test_the_disc_is_a_part_and_its_setup_is_used(self):
        self.attach()
        self.assertEqual(self.win.installer, str(self.mnt / "setup.exe"))
        self.assertEqual(self.needed()[:2], ["disc image disc.iso", "setup.exe"])
        self.assertTrue(self.win.disc_step.isVisibleTo(self.win))
        self.assertIn("/dev/loop7", self.win.disc_text.text())
        self.assertIn(str(self.mnt), self.win.disc_text.text())
        self.assertTrue(self.win.page.ready, self.win.page.problems)
        self.assertEqual(self.win.page.route, "native")
        self.win.install_clicked()
        full = self.full(self.dialog("Install this game?"))
        self.assertIn("The installer is on the disc image", full)
        self.assertIn("(/dev/loop7)", full)

    def test_another_installer_the_detach_button_and_closing_detach_it(self):
        self.attach()
        self.win.use_installer(str(self.other))
        self.assertFalse(self.fake.mounted or self.fake.looped, self.fake.calls)
        self.assertFalse(self.win.disc_step.isVisibleTo(self.win))
        self.attach()
        self.win.detach_btn.click()
        self.assertFalse(self.fake.mounted or self.fake.looped, self.fake.calls)
        self.assertEqual(self.win.installer, "")
        self.attach()
        self.win.close()
        self.assertFalse(self.fake.mounted or self.fake.looped, self.fake.calls)

    def test_a_failed_detach_names_the_commands_and_is_tried_again_on_closing(self):
        self.attach()
        self.fake.fail["unmount"] = 1
        self.win.use_installer(str(self.other))
        dialog = self.dialog("Disc not detached")
        self.assertIn("'udisksctl unmount -b /dev/loop7', then 'udisksctl loop-delete -b "
                      "/dev/loop7'", dialog.lead.text())
        self.assertTrue(self.fake.mounted)  # recorded: tried again on closing
        self.assertEqual(self.win.installer, str(self.other))  # as the classic window
        self.win.close()
        self.assertFalse(self.fake.mounted or self.fake.looped, self.fake.calls)

    def test_a_failed_attach_leaves_nothing(self):
        self.fake.fail["mount"] = 1
        self.answers["Attach the disc image?"] = True
        self.win.use_installer(str(self.iso))
        self.assertIn("Disc not attached", self.titles())
        self.assertIn("Nothing was attached.", self.dialog("Disc not attached").lead.text())
        self.assertFalse(self.fake.mounted or self.fake.looped, self.fake.calls)
        self.assertEqual(self.win.installer, "")

    def test_an_unreadable_path_is_refused(self):
        self.win.use_installer("bad\0name.iso")
        self.assertEqual(self.titles(), ["Disc image"])
        self.assertEqual(self.fake.calls, [])

    def test_cleanup_is_refused_for_a_disc(self):
        self.attach()
        self.win.cleanup_pick.setCurrentIndex(1)
        calls = list(self.fake.calls)
        self.win.install_clicked()
        self.assertEqual(self.titles()[-1], "Cleanup not allowed")
        self.assertEqual(self.seen[-1].lead.text(), f"{DISC_REFUSAL}. Nothing was run.")
        self.assertNotIn("Install this game?", self.titles())
        self.assertEqual(self.fake.calls, calls)
        self.assertTrue((self.mnt / "setup.exe").exists())

    def test_the_choose_dialog_is_refused_while_running(self):
        self.win.run = {"notes": []}
        self.addCleanup(setattr, self.win, "run", None)
        with mock.patch.object(qw.QFileDialog, "getOpenFileName",
                               side_effect=AssertionError("asked")):
            self.win.choose_installer()


class DeleteImageTests(DiscBase):
    def test_shown_only_for_the_disc_and_back_to_off_for_another_installer(self):
        self.win.set_installer(str(self.setup))
        self.assertFalse(self.win.delete_image_box.isVisibleTo(self.win))
        self.attach()
        self.assertTrue(self.win.delete_image_box.isVisibleTo(self.win))
        self.assertFalse(self.win.delete_image_box.isChecked())
        self.win.delete_image_box.setChecked(True)
        self.assertTrue(self.win.opts.delete_image)
        self.win.use_installer(str(self.other))
        self.assertFalse(self.win.delete_image_box.isVisibleTo(self.win))
        self.assertFalse(self.win.opts.delete_image)
        self.attach()
        self.assertFalse(self.win.delete_image_box.isChecked())

    def test_back_to_off_when_a_disc_is_attached_again_at_the_same_place(self):
        self.attach()
        self.win.delete_image_box.setChecked(True)
        self.assertTrue(self.win.opts.delete_image)
        self.attach()  # the same path again: another image may have the same label
        self.assertTrue(self.win.delete_image_box.isVisibleTo(self.win))
        self.assertFalse(self.win.opts.delete_image)
        self.assertFalse(self.win.delete_image_box.isChecked())

    def test_not_offered_for_an_image_chosen_through_a_link(self):
        via = self.base / "via"
        via.symlink_to(self.iso.parent)
        self.attach(via / self.iso.name)
        self.assertFalse(self.win.delete_image_box.isVisibleTo(self.win))

    def run_with_delete(self, answer):
        self.attach()
        self.win.delete_image_box.setChecked(True)
        self.answers.update({"Install this game?": True, qw.DELETE_TITLE: answer})
        self.win.install_clicked()
        approval = self.dialog("Install this game?")
        self.assertIn("After a successful install: delete disc.iso (", approval.lead.text())
        self.assertIn("this cannot be undone", self.full(approval))
        self.assertFalse(self.win.delete_image_box.isChecked())  # back to off at once
        wait_for(lambda: self.win.run is None)

    def test_keep_is_the_default_and_keeps_it(self):
        self.run_with_delete(False)
        ask = self.dialog(qw.DELETE_TITLE)
        self.assertTrue(ask.cancel.isDefault())
        self.assertEqual(ask.cancel.text(), "Keep")
        self.assertFalse(ask.ok.isDefault())
        self.assertTrue(ask.lead.text().startswith("Delete disc.iso ("))
        self.assertTrue(ask.lead.text().endswith("? It cannot be undone."))
        self.assertTrue(self.iso.exists())
        self.assertFalse(self.fake.mounted or self.fake.looped, self.fake.calls)  # detached
        self.assertIn("Kept disc.iso: you chose to keep it", self.win.after_lines.text())
        self.assertEqual(self.win.installer, "")

    def test_delete_deletes_only_the_image(self):
        self.run_with_delete(True)
        self.assertFalse(self.iso.exists())
        self.assertTrue(self.iso.parent.is_dir())
        self.assertIn("Deleted disc.iso", self.win.after_lines.text())
        self.assertIn("Deleted disc.iso", self.win.last["timeline"].text())

    def test_setup_route_status_decides_and_the_log_says_it(self):
        self.win.opts.setup_instead = True
        log = self.base / "run.log"
        log.write_text("log\n")
        status = {"value": 1}

        def fake_run_tracked(plan, tool, create, track, env=None, run=None, options=None):
            return TrackedResult(status["value"], log, exit_status=status["value"])

        with mock.patch("gitfurl.runner.run_tracked", fake_run_tracked):
            self.run_with_delete(True)
            self.assertNotIn(qw.DELETE_TITLE, self.titles())
            self.assertIn("Kept disc.iso: the installer exited with status 1",
                          self.win.after_lines.text())
            self.assertTrue(self.iso.exists() and self.fake.mounted)
            status["value"] = 0
            self.win.delete_image_box.setChecked(True)
            self.win.install_clicked()
            wait_for(lambda: self.win.run is None)
        self.assertFalse(self.iso.exists())
        self.assertIn("Deleted disc.iso", log.read_text())

    def test_a_failed_run_asks_nothing_and_keeps_the_disc(self):
        self.attach()
        self.win.delete_image_box.setChecked(True)
        self.answers.update({"Install this game?": True, qw.DELETE_TITLE: True})

        def failed(plan, control, **_kw):
            return route.NativeOutcome(1, "it broke", None)

        with mock.patch("gitfurl.route.perform_native", failed):
            self.win.install_clicked()
            wait_for(lambda: self.win.run is None)
        self.assertNotIn(qw.DELETE_TITLE, self.titles())
        self.assertTrue(self.iso.exists())
        self.assertTrue(self.fake.mounted)
        self.assertIn("Kept disc.iso: the unpack did not complete", self.win.after_lines.text())


if __name__ == "__main__":
    unittest.main()
