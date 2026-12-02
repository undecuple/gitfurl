"""The Qt booklet window's support report, the Wine-missing banner with the package preview, and
Settings' Environment card. Offscreen (or under xvfb-run -a). No tool is probed: the doctor
and the package previews are replaced, and the report is built from a synthetic native run's
own files in a temporary folder. Skipped when PySide6 is not installed."""

import os
import stat
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtGui import QGuiApplication
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    from test_qt_parity import ParityBase
    from test_qt_window import wait_for
except ImportError:  # python -m unittest tests.test_qt_support
    from tests.test_qt_parity import ParityBase
    from tests.test_qt_window import wait_for

from gitfurl import planview
from gitfurl.doctor import ToolReport
from gitfurl.qt import support
from gitfurl.qt import window as qw

PREVIEW = (("Wine Setup and Wine prefix creation", "apt-get --simulate install wine"),)


def setUpModule():
    qw.application()


def no_wine(name):
    return "/nonexistent/umu-run" if name == "umu-run" else None


def report(wine_ok=True):
    def tool(name, ok):
        return ToolReport(name, f"/nonexistent/{name}" if ok else None,
                          f"{name}-1.0" if ok else None, None if ok else "not found on PATH")

    return {"platform": "Linux 6.0 (x86_64)", "wine": tool("wine", wine_ok),
            "bwrap": tool("bwrap", False), "umu": tool("umu-run", True)}


class BannerTests(ParityBase):
    def test_hidden_when_wine_is_found(self):
        self.win.set_installer(str(self.setup))
        self.assertFalse(self.win.banner.isVisibleTo(self.win))
        self.assertTrue(self.win.lib_banner.isHidden())

    def test_shown_with_the_package_preview_when_the_route_needs_wine(self):
        self.win.which = no_wine
        with mock.patch("gitfurl.doctor.dependency_previews", return_value=PREVIEW):
            self.win.set_installer(str(self.setup))  # native, prefix created first: Wine
        self.assertTrue(self.win.banner.isVisibleTo(self.win))
        self.assertEqual(self.win.banner.text.text(), planview.WINE_MISSING)
        self.assertIn("apt-get --simulate install wine", self.win.banner.preview.text())
        self.assertFalse(self.win.lib_banner.isHidden())  # on the Library page

    def test_not_needed_for_an_unpack_into_an_existing_prefix(self):
        self.make_prefix()
        self.win.which = no_wine
        self.win.opts.existing_prefix = "p1"
        self.win.set_installer(str(self.setup))
        self.assertEqual(self.win.page.route, "native")
        self.assertFalse(self.win.banner.isVisibleTo(self.win))

    def test_check_again_looks_again(self):
        self.win.which = no_wine
        self.win.refresh()
        self.assertTrue(self.win.banner.isVisibleTo(self.win))
        self.win.which = lambda n: f"/nonexistent/{n}"
        self.win.banner.button.click()
        self.assertFalse(self.win.banner.isVisibleTo(self.win))


class EnvironmentTests(ParityBase):
    def test_settings_checks_once_off_the_ui_thread(self):
        calls = []

        def doctor():
            calls.append(1)
            return report(wine_ok=False)

        self.win.doctor = doctor
        with mock.patch("gitfurl.doctor.dependency_previews", return_value=PREVIEW):
            self.win.show_page("settings")
            wait_for(lambda: self.win.env_report is not None)
        self.win.show_page("build")
        self.win.show_page("settings")
        self.assertEqual(calls, [1])
        texts = [w.text() for w in self.win.settings.widget.findChildren(qw.QWidget)
                 if hasattr(w, "text") and callable(w.text)]
        self.assertIn("Wine", texts)
        self.assertIn("unavailable (not found on PATH)", texts)
        self.assertIn("umu-run-1.0", texts)
        self.assertIn("apt-get --simulate install wine", self.win.settings.env_previews.text())
        self.win.settings.env_btn.click()
        wait_for(lambda: self.win.env_worker is None)
        self.assertEqual(calls, [1, 1])

    def test_a_failing_check_says_so(self):
        def doctor():
            raise OSError("no /proc")

        self.win.doctor = doctor
        self.win.show_page("settings")
        wait_for(lambda: self.win.env_worker is None)
        self.assertIn("The check failed", self.win.settings.env_status.text())


class ReportTests(ParityBase):
    def test_no_run_yet(self):
        dialog = support.SupportDialog(self.win, None)
        self.assertEqual(dialog.text, planview.REPORT_NONE)
        self.assertFalse(dialog.shareable)
        self.assertTrue(dialog.copy_btn.isHidden())
        self.assertTrue(dialog.close_btn.isDefault())

    def test_close_closes_the_dialog(self):
        # Its status line was once called `done`, which hid QDialog.done(): Close raised
        # "'QLabel' object is not callable" and the dialog stayed open.
        dialog = support.SupportDialog(self.win, None)
        dialog.show()
        dialog.close_btn.click()
        self.assertFalse(dialog.isVisible())
        self.assertEqual(dialog.result(), dialog.DialogCode.Rejected)

    def test_no_window_attribute_hides_a_qt_method(self):
        # Qt calls virtual methods (done, reject, closeEvent...) through the Python object, so
        # an attribute with such a name breaks the widget. Scan every Qt module's assignments.
        import ast
        from pathlib import Path

        from PySide6.QtWidgets import QDialog, QMainWindow

        qt_names = set(dir(QDialog)) | set(dir(QMainWindow))
        root = Path(support.__file__).parent
        bad = []
        for path in sorted(root.glob("*.py")):
            classes = [c for c in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
                       if isinstance(c, ast.ClassDef)
                       and any(ast.unparse(b).split(".")[-1].startswith("Q") for b in c.bases)]
            for cls in classes:  # classes built on a Qt class (a plain helper may use any name)
                for node in ast.walk(cls):
                    if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) \
                            and isinstance(node.value, ast.Name) and node.value.id == "self" \
                            and node.attr in qt_names:
                        bad.append(f"{path.name}:{node.lineno} self.{node.attr}")
        self.assertEqual(bad, [])

    def test_after_a_run_copy_and_save(self):
        self.win.set_installer(str(self.setup))
        self.answers = {"Install this game?": True}
        self.win.install_clicked()
        wait_for(lambda: self.win.run is None and self.win.last is not None)
        source = self.win.current_run_file()
        self.assertIsNotNone(source)
        self.win.support_btn.click()
        dialog = self.dialog("Support report")
        self.assertTrue(dialog.shareable, dialog.text)
        self.assertIn("gitfurl:", dialog.text)
        self.assertNotIn(str(self.base), dialog.text)  # the user's folders are scrubbed
        self.assertEqual(dialog.box.minimumHeight(), dialog.box.maximumHeight())
        dialog.copy()
        self.assertEqual(QGuiApplication.clipboard().text(), dialog.text)
        out = self.base / "report.txt"
        dialog.ask_path = lambda _p: str(out)
        dialog.save()
        self.assertEqual(out.read_text(), dialog.text)
        self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o600)
        dialog.save()  # never overwrites
        self.assertIn("nothing was written", dialog.status.text())

    def test_history_offers_it(self):
        self.win.set_installer(str(self.setup))
        self.answers = {"Install this game?": True}
        self.win.install_clicked()
        wait_for(lambda: self.win.run is None and self.win.last is not None)
        self.win.show_page("history")
        self.win.history.select(self.win.history.runs[0])
        self.win.history.report_btn.click()
        self.assertTrue(self.dialog("Support report").shareable)
