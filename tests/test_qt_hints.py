"""The booklet window's run-end view shows what probably went wrong (gitfurl.hints) after a
failed Setup run: at most three hints, each a line, its next step and a Details link with the
matched line (paths relative to the prefix); nothing after a good run. The Setup run is a
stand-in (run_tracked mocked) that returns a synthetic log. Offscreen; skipped without
PySide6."""

import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QLabel, QPushButton
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    from test_qt_parity import ParityBase
    from test_qt_window import wait_for
except ImportError:  # python -m unittest tests.test_qt_hints
    from tests.test_qt_parity import ParityBase
    from tests.test_qt_window import wait_for

from gitfurl import hints
from gitfurl.qt import window as qw
from gitfurl.runner import TrackedResult

LOG = ("command: wine setup.exe\n---\n"
       '0024:err:module:import_dll Library d3dx9_43.dll (which is needed by '
       'L"C:\\\\Games\\\\Demo\\\\demo.exe") not found\n'
       "err:module:import_dll Library b.dll not found\n"
       "err:module:import_dll Library c.dll not found\n"
       "err:module:import_dll Library d.dll not found\n"
       "--- exit status {status}\n")


def setUpModule():
    qw.application()


class HintViewTests(ParityBase):
    def run_setup(self, status: int):
        self.win.opts.setup_instead = True
        self.win.set_installer(str(self.setup))
        log = self.base / "run.log"
        log.write_text(LOG.format(status=status))

        def fake_run_tracked(plan, tool, create, track, env=None, run=None, options=None):
            return TrackedResult(status, log, exit_status=status)

        self.answers = {"Install this game?": True}
        with mock.patch("gitfurl.runner.run_tracked", fake_run_tracked):
            self.win.install_clicked()
            wait_for(lambda: self.win.run is None)

    def hint_texts(self):
        return [w.text() for w in self.win.hints_w.findChildren(QLabel)]

    def test_a_failed_run_shows_three_hints_with_details(self):
        self.run_setup(1)
        self.assertTrue(self.win.hints_w.isVisibleTo(self.win))
        texts = self.hint_texts()
        self.assertEqual(texts[0], hints.TITLE)
        found = [t for t in texts if t.startswith("Wine could not find")]
        self.assertEqual(len(found), hints.MAX_HINTS)
        self.assertIn("d3dx9_43.dll", found[0])
        self.assertEqual(sum(t.startswith("Next: Run the installer of the runtime")
                             for t in texts), hints.MAX_HINTS)
        links = [b for b in self.win.hints_w.findChildren(QPushButton) if b.text() == "Details"]
        self.assertEqual(len(links), hints.MAX_HINTS)
        self.seen.clear()
        links[0].click()
        dialog = self.seen[-1]
        self.assertEqual(dialog.box.toPlainText(), '0024:err:module:import_dll Library '
                         'd3dx9_43.dll (which is needed by L"drive_c/Games/Demo/demo.exe") '
                         "not found")
        self.assertTrue(dialog.cancel.isDefault())
        # the outcome itself is unchanged by the hints
        self.assertEqual(self.win.last["what"].outcome, self.win.outcome.text())

    def test_a_good_run_shows_none(self):
        self.run_setup(0)
        self.assertFalse(self.win.hints_w.isVisibleTo(self.win))
        self.assertEqual(self.win.last["hints"], [])


if __name__ == "__main__":
    unittest.main()
