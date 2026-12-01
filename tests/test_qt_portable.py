"""The Qt booklet window's Offline Setup (portable install): Setup in bwrap with the network
off, offered as the classic window offers it (Wine only, bwrap on PATH), in the plan and the
Stop text. Offscreen (or under xvfb-run -a). bwrap is never run: its path is faked and the
approval is cancelled (or the run replaced). Skipped when PySide6 is not installed."""

import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QLabel  # noqa: F401
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    from test_qt_parity import ParityBase
except ImportError:  # python -m unittest tests.test_qt_portable
    from tests.test_qt_parity import ParityBase

from gitfurl import planview
from gitfurl.qt import window as qw

BWRAP = "/nonexistent/bin/bwrap"


def setUpModule():
    qw.application()


def with_bwrap(name):
    return {"wine": "/nonexistent/wine", "umu-run": "/nonexistent/umu-run",
            "bwrap": BWRAP}.get(name)


class PortableTests(ParityBase):
    def portable(self):
        return self.win.switches["portable"]

    def test_off_without_bwrap_with_the_reason(self):
        self.win.set_installer(str(self.setup))
        self.assertFalse(self.portable().isEnabled())
        self.assertIn("bwrap (bubblewrap) was not found", self.win.portable_note.text())

    def test_off_for_proton(self):
        self.win.which = with_bwrap
        self.win.opts.portable = True
        self.win.opts.runtime = "proton"
        self.win.set_installer(str(self.setup))
        self.assertFalse(self.win.opts.portable)
        self.assertFalse(self.portable().isEnabled())
        self.assertIn("proton runtime", self.win.portable_note.text())

    def test_on_runs_setup_in_bwrap_and_says_so(self):
        self.win.which = with_bwrap
        self.win.set_installer(str(self.setup))
        self.assertEqual(self.win.page.route, "native")
        self.assertTrue(self.portable().isEnabled())
        self.assertEqual(self.win.portable_note.text(), planview.PORTABLE_NOTE)
        self.portable().setChecked(True)
        self.assertEqual(self.win.page.route, "wine")  # a Setup-only option, as classic
        with mock.patch("gitfurl.portable.find_bwrap", return_value=BWRAP), \
                mock.patch("gitfurl.portable._wine_binary", return_value="/nonexistent/wine"):
            self.win.install_clicked()
        titles = self.titles()
        self.assertIn("Install this game?", titles, titles)
        full = self.full(self.dialog("Install this game?"))
        self.assertIn("PORTABLE INSTALL: the installer runs inside bwrap", full)
        self.assertIn("Network: off for Setup.", full)
        self.assertIsNone(self.win.run)

    def test_no_fallback_when_bwrap_is_gone_at_the_approval(self):
        self.win.which = with_bwrap
        self.win.opts.portable = True
        self.win.set_installer(str(self.setup))
        with mock.patch("gitfurl.portable.find_bwrap", return_value=None):
            self.win.install_clicked()
        self.assertEqual(self.titles(), ["Cannot build"])
        self.assertIn("will not fall back", self.full(self.seen[-1]))
        self.assertIsNone(self.win.run)

    def test_stop_text_for_a_portable_run(self):
        plan = mock.Mock(portable=True)
        self.win.run = {"kind": "wine", "stopping": False, "plan": plan, "page": self.win.page,
                        "control": mock.Mock()}
        self.addCleanup(setattr, self.win, "run", None)
        self.win.stop_clicked()
        self.assertIn("This was a portable run", self.full(self.dialog("Stop the run?")))
        self.assertFalse(self.win.run["stopping"])
