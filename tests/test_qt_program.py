"""The booklet (Qt) window's Library: Program… (qt.programdialog) chooses the program for a
prefix and copies its start command. Offscreen (or under xvfb-run -a); a synthetic prefix in a
temporary folder and a stand-in clipboard; nothing is started. The stylesheet is not applied
again (see test_qt_parity_gaps.GapBase). Skipped when PySide6 is not installed."""

import json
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
except ImportError:  # python -m unittest tests.test_qt_program
    from tests.test_qt_parity import ParityBase

from gitfurl import prefixrecord as pr
from gitfurl.prefixes import MENU_BUILDER_OFF
from gitfurl.qt import window as qw


def setUpModule():
    qw.application()


class FakeClipboard:
    def __init__(self):
        self.text = None

    def setText(self, text):  # noqa: N802 - Qt's name
        self.text = text


class ProgramTests(ParityBase):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(qw, "apply_stylesheet")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.make_prefix()
        for rel, size in (("Games/G/Game.exe", 500), ("Games/G/unins000.exe", 900),
                          ("Tools/Editor.exe", 100)):
            f = self.prefix / "drive_c" / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"\0" * size)
        self.clip = FakeClipboard()
        self.shown = []
        self.win.show_page("library")
        self.lib = self.win.library
        self.lib.show_dialog = self.shown.append  # not exec(): the test drives it
        self.lib.program_args = {"clipboard": lambda: self.clip}

    def fake_wine(self, mode=0o700):
        """A stand-in wine file (never run): a start command needs it there and executable."""
        tool = self.base / "bin" / "wine"
        tool.parent.mkdir(parents=True, exist_ok=True)
        tool.write_text("#!/bin/sh\nexit 99\n")
        tool.chmod(mode)
        return str(tool)

    def open(self):
        self.lib.reload()
        self.lib.cards["p1"].buttons["program"].click()
        dialog = self.shown[-1]
        self.addCleanup(dialog.reject)
        return dialog

    def test_card_says_runtime_not_recorded(self):
        self.lib.reload()
        card = self.lib.cards["p1"]
        self.assertEqual(card.buttons["program"].text(), "Program…")
        self.assertEqual(card.detail.text(), f"{pr.NOT_RECORDED} · {pr.NO_PROGRAM}")

    def test_nothing_is_preselected_and_save_needs_a_pick(self):
        dialog = self.open()
        self.assertEqual(dialog.list.count(), 3)
        self.assertEqual(dialog.list.selectedItems(), [])
        self.assertIn("Suggestion (a guess from names and sizes, not chosen): "
                      "C:\\Games\\G\\Game.exe", dialog.lead.text())
        self.assertFalse(dialog.save_btn.isEnabled())
        self.assertFalse(dialog.copy_btn.isEnabled())
        dialog.save()  # without a pick: nothing saved
        self.assertIsNone(pr.load("p1").program)
        self.assertIn(pr.NOT_RECORDED, dialog.runtime.text())

    def test_pick_save_and_copy(self):
        wine = self.fake_wine()
        pr.record_runtime("p1", wine, "prefix creation")
        dialog = self.open()
        row = next(i for i in range(dialog.list.count())
                   if dialog.list.item(i).text().startswith("C:\\Tools\\Editor.exe"))
        dialog.list.item(row).setSelected(True)
        self.assertTrue(dialog.save_btn.isEnabled())
        dialog.save_btn.click()
        self.assertEqual(pr.load("p1").program.path, "Tools/Editor.exe")
        self.assertIn("Chosen: C:\\Tools\\Editor.exe", dialog.lead.text())
        self.assertTrue(dialog.copy_btn.isEnabled())
        with mock.patch("subprocess.run") as run, mock.patch("subprocess.Popen") as popen:
            dialog.copy_btn.click()
        run.assert_not_called()
        popen.assert_not_called()
        self.assertEqual(self.clip.text, f"WINEPREFIX={self.prefix} "
                                         f"WINEDLLOVERRIDES={MENU_BUILDER_OFF} {wine} "
                                         "'C:\\Tools\\Editor.exe'")
        self.assertTrue(dialog.status.text().startswith("Copied. Nothing was started"))
        dialog.finished.emit(0)
        self.assertEqual(self.lib.cards["p1"].detail.text(),
                         "runtime: Wine · program: C:\\Tools\\Editor.exe")

    def test_without_a_runtime_copy_is_off(self):
        dialog = self.open()
        dialog.list.item(0).setSelected(True)
        dialog.save_btn.click()
        self.assertIsNotNone(pr.load("p1").program)
        self.assertFalse(dialog.copy_btn.isEnabled())
        self.assertIsNone(dialog.copy())
        self.assertIsNone(self.clip.text)
        self.assertIn("Nothing copied", dialog.status.text())

    def test_a_bad_recorded_tool_turns_copy_off(self):
        pr.record_runtime("p1", self.fake_wine(), "prefix creation")
        pr.choose_program("p1", "Tools/Editor.exe")
        path = pr.record_path("p1")
        raw = json.loads(path.read_text())
        raw["runtime"]["tool"] = "bin/wine"
        path.write_text(json.dumps(raw))
        dialog = self.open()
        self.assertTrue(dialog.runtime.text().startswith(pr.UNUSABLE), dialog.runtime.text())
        self.assertFalse(dialog.copy_btn.isEnabled())
        self.assertIsNone(dialog.copy())
        self.assertIsNone(self.clip.text)
        self.assertIn(pr.UNUSABLE, dialog.status.text())
        self.assertTrue(self.lib.cards["p1"].detail.text().startswith(pr.UNUSABLE))

    def test_a_non_executable_wine_turns_copy_off(self):
        wine = self.fake_wine(mode=0o600)
        pr.record_runtime("p1", wine, "prefix creation")
        pr.choose_program("p1", "Tools/Editor.exe")
        dialog = self.open()
        self.assertIn(f"{wine} is not there or not executable", dialog.runtime.text())
        self.assertFalse(dialog.copy_btn.isEnabled())
        self.assertIn("(not found)", self.lib.cards["p1"].detail.text())

    def test_the_list_stops_after_the_time_cap_and_says_so(self):
        ticks = iter(range(100))
        self.lib.program_args["listing"] = {"max_seconds": 1.5, "clock": lambda: next(ticks)}
        dialog = self.open()
        self.assertFalse(dialog.more.isHidden())
        self.assertIn("or 1.5 seconds", dialog.more.text())
        self.assertLess(dialog.list.count(), 3)

    def test_an_older_proton_prefix_from_the_log_says_not_available(self):
        from gitfurl.runner import logs_root

        logs = logs_root()
        logs.mkdir(parents=True, exist_ok=True)
        (logs / "p1-20261101-100000.log").write_text(
            f"command: /usr/bin/umu-run /in/setup.exe\nprefix: {self.prefix}\n---\n")
        dialog = self.open()
        self.assertEqual(dialog.lead.text(), f"Choosing a program is {pr.PROTON_NOT_YET}.")
        self.assertFalse(dialog.copy_btn.isEnabled())

    def test_a_cut_short_list_says_so(self):
        self.lib.program_args["listing"] = {"limit": 2}
        dialog = self.open()
        self.assertEqual(dialog.list.count(), 2)
        self.assertFalse(dialog.more.isHidden())
        self.assertIn("Only the first 2 .exe files", dialog.more.text())
        self.lib.program_args.pop("listing")
        dialog = self.open()
        self.assertTrue(dialog.more.isHidden())

    def test_proton_prefix_says_not_available(self):
        pr.record_runtime("p1", "/x/umu-run", "Setup run", proton_path="/x/proton")
        dialog = self.open()
        self.assertEqual(dialog.lead.text(), f"Choosing a program is {pr.PROTON_NOT_YET}.")
        self.assertFalse(dialog.save_btn.isEnabled())
        self.assertFalse(dialog.copy_btn.isEnabled())
        self.assertTrue(dialog.list.isHidden())


if __name__ == "__main__":
    unittest.main()
