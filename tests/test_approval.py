"""The short approval: its summary lines, and (under Xvfb) that the dialog has a fixed size, the
full plan text is in its scrolling box unchanged, and Cancel answers no."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from gitfurl import approval

SRC = Path(__file__).resolve().parent.parent / "src"


def test_native_summary_says_what_runs_and_where():
    text = approval.native_summary("setup.exe", "C:\\Games\\demo", "demo", create=True)
    lines = text.splitlines()
    assert len(lines) == 2
    assert "Setup is not run" in lines[0] and "setup.exe" in lines[0]
    assert "C:\\Games\\demo" in lines[1] and "creates the prefix first" in lines[1]


def test_wine_summary_names_the_runtime_the_mode_and_the_caution():
    text = approval.wine_summary("setup.exe", "proton", "demo", create=False, unattended=True,
                                 scan=True, cleanup=True)
    lines = text.splitlines()
    assert len(lines) == 4
    assert "Proton" in lines[0] and "without its windows" in lines[0]
    assert "created first" not in lines[1]
    assert "ClamAV" in lines[2] and "deleted" in lines[2]
    assert lines[3] == approval.SANDBOX_LINE
    assert "own windows" in approval.wine_summary("s.exe", "wine", "d", True, False)
    assert "with the answers chosen here" in lines[0]  # the Tk window's choices card


def test_wine_summary_without_a_choices_card_names_setups_own_defaults():
    text = approval.wine_summary("s.exe", "wine", "d", True, True, choices=False)
    first = text.splitlines()[0]
    assert "without its windows and takes its own default answers" in first
    assert "chosen here" not in text


DIALOG = r"""
import tkinter as tk
from gitfurl import approval
full = "line one\n  indented\ttab\n\nlast: C:\\Games\\x é\n" + "\n".join(
    f"row {i} " + "x" * 150 for i in range(60))
root = tk.Tk()
d = approval.ApprovalDialog(root, "Unpack this installer?", "short", full, "Unpack")
root.update()
assert d.box.winfo_manager() and d.details.winfo_viewable()  # shown at once, no expander
assert d.details.get("1.0", "end-1c") == full  # byte for byte
assert str(d.details.cget("font")) == "TkFixedFont" and int(d.details.cget("height")) <= 10
assert not any(isinstance(c, tk.Button) and "full plan" in c.cget("text")
               for c in d.top.winfo_children())
assert d.top.resizable() == (False, False)
size = (d.top.winfo_width(), d.top.winfo_height())
assert size == (approval.ApprovalDialog.WIDTH, approval.ApprovalDialog.HEIGHT), size
assert d.details.yview()[1] < 1.0  # the long plan scrolls inside its box
assert d.cancel.winfo_viewable() and d.approve.winfo_viewable()
assert str(d.cancel.cget("default")) == "active"  # Cancel is the default button
assert root.focus_get() in (d.cancel, None) or d.top.focus_get() is d.cancel
d.cancel.invoke()
assert d.result is False
d = approval.ApprovalDialog(root, "t", "s", full)
root.update()
d.top.event_generate("<Return>")
root.update()
assert d.result is False  # Enter answers the default, Cancel
d = approval.ApprovalDialog(root, "t", "s", full)
d.approve.invoke()
assert d.result is True
print("OK")
"""


def test_dialog_shows_the_full_plan_unchanged():
    if shutil.which("xvfb-run") is None:
        pytest.skip("xvfb-run not available")
    pytest.importorskip("tkinter")
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    out = subprocess.run(["xvfb-run", "-a", sys.executable, "-c", DIALOG], env=env,
                         capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and "OK" in out.stdout, out.stderr[-2000:]


def test_option_notes_are_one_short_sentence():
    gui = pytest.importorskip("gitfurl.gui")
    for note in (gui.SCAN_NOTE, gui.MEMORY_NOTE, gui.UNATTENDED_NOTE, gui.DEST_NOTE):
        body = note.removeprefix("On by default. ")
        assert len(body.split()) <= 15, note
        assert body.count(". ") == 0 and body.endswith("."), note
