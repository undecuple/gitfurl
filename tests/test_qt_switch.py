"""The Qt window's switch and its toolkit-free pieces: they need no PySide6 and no display."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gitfurl import app
from gitfurl.qt import MISSING
from gitfurl.qt.model import auto_prefix, slug, stages_for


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
        for argv, env in ((["--qt"], {}), ([], {"GITFURL_UI": "qt"})):
            code, err = self.run_app(argv, env)
            self.assertEqual(code, 2)
            self.assertEqual(err.strip(), MISSING)
            self.assertEqual(len(err.strip().splitlines()), 1)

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


if __name__ == "__main__":
    unittest.main()
