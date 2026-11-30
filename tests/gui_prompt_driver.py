"""Drives the window's "Setup asks" dialog inside gitfurl.gui.main() (run by
tests/test_gui_prompt_xvfb.py).

Run under a virtual display: `xvfb-run -a python tests/gui_prompt_driver.py SCENARIO INSTALLER`.
Only the outside of the window is patched, as in gui_stop_driver.py: tkinter's mainloop, the
message boxes, the file dialog and `run_tracked`. The fake run_tracked plays the part of the
message box watcher: on the run's thread it calls the hook the window passed in
(options.on_prompt) with a synthetic box, as gitfurl.setupprompt.PromptWatcher does, and
records what the hook returns. The hook, the update queue, poll() and the dialog are the
real ones. No process is started, no Wine is used.
"""
from __future__ import annotations

import sys
import threading
import tkinter
from pathlib import Path
from tkinter import filedialog, messagebox

from gui_stop_driver import ask, answers, button, errors, pump, walk

from gitfurl import gui, planview
from gitfurl.memlimit import Availability
from gitfurl.setupprompt import Prompt

released = threading.Event()
hook_results: list = []
prompts: list = []
hooks: list = []


def fake_run_tracked(plan, tool, create, track, env=None, run=None, options=None):
    hooks.append(options.on_prompt)
    for kind, buttons, text in (("Yes/No/Cancel", ("Yes", "No", "Cancel"),
                                 "Install the extra part?\nIt needs 2 GB."),
                                ("OK", ("OK",), "Setup has finished.")):
        p = Prompt(100, kind, buttons, text)
        prompts.append(p)
        hook_results.append(options.on_prompt(p))
    released.wait(30)
    return (0, Path("fake.log"), None)


def dialogs_open(root):
    return [wd for wd in walk(root) if isinstance(wd, tkinter.Toplevel)
            and wd.winfo_exists() and wd.title() == "Setup asks"]


def texts(win):
    return "\n".join(str(wd.cget("text")) for wd in walk(win) if isinstance(wd, tkinter.Label))


def scenario(root, name):
    answers["Run this installer?"] = True
    button(root, "Run installer")._click(None)
    pump(root, lambda: dialogs_open(root), "the first dialog")
    assert isinstance(hooks[0], gui.TkPromptBridge), hooks
    win = dialogs_open(root)[0]
    root.update()
    assert win.resizable() in ((0, 0), (False, False)), win.resizable()
    shown = texts(win)
    assert "Setup asks:" in shown and "Install the extra part?\nIt needs 2 GB." in shown, shown
    assert sorted(win.buttons) == ["Cancel", "No", "Yes"], win.buttons
    assert "Setup asks: Install the extra part? It needs 2 GB." in "\n".join(
        str(root.getvar(str(wd.cget("textvariable")))) for wd in walk(root)
        if isinstance(wd, tkinter.Label) and str(wd.cget("textvariable")))
    if name == "answer":
        win.buttons["No"]._click(None)  # the user presses No
        pump(root, lambda: len(hook_results) == 1, "the hook's answer")
        assert hook_results == ["No"], hook_results
        assert not win.winfo_exists()
        pump(root, lambda: dialogs_open(root), "the second dialog")
        second = dialogs_open(root)[0]
        prompts[1].gone.set()  # answered in Setup's own window meanwhile
        pump(root, lambda: len(hook_results) == 2, "the second hook's end")
        assert hook_results[1] is None, hook_results
        pump(root, lambda: not second.winfo_exists(), "the second dialog to close")
    elif name == "close":
        root.tk.call(win.protocol("WM_DELETE_WINDOW"))  # the window manager's close
        pump(root, lambda: len(hook_results) == 1, "the hook's end")
        assert hook_results == [None], hook_results
        pump(root, lambda: dialogs_open(root), "the second dialog")
        dialogs_open(root)[0].buttons["OK"]._click(None)
        pump(root, lambda: len(hook_results) == 2, "the second answer")
        assert hook_results[1] == "OK", hook_results
    else:
        raise AssertionError(f"unknown scenario {name}")
    released.set()
    pump(root, lambda: "Installer exited with status 0" in "\n".join(
        str(root.getvar(str(wd.cget("textvariable")))) for wd in walk(root)
        if isinstance(wd, tkinter.Label) and str(wd.cget("textvariable"))), "the result")
    assert not errors, errors


def main() -> int:
    name, installer = sys.argv[1], sys.argv[2]
    gui.run_tracked = fake_run_tracked
    planview.memory_availability = lambda *_a, **_k: Availability(
        True, "test", "/fake/systemd-run", "/fake/systemctl")
    gui.memory_limit_problem = lambda *_a, **_k: None
    messagebox.askyesno = ask
    gui.ask_approval = lambda _root, title, _summary, full, *_a: ask(title, full)
    messagebox.showerror = lambda title, msg, **_k: errors.append(f"{title}: {msg}")
    filedialog.askopenfilename = lambda **_k: installer
    result = {}

    def fake_mainloop(self, n=0):
        try:
            self.update()
            button(self, "Browse...")._click(None)
            self.update()
            scenario(self, name)
            result["ok"] = True
        finally:
            self.destroy()

    tkinter.Tk.mainloop = fake_mainloop
    gui.main(start="details")
    assert result.get("ok"), "scenario did not finish"
    print("OK", name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
