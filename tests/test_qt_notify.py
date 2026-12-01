"""The booklet window tells you when a run ends while it is not the active window: a tray
message when the desktop has a tray, else the taskbar's attention hint, and nothing when the
window is active, the Settings switch is off or no run was approved. QSystemTrayIcon and
QApplication.alert are mocked, so nothing reaches the desktop; the stylesheet is never applied
again (GapBase). Offscreen (or under xvfb-run -a); synthetic installers only, and the unpack is
a stand-in. Skipped when PySide6 is not installed."""

import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QIcon
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    from test_qt_parity_gaps import GapBase
    from test_qt_window import wait_for
except ImportError:  # python -m unittest tests.test_qt_notify
    from tests.test_qt_parity_gaps import GapBase
    from tests.test_qt_window import wait_for

from gitfurl import route, viewprefs
from gitfurl.extract import ExtractResult
from gitfurl.qt import notify
from gitfurl.qt import window as qw

LINE = "gitfurl: demo finished. Setup finished normally (exit code 0)."


def setUpModule():
    # Another module's application is used as it is: making it again sets the stylesheet
    # again, which re-polishes every widget the Qt tests made so far.
    if QApplication.instance() is None:
        qw.application()


class EndLineTests(unittest.TestCase):
    def test_first_sentence_only(self):
        self.assertEqual(notify.end_line("demo", "finished", "Setup finished normally (exit "
                                         "code 0). gitfurl saw 4 new files."), LINE)

    def test_no_paths(self):
        for outcome in ("The run failed: /home/u/x.exe is gone.", "Nothing was unpacked. ~/x",
                        "The unpack ended with an error in C:\\Games\\x."):
            line = notify.end_line("demo", "failed", outcome)
            self.assertNotRegex(line.split(". ", 1)[-1], r"[/\\~]")
        self.assertEqual(notify.end_line("demo", "failed", "The run failed: /x/y."),
                         "gitfurl: demo failed.")
        self.assertEqual(notify.end_line("demo", "stopped", ""), "gitfurl: demo stopped.")


class Mocked:
    """QSystemTrayIcon (with a tray) and QApplication.alert replaced; nothing reaches the
    desktop."""

    def mock_desktop(self):
        self.tray_cls = mock.MagicMock(name="QSystemTrayIcon")
        self.tray_cls.isSystemTrayAvailable.return_value = True
        for p in (mock.patch.object(notify, "QSystemTrayIcon", self.tray_cls),
                  mock.patch.object(notify.QApplication, "alert")):
            p.start()
            self.addCleanup(p.stop)
        self.alert = notify.QApplication.alert
        self.tray = self.tray_cls.return_value

    def nothing_told(self):
        self.tray.showMessage.assert_not_called()
        self.alert.assert_not_called()

    def away(self):
        """No window of this application is the active one."""
        return mock.patch.object(notify.QApplication, "activeWindow", return_value=None)


class TellTests(Mocked, unittest.TestCase):
    """The notifier on a small stand-in window (the booklet window's is the same object)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.mock_desktop()
        self.host = QWidget()
        self.host.resize(200, 100)
        self.addCleanup(self.host.deleteLater)
        self.addCleanup(self.host.close)
        self.notifier = notify.EndNotifier(self.host, QIcon())

    def test_active_window_is_not_told(self):
        self.host.show()
        self.host.activateWindow()
        self.host.raise_()
        QTest.qWait(50)
        self.assertTrue(notify.window_active(self.host))
        self.assertIsNone(self.notifier.tell(LINE))
        self.nothing_told()

    def test_a_dialog_of_the_window_counts_as_the_window(self):
        child = QWidget(self.host, Qt.Dialog)
        with mock.patch.object(notify.QApplication, "activeWindow", return_value=child):
            self.assertTrue(notify.window_active(self.host))
            self.assertIsNone(self.notifier.tell(LINE))
        self.nothing_told()

    def test_inactive_with_a_tray_shows_the_message(self):
        with self.away():
            self.assertEqual(self.notifier.tell(LINE), "tray")
        self.tray.show.assert_called_once_with()
        self.tray.showMessage.assert_called_once_with(
            "gitfurl", LINE, self.tray_cls.MessageIcon.Information, notify.SHOW_MS)
        self.alert.assert_not_called()
        self.assertTrue(self.notifier.timer.isActive())  # the tray icon goes again
        self.notifier.timer.timeout.emit()
        self.tray.hide.assert_called_once_with()

    def test_no_tray_asks_the_taskbar(self):
        self.tray_cls.isSystemTrayAvailable.return_value = False
        with self.away():
            self.assertEqual(self.notifier.tell(LINE), "alert")
        self.alert.assert_called_once_with(self.host, 0)
        self.tray_cls.assert_not_called()

    def test_switch_off_tells_nothing(self):
        self.assertIsNone(viewprefs.save(viewprefs.ViewPrefs(notify_end=False)))
        with self.away():
            self.assertIsNone(self.notifier.tell(LINE))
        self.nothing_told()


class RunEndTests(Mocked, GapBase):
    """One booklet window for every case: each window the Qt tests make is polished again by
    every later stylesheet, so this module makes only one."""

    def setUp(self):
        super().setUp()
        self.mock_desktop()
        self.win.set_installer(str(self.setup))

    def install(self, answer, outcome=None):
        self.answer = answer
        fake = (mock.patch("gitfurl.route.perform_native", return_value=outcome)
                if outcome is not None else
                mock.patch("gitfurl.route.perform_native", side_effect=AssertionError("ran")))
        with fake, self.away():
            self.win.install_clicked()
            wait_for(lambda: self.win.run is None)

    def test_only_an_approved_run_that_ends_is_told(self):
        # the booklet window has no dry run: looking at the plan and cancelling is its
        # plan-only action, and it tells nothing
        self.install(False)
        self.assertIn("Install this game?", [d.windowTitle() for d in self.seen])
        self.nothing_told()

        self.install(True, route.NativeOutcome(1, "it broke", None))
        text = self.tray.showMessage.call_args.args[1]
        self.assertTrue(text.startswith("gitfurl: name-game failed."), text)

        log = self.base / "run.log"
        log.write_text("synthetic\n")
        self.win.set_installer(str(self.setup))
        self.install(True, route.NativeOutcome(0, None, route.NativeResult(
            0, ExtractResult(self.win.page.native_plan.extract.dest), log, None, [])))
        self.assertEqual(self.tray.showMessage.call_count, 2)
        text = self.tray.showMessage.call_args.args[1]
        self.assertEqual(text, notify.end_line("name-game", "finished",
                                               self.win.last["what"].outcome))
        self.assertTrue(text.startswith("gitfurl: name-game finished."), text)
        self.assertNotIn(str(self.base), text)
        self.alert.assert_not_called()

        # Settings' switch, saved through Settings' Save: off, a finished run tells nothing
        settings = self.win.settings
        self.assertTrue(settings.notify.isChecked())  # on by default
        settings.notify.setChecked(False)
        self.assertEqual(settings.status.text(), "Not saved yet.")
        self.assertTrue(viewprefs.load().notify_end)  # nothing applies before Save
        self.assertTrue(settings.save())
        self.assertFalse(viewprefs.load().notify_end)
        self.assertIn('"notify_end": false', viewprefs.prefs_path().read_text())
        self.win.set_installer(str(self.setup))
        self.install(True, route.NativeOutcome(1, "it broke", None))
        self.assertEqual(self.tray.showMessage.call_count, 2)
        settings.load()
        self.assertFalse(settings.notify.isChecked())


if __name__ == "__main__":
    unittest.main()
