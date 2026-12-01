"""The Qt booklet window's run view (step 4, Watch it build): the stages with the current one
highlighted, the Activity panel, the timeline and the run's log in fixed-height boxes, during
and after a run. Offscreen (or under xvfb-run -a). The native unpack is the real one on
synthetic archives, or a stand-in that waits for the test; no Wine runs. Skipped when PySide6
is not installed."""

import os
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
    from test_qt_window import QtBase, wait_for
except ImportError:  # python -m unittest tests.test_qt_runview
    from tests.test_qt_window import QtBase, wait_for

from gitfurl import planview, route
from gitfurl.extract import ExtractResult
from gitfurl.qt import runview
from gitfurl.qt import window as qw


def setUpModule():
    qw.application()


class Held:
    """A native run that writes a log, a timeline row and progress, then waits for the test."""

    def __init__(self, base: Path):
        self.base = base
        self.go = threading.Event()
        self.started = threading.Event()

    def __call__(self, plan, control, *, on_progress=None, timeline=None, activity=None,
                 **_kw):
        log = self.base / "held.log"
        fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.write(fd, b"synthetic log line one\nsynthetic log line two\n")
        os.close(fd)
        timeline.log_path = log
        timeline.add("note", "Unpacking the archives", "the plan you approved")
        on_progress(512, 2048, 1.0)
        self.started.set()
        assert self.go.wait(30), "the test never let the run end"
        return route.NativeOutcome(0, None, route.NativeResult(
            0, ExtractResult(plan.extract.dest), log, None, []))


class RunViewTests(QtBase):
    def test_only_the_preview_row_before_a_run(self):
        """No installer: step 4 is hidden. A plan: only its short preview row (the timeline
        preview is closed; test_qt_parity_gaps opens it); the activity and log stay hidden."""
        rv = self.win.runview
        self.assertFalse(rv.isVisibleTo(self.win))
        self.assertEqual(rv.timeline.toPlainText(), runview.TL_EMPTY)
        self.win.set_installer(str(self.setup))
        self.assertTrue(rv.preview_bar.isVisibleTo(self.win))
        for w in (rv.header, rv.activity, rv.timeline, rv.log, rv.follow):
            self.assertFalse(w.isVisibleTo(self.win))

    def test_mid_run_and_after(self):
        held = Held(self.base)
        self.make_prefix()
        self.win.opts.existing_prefix = "p1"
        self.win.set_installer(str(self.setup))
        self.answer = True
        with mock.patch("gitfurl.route.perform_native", held):
            self.win.install_clicked()
            wait_for(lambda: held.started.is_set() or self.win.run is None)
            self.assertTrue(held.started.is_set(), self.win.last and self.win.last["result"])
            view = self.win.runview
            self.assertTrue(view.isVisibleTo(self.win))
            wait_for(lambda: "Unpacking the archives" in view.timeline.toPlainText())
            self.assertIn("You approved the plan", view.timeline.toPlainText())
            wait_for(lambda: "synthetic log line two" in view.log.toPlainText())
            self.assertIn("4a", view.current_stage())
            self.assertIn("Unpack the archives", view.current_stage())
            for box in (view.activity, view.timeline, view.log):
                self.assertEqual(box.minimumHeight(), box.maximumHeight())
            held.go.set()
            wait_for(lambda: self.win.run is None)
        self.assertTrue(view.isVisibleTo(self.win))  # the run's last state stays
        self.assertEqual(view.current_stage(), "")
        self.assertTrue(all(lab.property("state") == "done" for lab in view.stage_labels))
        self.assertFalse(self.win.tick_timer.isActive())

    def test_log_box_pauses_when_follow_is_off(self):
        view = self.win.runview
        view.follow.setChecked(False)
        tl = mock.Mock(log_path=None, ended=True)
        tl.lines.return_value = ["a row"]
        view.tick({"timeline": tl, "activity": lambda: "busy"})
        self.assertEqual(view.activity.toPlainText(), "busy")
        self.assertEqual(view.log.toPlainText(), "")
        view.follow.setChecked(True)
        self.assertEqual(view.log.toPlainText(), runview.LOG_NONE)

    def test_a_failing_activity_source_never_stops_the_window(self):
        view = self.win.runview

        def broken():
            raise RuntimeError("no")

        view.tick({"activity": broken})
        self.assertEqual(view.activity.toPlainText(), "Activity is unavailable for this run.")

    def test_unreadable_log_says_why(self):
        log = self.base / "open.log"
        log.write_text("x")
        log.chmod(0o644)  # not private: read_log_tail refuses it
        tl = mock.Mock(log_path=log, ended=False)
        tl.lines.return_value = []
        self.win.runview.tick({"timeline": tl})
        self.assertIn("could not be read", self.win.runview.log.toPlainText())
        self.assertTrue(planview.read_log_tail)  # the same reader as the classic log window
