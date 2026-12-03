"""The booklet (Qt) window's Library: Survey a folder… (gitfurl.survey in qt.surveydialog).
Offscreen (or under xvfb-run -a). Synthetic installers and archives in a temporary folder, and
stand-ins for the survey where its timing matters; disc images are never attached (the survey
is a stand-in whenever images are included). Nothing is run, created or deleted. Skipped when
PySide6 is not installed."""

import os
import stat
import threading
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QLabel  # noqa: F401
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    from test_qt_parity import ParityBase
    from test_qt_window import wait_for
except ImportError:  # python -m unittest tests.test_qt_survey
    from tests.test_qt_parity import ParityBase
    from tests.test_qt_window import wait_for

from gitfurl import survey
from gitfurl.qt import surveydialog
from gitfurl.qt import window as qw


def setUpModule():
    qw.application()


class SurveyTests(ParityBase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(qw, "apply_stylesheet")
        patcher.start()
        self.addCleanup(patcher.stop)
        (self.base / "tool.exe").write_bytes(b"MZ" + b"\0" * 300)
        (self.base / "disc.iso").write_bytes(b"\0" * 4096)
        self.shown = []
        self.win.show_page("library")
        self.lib = self.win.library
        self.lib.show_dialog = self.shown.append  # not exec(): the test drives it
        self.lib.pick_folder = lambda: str(self.base)

    def open(self, **survey_args):
        self.lib.survey_args = survey_args
        self.lib.survey_btn.click()
        dialog = self.shown[-1]
        self.addCleanup(dialog.reject)
        return dialog

    def cells(self, dialog, row):
        return [dialog.table.item(row, c).text() for c in range(len(surveydialog.COLUMNS) - 1)]

    def test_the_button_and_the_rows(self):
        self.assertEqual(self.lib.survey_btn.text(), "Survey a folder…")
        dialog = self.open()
        height = dialog.height()
        wait_for(lambda: dialog.result_value is not None)
        self.assertIsInstance(dialog.result_value, survey.Survey)
        paths = [dialog.table.item(i, 5).text() for i in range(dialog.table.rowCount())]
        self.assertEqual(paths, ["NAME game/setup.exe", "tool.exe", "disc.iso"])
        first = self.cells(dialog, 0)
        self.assertEqual(first[:3], ["native", "Inno", "2"])
        self.assertEqual(self.cells(dialog, 1)[0], "not recognised")
        self.assertEqual(self.cells(dialog, 2)[0], "skipped")
        lead = dialog.lead.text().splitlines()
        self.assertLessEqual(len(lead), 3)
        self.assertEqual(lead[0], f"2 installers in {self.base.name}: 1 native, 0 Setup, 1 not "
                                  "recognised, 0 could not be read.")
        self.assertIn("1 disc image skipped", dialog.totals.text())
        self.assertEqual(dialog.progress.text(), "2 of 2")
        self.assertEqual(dialog.height(), height)  # a fixed size: it never grows
        self.assertFalse(dialog.stop_btn.isVisibleTo(dialog))
        self.assertTrue(dialog.save_btn.isEnabled())

    def test_progress_and_stop(self):
        release = threading.Event()
        self.addCleanup(release.set)
        started = threading.Event()

        def planner(path, shown):
            if shown == "tool.exe":
                started.set()
                release.wait(10)
            return survey.plan_one(path, shown)

        real = survey.run
        dialog = self.open(run=lambda *a, **kw: real(*a, planner=planner, **kw))
        wait_for(started.is_set)
        wait_for(lambda: dialog.progress.text() == "1 of 2")
        self.assertTrue(dialog.stop_btn.isVisibleTo(dialog))
        self.assertTrue(dialog.running)
        dialog.stop_btn.click()
        self.assertEqual(dialog.lead.text(), surveydialog.STOPPING)
        wait_for(lambda: dialog.result_value is not None)
        self.assertTrue(dialog.result_value.stopped)
        self.assertEqual(dialog.table.rowCount(), 1)
        self.assertTrue(dialog.lead.text().splitlines()[-1].startswith("Stopped. "))

    def test_the_worker_does_not_hold_the_dialog(self):
        """No reference cycle dialog -> worker -> function -> dialog: Python's cycle collector
        could otherwise free the dialog's widgets on the survey's worker thread (it allocates a
        lot), which crashed Qt on CI."""
        release = threading.Event()
        self.addCleanup(release.set)
        started = threading.Event()

        def planner(path, shown):
            started.set()
            release.wait(10)
            return survey.plan_one(path, shown)

        real = survey.run
        dialog = self.open(run=lambda *a, **kw: real(*a, planner=planner, **kw))
        wait_for(started.is_set)
        self.assertFalse(holds(dialog.worker.fn, dialog))
        release.set()
        wait_for(lambda: dialog.result_value is not None)
        self.assertIsNone(dialog.worker.fn)

    def test_use_this_installer_puts_it_on_the_build_page(self):
        dialog = self.open()
        wait_for(lambda: dialog.result_value is not None)
        btn = dialog.table.cellWidget(0, len(surveydialog.COLUMNS) - 1)
        self.assertEqual(btn.text(), "Use")
        with mock.patch("subprocess.Popen", side_effect=AssertionError("nothing runs")):
            btn.click()
        self.assertEqual(self.win.current_page, "build")
        self.assertEqual(self.win.installer, str(self.setup))
        self.assertIsNone(self.win.run)

    def test_images_ask_first_and_stop_detaches(self):
        calls = []

        def fake_run(folder, **kw):
            calls.append(kw)
            return survey.Survey(Path(folder), kw["depth"])

        dialog = self.open(run=fake_run)
        wait_for(lambda: dialog.result_value is not None)
        self.assertFalse(calls[0]["images"])
        dialog.images_box.setChecked(True)
        self.answers["Attach the disc images?"] = False
        dialog.again_btn.click()
        self.assertEqual(len(calls), 1)  # not approved: nothing started
        self.assertIn("Not approved", dialog.lead.text())
        asked = self.dialog("Attach the disc images?")
        self.assertIn("Attaching runs udisksctl", asked.lead.text())
        self.assertIn("disc image: disc.iso", asked.boxes["plan"].toPlainText())
        self.answers["Attach the disc images?"] = True
        dialog.again_btn.click()
        wait_for(lambda: len(calls) == 2 and dialog.result_value is not None)
        self.assertTrue(calls[1]["images"])
        self.assertEqual(calls[1]["found"].images, [self.base / "disc.iso"])

    def test_stop_with_images_detaches(self):
        log = []
        release = threading.Event()
        self.addCleanup(release.set)

        class Disc:
            def __init__(self, image):
                self.setup = image

            def __enter__(self):
                log.append("attach")
                return self

            def __exit__(self, *exc):
                log.append("detach")

        def slow(path, shown):
            if shown == "disc.iso":
                log.append("planning")
                release.wait(10)
                log.append("ended")
            return survey.Row(shown, path, survey.NOT_RECOGNISED)

        real = survey.run
        self.answers["Attach the disc images?"] = True
        dialog = self.open(run=lambda *a, **kw: real(*a, planner=slow, probe=Path,
                                                     attach=Disc, **kw))
        wait_for(lambda: dialog.result_value is not None)
        dialog.images_box.setChecked(True)
        dialog.again_btn.click()
        wait_for(lambda: "planning" in log)
        dialog.stop()
        self.assertEqual(log, ["attach", "planning"])  # no detach while it still reads
        wait_for(lambda: dialog.lead.text() == surveydialog.STOPPING)
        threading.Timer(0.3, release.set).start()  # after the survey has seen Stop
        wait_for(lambda: dialog.result_value is not None)
        self.assertEqual(log, ["attach", "planning", "ended", "detach"])
        self.assertTrue(dialog.result_value.stopped)

    def test_a_planning_that_does_not_end_keeps_the_disc_until_it_does(self):
        log = []
        release = threading.Event()
        self.addCleanup(release.set)

        class Disc:
            def __init__(self, image):
                self.setup = image

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                log.append("detach")

        def slow(path, shown):
            if shown == "disc.iso":
                release.wait(30)
            return survey.Row(shown, path, survey.NOT_RECOGNISED)

        real = survey.run
        self.answers["Attach the disc images?"] = True
        patcher = mock.patch.object(survey, "GRACE_S", 0.2)
        patcher.start()
        self.addCleanup(patcher.stop)
        dialog = self.open(run=lambda *a, **kw: real(*a, planner=slow, probe=Path,
                                                     attach=Disc, **kw))
        wait_for(lambda: dialog.result_value is not None)
        dialog.time_limit = 0.2
        dialog.images_box.setChecked(True)
        dialog.again_btn.click()
        wait_for(lambda: dialog.result_value is not None)
        self.assertEqual(log, [])
        self.assertIn("disc.iso is still attached", dialog.totals.text())
        self.assertNotIn("detached again", dialog.lead.text())
        release.set()
        wait_for(lambda: "the disc image was detached" in dialog.totals.text())
        self.assertEqual(log, ["detach"])
        self.assertIn("disc.iso: its planning ended and the disc image was detached",
                      dialog.totals.text())

    def test_save_as_text(self):
        target = self.base.parent / "survey.txt"
        dialog = self.open(pick_save=lambda: str(target))
        wait_for(lambda: dialog.result_value is not None)
        dialog.save_btn.click()
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        self.assertIn("NAME game/setup.exe", target.read_text())
        dialog.save_btn.click()
        self.assertIn("already exists", dialog.progress.text())

    def test_close_waits_for_non_daemon_late_detach(self):
        release = threading.Event()
        detached = threading.Event()
        self.addCleanup(release.set)

        class Disc:
            def __init__(self, path):
                self.setup = path

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                detached.set()

        def slow(path, shown):
            if shown == "disc.iso":
                release.wait(5)
            return survey.Row(shown, path, survey.NOT_RECOGNISED)

        self.answers["Attach the disc images?"] = True
        dialog = self.open(run=lambda *a, **kw: survey.run(*a, planner=slow, probe=Path,
                                                           attach=Disc, **kw))
        wait_for(lambda: dialog.result_value is not None)
        with mock.patch.object(survey, "GRACE_S", 0.01):
            dialog.time_limit = 0.02
            dialog.start(images=True)
            wait_for(lambda: dialog.result_value is not None)
        pending, = dialog.result_value.pending
        timer = threading.Timer(0.1, release.set)
        timer.start()
        try:
            dialog.reject()
            self.assertFalse(pending.thread.daemon)
            self.assertTrue(detached.is_set())
        finally:
            release.set()
            timer.join()
            pending.wait(5)

    def test_close_while_running_stops_and_waits(self):
        release = threading.Event()
        self.addCleanup(release.set)
        started = threading.Event()

        def planner(path, shown):
            started.set()
            release.wait(10)

        real = survey.run
        dialog = self.open(run=lambda *a, **kw: real(*a, planner=planner, **kw))
        wait_for(started.is_set)
        dialog.reject()
        self.assertFalse(dialog.worker.isRunning())

    def test_off_while_busy(self):
        self.win.task = object()
        try:
            self.lib.refresh()
            self.assertFalse(self.lib.survey_btn.isEnabled())
            self.assertIsNone(self.lib.survey_folder())
        finally:
            self.win.task = None


def holds(fn, obj, depth: int = 4) -> bool:
    """Whether `fn`'s closure (and the closures of functions in it) reaches `obj`."""
    if depth < 0 or fn is None:
        return False
    for cell in getattr(fn, "__closure__", None) or ():
        try:
            value = cell.cell_contents
        except ValueError:
            continue
        if value is obj or getattr(value, "__self__", None) is obj:
            return True
        if callable(value) and holds(value, obj, depth - 1):
            return True
    return False


if __name__ == "__main__":
    unittest.main()
