"""No text cut off in the booklet window: every visible label, check box, radio button and push
button on the Build, Library, History and Settings pages is at least as wide as its text needs
(sizeHint; minimumSizeHint for a label that wraps), at 1440x900, 1280x800 and the 900x800
minimum. The Build page is checked with an Inno Setup installer that asks for tasks (step 2b
shown), with step 4's timeline preview open and with Advanced open. Offscreen; synthetic
installers and prefixes, nothing is run. Skipped when PySide6 is not installed."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QCheckBox, QLabel, QPushButton, QRadioButton
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    import inno_writer as iw
    from history_fixtures import make_runs
    from test_qt_window import QtBase
except ImportError:  # python -m unittest tests.test_qt_clipping
    from tests import inno_writer as iw
    from tests.history_fixtures import make_runs
    from tests.test_qt_window import QtBase

from gitfurl import doctor
from gitfurl.qt import window as qw

SIZES = ((1440, 900), (1280, 800), (900, 800))
KINDS = (QLabel, QCheckBox, QRadioButton, QPushButton)


def setUpModule():
    qw.application()


def env_report() -> dict:
    tr = doctor.ToolReport
    return {"platform": "Linux 6.12.0 (x86_64)",
            "wine": tr("wine", "/usr/bin/wine", "wine-10.0", None),
            "bwrap": tr("bwrap", "/usr/bin/bwrap", "bubblewrap 0.11.0", None),
            "umu": tr("umu-run", None, None, "not found on PATH")}


def cut_off(root) -> list[str]:
    """The visible widgets in `root` narrower than their text needs."""
    found = []
    for w in (w for kind in KINDS for w in root.findChildren(kind)):
        if not w.isVisible() or not w.text().strip():
            continue
        wraps = isinstance(w, QLabel) and w.wordWrap()
        need = (w.minimumSizeHint() if wraps else w.sizeHint()).width()
        if w.width() + 1 < need:
            found.append(f"{type(w).__name__} {w.text()[:50]!r}: {w.width()} < {need}")
    return found


class ClippingTests(QtBase):
    def setUp(self):
        super().setUp()
        spec = iw.Spec(tasks=[("desktopicon", 0), ("quicklaunch", 2)])
        self.setup.write_bytes(iw.build(spec)[0])
        for name in ("default", "puzzle-games"):
            (self.data / "gitfurl" / "prefixes" / name / "drive_c").mkdir(parents=True)
        make_runs(self.state / "gitfurl" / "logs", self.data / "gitfurl" / "prefixes")
        self.win.doctor = env_report
        self.win.show()

    def check(self, page: str, what: str):
        for width, height in SIZES:
            with self.subTest(page=page, what=what, size=f"{width}x{height}"):
                self.win.resize(width, height)
                QTest.qWait(50)
                self.assertEqual(cut_off(self.win.pages[page]), [])

    def test_build_page(self):
        self.check("build", "empty")
        self.win.set_installer(str(self.setup))
        self.assertTrue(self.win.choices_box.isVisible())  # 2b: Setup's tasks
        self.assertTrue(self.win.after_box.isVisible())  # 3a
        self.check("build", "installer chosen")
        self.win.resize(*SIZES[0])  # step 4's preview row (left out on a narrow window)
        QTest.qWait(50)
        self.assertTrue(self.win.runview.preview_bar.isVisible())
        self.win.runview.toggle_preview()
        self.assertTrue(self.win.runview.timeline.isVisible())
        self.check("build", "timeline preview open")
        self.win.runview.toggle_preview()
        self.win.toggle_advanced()
        self.assertTrue(self.win.advanced.isVisible())
        self.check("build", "Advanced open")

    def test_other_pages(self):
        for page in ("library", "history", "settings"):
            self.win.show_page(page)
            QTest.qWait(50)
            self.check(page, "shown")

    def larger_text(self):
        """Settings' largest text size (viewprefs.TEXT_SIZES["larger"]), back to normal after."""
        from gitfurl import viewprefs
        from gitfurl.qt import style

        def back():
            style.TEXT_SCALE = 1.0
            qw.apply_stylesheet()

        self.addCleanup(back)
        style.TEXT_SCALE = max(viewprefs.TEXT_SIZES.values())
        qw.apply_stylesheet()

    def check_at(self, page: str, what: str, size: tuple[int, int]):
        with self.subTest(page=page, what=what, size=f"{size[0]}x{size[1]}"):
            self.win.resize(*size)
            QTest.qWait(50)
            self.assertEqual(cut_off(self.win.pages[page]), [])
            # usable: Build it (or the page's own Save) can be reached and is not cut off
            button = {"build": self.win.install, "settings": self.win.settings.save_btn}.get(page)
            if button is not None and button.isVisible():
                self.assertGreaterEqual(button.width() + 1, button.sizeHint().width())

    def test_largest_text_size(self):
        """The largest text size: every page at 1440x900, and the Build page also at the
        900x800 minimum, with Setup's tasks, the timeline preview and Advanced open."""
        from gitfurl.qt import style

        self.larger_text()
        self.win.set_installer(str(self.setup))
        self.win.resize(*SIZES[0])
        QTest.qWait(50)
        body = style.sizes()["body"]
        self.assertGreater(body, 14)  # the larger size is in use
        self.win.summary.ensurePolished()
        self.assertEqual(self.win.summary.font().pixelSize(), body)
        self.check_at("build", "installer chosen", SIZES[0])
        self.check_at("build", "installer chosen", SIZES[2])
        self.win.resize(*SIZES[0])
        QTest.qWait(50)
        self.win.runview.toggle_preview()
        self.check_at("build", "timeline preview open", SIZES[0])
        self.win.runview.toggle_preview()
        self.win.toggle_advanced()
        self.check_at("build", "Advanced open", SIZES[0])
        self.check_at("build", "Advanced open", SIZES[2])
        for page in ("library", "history", "settings"):
            self.win.show_page(page)
            QTest.qWait(50)
            self.check_at(page, "shown", SIZES[0])

    def test_advanced_opens_at_a_readable_height(self):
        """With Advanced open, the page scrolls; the box shows its rows, not a sliver."""
        self.win.set_installer(str(self.setup))
        self.win.resize(1440, 900)
        self.win.toggle_advanced()
        QTest.qWait(50)
        inner = self.win.advanced.widget()
        self.assertGreaterEqual(self.win.advanced.viewport().height(), inner.height() - 1)
        self.assertGreater(self.win.advanced.height(), 300)
