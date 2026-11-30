"""The short approval: its summary lines, and (under Xvfb) that the full plan text is in the
dialog unchanged and Cancel answers no."""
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


DIALOG = r"""
import tkinter as tk
from gitfurl import approval
full = "line one\n  indented\n\nlast: C:\\Games\\x"
root = tk.Tk()
d = approval.ApprovalDialog(root, "Unpack this installer?", "short", full, "Unpack")
root.update()
assert not d.box.winfo_manager()
assert str(d.cancel.cget("default")) == "active"  # Cancel is the default button
d.toggle.invoke(); root.update()
assert d.box.winfo_manager() and d.details.get("1.0", "end-1c") == full
d.cancel.invoke()
assert d.result is False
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
