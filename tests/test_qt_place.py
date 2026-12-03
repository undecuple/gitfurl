"""The booklet window's footer during a native unpack: which archive and method it is on,
beside the rate and time left. Offscreen; a stand-in run and the real unpack of the synthetic
two-archive installer (QtBase); no Wine runs."""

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
    from test_qt_window import QtBase, wait_for
except ImportError:  # python -m unittest tests.test_qt_place
    from tests.test_qt_window import QtBase, wait_for

from gitfurl import route
from gitfurl.extract import ExtractResult
from gitfurl.qt import window as qw


def setUpModule():
    qw.application()


class Held:
    """A native run that reports one place and one sample, then waits for the test."""

    def __init__(self, base):
        self.base = base
        self.go = threading.Event()
        self.started = threading.Event()

    def __call__(self, plan, control, *, on_progress=None, on_place=None, **_kw):
        on_place(route.NativePlace("data1", 1, 2, "srep+lzma"))
        on_progress(512, 2048, 1.0)
        self.started.set()
        assert self.go.wait(30), "the test never let the run end"
        log = self.base / "held.log"
        log.write_text("")
        return route.NativeOutcome(0, None, route.NativeResult(
            0, ExtractResult(plan.extract.dest), log, None, []))


class PlaceTests(QtBase):
    def start(self):
        self.make_prefix()
        self.win.opts.existing_prefix = "p1"
        self.win.set_installer(str(self.setup))
        self.answer = True

    def test_footer_shows_archive_and_method_beside_the_rate(self):
        held = Held(self.base)
        self.start()
        with mock.patch("gitfurl.route.perform_native", held):
            self.win.install_clicked()
            try:
                wait_for(lambda: self.win.rate.text().startswith("native unpack: ")
                         or self.win.run is None)
                self.assertEqual(self.win.place_line.text(),
                                 "data1 · archive 1 of 2 · srep + lzma")
                self.assertTrue(self.win.rate.text().startswith("native unpack: "),
                                self.win.rate.text())
                self.assertTrue(self.win.place_line.isVisibleTo(self.win))
            finally:
                held.go.set()
                wait_for(lambda: self.win.run is None)

    def test_archive_and_method_updates_without_byte_samples(self):
        ready = threading.Event()
        release = threading.Event()

        def work(plan, control, *, on_place, **_kw):
            on_place(route.NativePlace("data1", 1, 2, "lzma"))
            on_place(route.NativePlace("data2", 2, 2, "rep+lzma"))
            on_place(route.NativePlace("data2", 2, 2, "storing"))
            ready.set()
            assert release.wait(5)
            return held(plan, control, on_place=lambda _p: None, on_progress=lambda *_p: None)

        held = Held(self.base)
        held.go.set()
        seen = []
        sample = self.win._sample

        def observe(event):
            sample(event)
            seen.append(self.win.place_line.text())

        self.win._sample = observe
        self.start()
        with mock.patch("gitfurl.route.perform_native", work):
            self.win.install_clicked()
            worker = self.win.run["worker"]
            try:
                wait_for(ready.is_set)
                qw.QApplication.processEvents()
                self.assertEqual(seen, ["data1 · archive 1 of 2 · lzma",
                                        "data2 · archive 2 of 2 · rep + lzma",
                                        "data2 · archive 2 of 2 · storing"])
                self.assertIn(seen[-1], self.win.bar.words)
            finally:
                release.set()
                wait_for(lambda: self.win.run is None)
        self.assertIsNone(worker.fn)

    def test_long_archive_name_does_not_widen_footer(self):
        self.start()
        held = Held(self.base)
        with mock.patch("gitfurl.route.perform_native", held):
            self.win.install_clicked()
            try:
                wait_for(held.started.is_set)
                qw.QApplication.processEvents()
                width = self.win.footer.minimumSizeHint().width()
                long = "W" * 80
                place = route.NativePlace(long, 1, 2, "srep+lzma")
                self.win._sample(place)
                self.assertLess(self.win.footer.minimumSizeHint().width(), width + 360)
                self.assertIn("…", self.win.place_line.text())
                self.assertIn(long, self.win.place_line.toolTip())
            finally:
                held.go.set()
                wait_for(lambda: self.win.run is None)

    def test_real_unpack_of_two_archives(self):
        self.start()
        seen, samples = [], []
        orig = self.win._sample

        def sample(smp):
            orig(smp)
            if isinstance(smp, route.NativePlace):
                seen.append(self.win.place_line.text())
            if isinstance(smp, qw.core.NativeSample):
                samples.append(smp)

        self.win._sample = sample  # _begin connects the worker's samples to this
        real = route.perform_native
        with mock.patch("gitfurl.route.perform_native",
                        lambda *a, **kw: real(*a, **{**kw, "progress_interval": float("inf")})):
            self.win.install_clicked()
            wait_for(lambda: self.win.run is None)
        self.assertEqual(self.win.last["what"].tone, "ok", self.win.last["what"].outcome)
        self.assertEqual(samples, [])
        self.assertIn("NAME-01 · archive 1 of 2 · lzma", seen)
        self.assertIn("NAME-02 · archive 2 of 2 · rep + exe + delta + lzma", seen)

    def test_a_new_run_starts_with_an_empty_line(self):
        self.win.place_line.setText("old")
        held = Held(self.base)
        allow_place = threading.Event()
        self.start()

        def work(*args, **kwargs):
            assert allow_place.wait(5)
            return held(*args, **kwargs)

        held.go.set()
        with mock.patch("gitfurl.route.perform_native", work):
            self.win.install_clicked()
            try:
                self.assertEqual(self.win.place_line.text(), "")
            finally:
                allow_place.set()
                wait_for(lambda: self.win.run is None)


if __name__ == "__main__":
    unittest.main()
