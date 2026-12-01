"""The Qt window's switch and its toolkit-free pieces: they need no PySide6 and no display."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gitfurl import app
from gitfurl.qt import MISSING, art
from gitfurl.qt.model import House, auto_prefix, house_for, slug, stages_for
from gitfurl.qt.style import sizes


class SwitchTests(unittest.TestCase):
    def run_app(self, argv, env=None):
        err = io.StringIO()
        with mock.patch.dict(sys.modules, {"PySide6": None, "PySide6.QtWidgets": None}), \
                mock.patch.dict("os.environ", env or {}), \
                mock.patch("gitfurl.gui.main", side_effect=AssertionError("Tk opened")), \
                contextlib.redirect_stderr(err):
            code = app.main(argv)
        return code, err.getvalue()

    def test_qt_without_pyside6_is_one_line_and_exit_2(self):
        for argv, env in ((["--qt"], {}), ([], {"GITFURL_UI": "qt"}), (["--qt-selftest"], {})):
            code, err = self.run_app(argv, env)
            self.assertEqual(code, 2)
            self.assertEqual(err.strip(), MISSING)
            self.assertEqual(len(err.strip().splitlines()), 1)

    def test_saved_window_choice(self):
        """Settings' "Use the classic window" off: plain gitfurl opens the Qt window; without
        PySide6 it says so in one line and opens the classic one; GITFURL_UI=tk wins."""
        from gitfurl import viewprefs

        with tempfile.TemporaryDirectory() as tmp:
            env = {"XDG_CONFIG_HOME": tmp, "GITFURL_UI": ""}
            path = Path(tmp) / "gitfurl" / "view.json"
            self.assertIsNone(viewprefs.save(viewprefs.ViewPrefs(window="booklet"), path))
            with mock.patch.dict("os.environ", env), \
                    mock.patch("gitfurl.qt.available", return_value=True), \
                    mock.patch("gitfurl.qt.main", return_value=0) as qt:
                self.assertEqual(app.main([]), 0)
            qt.assert_called_once()
            err = io.StringIO()
            with mock.patch.dict("os.environ", env), \
                    mock.patch("gitfurl.qt.available", return_value=False), \
                    mock.patch("gitfurl.gui.main", return_value=0) as tk, \
                    contextlib.redirect_stderr(err):
                self.assertEqual(app.main([]), 0)
            tk.assert_called_once()
            self.assertEqual(len(err.getvalue().strip().splitlines()), 1)
            with mock.patch.dict("os.environ", {**env, "GITFURL_UI": "tk"}), \
                    mock.patch("gitfurl.qt.main", side_effect=AssertionError("Qt opened")), \
                    mock.patch("gitfurl.gui.main", return_value=0) as tk:
                self.assertEqual(app.main([]), 0)
            self.assertEqual(viewprefs.load(path).window, "booklet")
            self.assertIsNone(viewprefs.save(viewprefs.ViewPrefs(), path))
            with mock.patch.dict("os.environ", env), \
                    mock.patch("gitfurl.qt.main", side_effect=AssertionError("Qt opened")), \
                    mock.patch("gitfurl.gui.main", return_value=0) as tk:
                self.assertEqual(app.main([]), 0)  # the default: the classic window

    def test_other_arguments_still_point_to_the_cli(self):
        code, err = self.run_app(["--qt", "x"])
        self.assertEqual(code, 2)
        self.assertIn("gitfurl cli", err)


class ModelTests(unittest.TestCase):
    def test_slug(self):
        self.assertEqual(slug("Example Game: Gold Edition"), "example-game-gold-edition")
        self.assertEqual(slug("***"), "game")
        self.assertLessEqual(len(slug("x" * 99)), 60)

    def test_auto_prefix_counts_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(auto_prefix("Demo", root), "demo")
            (root / "demo").mkdir()
            (root / "demo-2").mkdir()
            self.assertEqual(auto_prefix("Demo", root), "demo-3")

    def test_stages(self):
        self.assertEqual(stages_for("native", False), ["Unpack the archives", "Ready"])
        self.assertEqual(stages_for("native", True, True),
                         ["Create the prefix", "Unpack the archives", "Add the setup's entries",
                          "Ready"])
        self.assertEqual(stages_for("wine", True), ["Create the prefix", "Run Setup", "Ready"])
        self.assertEqual(stages_for("unsupported", True), [])


class HouseTests(unittest.TestCase):
    NATIVE = stages_for("native", True)  # create, unpack, ready
    WINE = stages_for("wine", True)  # create, Setup, ready

    def test_before_a_run_the_outline(self):
        self.assertEqual(house_for([]), House(1, True, faint=True,
                                              label="Pick a setup.exe to start building"))
        self.assertTrue(house_for(self.NATIVE).faint)

    def test_each_stage_lifts_its_piece(self):
        self.assertEqual([house_for(self.NATIVE, i).stage for i in range(2)], [1, 2])
        self.assertEqual([house_for(self.WINE, i).stage for i in range(2)], [1, 2])
        self.assertFalse(house_for(self.NATIVE, 0).plain)
        self.assertEqual(house_for(stages_for("native", False), 0).stage, 2)

    def test_finished_and_failed(self):
        self.assertEqual(house_for(self.WINE, 1, "ok"), House(3, True, label="Built"))
        failed = house_for(self.WINE, 1, "fail")
        self.assertEqual((failed.stage, failed.plain, failed.failed, failed.label),
                         (2, True, True, "Stopped here"))
        self.assertEqual(house_for(self.NATIVE, 0, "fail").stage, 1)

    def test_every_picture_is_there(self):
        for stage in (1, 2, 3):
            for plain in (True, False):
                self.assertTrue(art.svg_data(stage, plain).startswith(b"<svg"))
        self.assertEqual(art.house_file(9).name, "house-3-plain.svg")


class TypeScaleTests(unittest.TestCase):
    def test_body_never_below_14_px_and_scales_with_the_desktop(self):
        self.assertEqual(sizes(10)["body"], 14)
        self.assertEqual((sizes(14)["small"], sizes(14)["heading"], sizes(14)["title"]),
                         (12, 18, 26))
        self.assertGreaterEqual(sizes(14)["numeral"], 44)
        self.assertEqual(sizes(21)["body"], 21)
        self.assertEqual((sizes(14)["mono"], sizes(16)["mono"]), (12, 12))


class BlockIconTests(unittest.TestCase):
    def test_a_block_has_its_knobs_and_the_art_tones(self):
        import xml.etree.ElementTree as ET

        from gitfurl import blockicons, theme

        svg = blockicons.block_svg(theme.WORKSHOP_BLUE, 2, 2, size=24)
        root = ET.fromstring(svg)
        ns = "{http://www.w3.org/2000/svg}"
        self.assertEqual(len(root.findall(f"{ns}ellipse")), 4)  # one lit top per knob
        fills = {e.get("fill") for e in root}
        self.assertEqual(fills, set(blockicons.tones(theme.WORKSHOP_BLUE)))
        self.assertEqual({e.get("stroke") for e in root}, {theme.CHARCOAL})
        self.assertEqual(blockicons.tones(theme.WORKSHOP_BLUE),
                         ("#67B4D2", theme.WORKSHOP_BLUE, "#18769C"))  # as in house-3.svg
        self.assertEqual(len(ET.fromstring(blockicons.block_svg(theme.WORKSHOP_LIME, 2, 1))
                             .findall(f"{ns}ellipse")), 2)

    def test_band_is_a_row_of_knobbed_plates(self):
        import xml.etree.ElementTree as ET

        from gitfurl import blockicons

        root = ET.fromstring(blockicons.band_svg(200))
        ns = "{http://www.w3.org/2000/svg}"
        plates = len(root.findall(f"{ns}rect")) // 2
        self.assertGreaterEqual(plates * 20, 200)
        self.assertEqual(len(root.findall(f"{ns}ellipse")), 2 * plates)


if __name__ == "__main__":
    unittest.main()
