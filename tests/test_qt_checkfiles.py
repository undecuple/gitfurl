"""The booklet (Qt) window's Library: Check files (gitfurl.checkfiles in qt.checkdialog).
Offscreen (or under xvfb-run -a); a synthetic prefix in a temporary folder only, and stand-ins
for the check where the result is given; nothing is run, created or deleted. The stylesheet is
not applied again (see test_qt_parity_gaps.GapBase). Skipped when PySide6 is not installed."""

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
    from test_qt_parity import ParityBase
    from test_qt_window import wait_for
except ImportError:  # python -m unittest tests.test_qt_checkfiles
    from tests.test_qt_parity import ParityBase
    from tests.test_qt_window import wait_for

from gitfurl import checkfiles
from gitfurl.qt import checkdialog
from gitfurl.qt import window as qw


def setUpModule():
    qw.application()


def result(changed=(), missing=(), total=5, stopped=False):
    res = checkfiles.CheckResult("p1", Path("/x/p1"))
    res.used = [checkfiles.Record(Path("/x/r"), "20261201-101500", Path("/x/p1/drive_c/G"),
                                  "C:\\G", (1, 2), total, True)]
    res.total = total
    res.changed = [(p, "content differs") for p in changed]
    res.missing = list(missing)
    res.changed_count, res.missing_count = len(res.changed), len(res.missing)
    res.checked = total if not stopped else 1
    res.matched = res.checked - res.changed_count - res.missing_count
    res.stopped = stopped
    res.notes.append(checkfiles.NOT_LOOKED)
    return res


class CheckFilesTests(ParityBase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(qw, "apply_stylesheet")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.make_prefix()
        self.shown = []
        self.win.show_page("library")
        self.lib = self.win.library
        self.lib.show_dialog = self.shown.append  # not exec(): the test drives it

    def run_check(self, fake=None):
        if fake is not None:
            self.lib.check_args = {"check": fake}
        self.lib.cards["p1"].buttons["check"].click()
        dialog = self.shown[-1]
        self.addCleanup(dialog.reject)
        return dialog

    def test_a_ready_prefix_has_check_files(self):
        self.assertEqual(self.lib.cards["p1"].buttons["check"].text(), "Check files")

    def test_changed_and_missing_paths_in_the_scroll_box(self):
        res = result(changed=["data/a.bin"], missing=[f"m{i}.dat" for i in range(600)],
                     total=700)
        dialog = self.run_check(lambda name, cancel, on_progress: res)
        height = dialog.height()
        wait_for(lambda: dialog.check_result is not None)
        self.assertEqual(dialog.lead.text(), "99 of 700 files match; 1 changed; 600 missing.")
        text = dialog.box.toPlainText()
        self.assertTrue(text.startswith("changed: data/a.bin (content differs)\nmissing: m0.dat"))
        self.assertIn(f"... and {601 - checkdialog.SHOWN} more", text)
        self.assertNotIn("m599.dat", text)
        self.assertIn("record: C:\\G", text)
        self.assertFalse(dialog.stop_btn.isVisible())
        self.assertEqual(dialog.height(), height)  # a fixed size: never a growing dialog

    def test_an_unfinished_unpack_never_says_every_file_is_as_written(self):
        res = result()
        res.used[0].complete = False
        dialog = self.run_check(lambda name, cancel, on_progress: res)
        wait_for(lambda: dialog.check_result is not None)
        self.assertEqual(dialog.lead.text(), "5 of 5 files match; 0 changed; 0 missing. That "
                         "unpack did not finish, so the record lists only the files written "
                         "before it ended.")
        self.assertNotIn("Every file", dialog.lead.text())

    def test_unreadable_lines_and_a_short_record(self):
        res = result()
        res.unreadable, res.short = 2, ["r: the end line counts 7 files, the record lists 5"]
        dialog = self.run_check(lambda name, cancel, on_progress: res)
        wait_for(lambda: dialog.check_result is not None)
        self.assertEqual(dialog.lead.text(), "5 of 5 files match; 0 changed; 0 missing. The "
                         "record itself is not whole; see below.")
        self.assertTrue(dialog.box.toPlainText().startswith(
            "2 line(s) of the record could not be read."))

    def test_a_record_that_cannot_be_read_is_one_plain_line(self):
        res = checkfiles.CheckResult("p1", Path("/x/p1"))
        res.error = "the file record could not be read: r.files.jsonl (not a file record)"
        dialog = self.run_check(lambda name, cancel, on_progress: res)
        wait_for(lambda: dialog.check_result is not None)
        self.assertEqual(dialog.lead.text(), res.error)
        self.assertEqual(dialog.box.toPlainText(), "")

    def test_an_empty_record_says_so(self):
        res = result(total=0)
        dialog = self.run_check(lambda name, cancel, on_progress: res)
        wait_for(lambda: dialog.check_result is not None)
        self.assertEqual(dialog.lead.text(), "The record lists no files. There is nothing to "
                                             "check.")
        self.assertNotIn("Every file", dialog.lead.text())

    def test_all_match(self):
        dialog = self.run_check(lambda name, cancel, on_progress: result())
        wait_for(lambda: dialog.check_result is not None)
        self.assertEqual(dialog.lead.text(), "5 of 5 files match; 0 changed; 0 missing. "
                                             "Every file is as gitfurl wrote it.")

    def test_no_record_with_the_real_check(self):
        dialog = self.run_check()
        wait_for(lambda: dialog.check_result is not None)
        self.assertTrue(dialog.lead.text().startswith(checkfiles.NO_RECORD))

    def test_stop_ends_the_check_and_the_window_stays_responsive(self):
        started = threading.Event()

        def slow(name, cancel, on_progress):
            started.set()
            while not cancel.wait(0.01):
                pass
            return result(stopped=True)

        dialog = self.run_check(slow)
        wait_for(started.is_set)
        self.assertTrue(dialog.running)
        dialog.stop_btn.click()
        wait_for(lambda: dialog.check_result is not None)
        self.assertTrue(dialog.lead.text().startswith("Stopped after 1 of 5 files"))

    def test_the_worker_does_not_hold_the_dialog(self):
        """No reference cycle dialog -> worker -> function -> dialog: Python's cycle collector
        could otherwise free the dialog's widgets on a worker thread, which crashes Qt."""
        started = threading.Event()

        def slow(name, cancel, on_progress):
            started.set()
            cancel.wait(10)
            return result(stopped=True)

        dialog = self.run_check(slow)
        wait_for(started.is_set)
        self.assertFalse(holds(dialog.worker.fn, dialog))
        dialog.stop_btn.click()
        wait_for(lambda: dialog.check_result is not None)
        self.assertIsNone(dialog.worker.fn)

    def test_close_while_running_stops_and_waits(self):
        seen = []

        def slow(name, cancel, on_progress):
            cancel.wait(10)
            seen.append(cancel.is_set())
            return result(stopped=True)

        dialog = self.run_check(slow)
        dialog.reject()
        self.assertEqual(seen, [True])
        self.assertFalse(dialog.worker.isRunning())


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
