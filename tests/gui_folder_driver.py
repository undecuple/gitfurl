"""Drives the window's Install folder row on the Wine/Proton route inside gitfurl.gui.main()
(run by tests/test_wine_dest.py under Xvfb).

`xvfb-run -a python tests/gui_folder_driver.py INSTALLER OTHER`: INSTALLER is a synthetic
Inno Setup installer (tests/inno_writer.py) and OTHER a file that is not one; no archives are
beside them, so the route is Wine/Proton. The row starts at C:\\Games\\<prefix> and the plan
passes no folder to the wizard; a typed or browsed folder becomes /DIR= in the plan and the
approval, with the wizard and unattended; a refused or existing folder stops Run; another
installer resets the row, and a chosen folder for an installer that is not Inno Setup is
refused. Only the outside of the window is patched: mainloop, the message boxes and the
file and folder dialogs. Nothing runs: the approval is declined.
"""
from __future__ import annotations

import sys
from tkinter import filedialog, messagebox

from gui_stop_driver import button, pump, settle, walk

from gitfurl import gui
from gitfurl.prefixes import prefixes_root

messages: list[str] = []
errors: list[str] = []
CHOSEN = "C:\\Spiele\\Mein Ordner"


def row_note(root) -> str:
    """The Install folder row's note as shown."""
    notes = (gui.DEST_NOTE, gui.DEST_NO_BROWSE, gui.DEST_WINE)
    for wd in walk(root):
        try:
            text = wd.cget("text")
        except Exception:  # noqa: BLE001 - not every widget has a text
            continue
        if text in notes:
            return text
    raise AssertionError("no Install folder note")


def main() -> int:
    installer, other = sys.argv[1], sys.argv[2]
    chosen = {"path": installer}
    messagebox.askyesno = lambda title, message="", *_a, **_k: messages.append(message) or False
    gui.ask_approval = lambda _root, _title, _summary, full, *_a: messages.append(full) or False
    messagebox.showerror = lambda title, msg, **_k: errors.append(f"{title}: {msg}")
    filedialog.askopenfilename = lambda **_k: chosen["path"]
    picked = {"path": ""}
    filedialog.askdirectory = lambda **_k: picked["path"]
    result = {}

    def driver(root, ui):
        plan = lambda: ui["plan_box"].get("1.0", "end")  # noqa: E731
        run_off = lambda: ui["run_btn"]._state == "disabled"  # noqa: E731
        panel = ui["choices_panel"]
        root.update()
        ui["memory_var"].set(False)  # the test does not have a systemd user session
        ui["wine_path"]["value"] = "/nonexistent/wine"  # never started: the approval is declined
        button(root, "Browse...")._click(None)
        pump(root, lambda: panel.loaded is not None, "the setup's questions")
        settle(root)
        assert ui["dest_var"].get() == "C:\\Games\\default", ui["dest_var"].get()
        assert "/DIR=" not in plan(), plan()  # the wizard keeps its own default
        assert row_note(root) == gui.DEST_NO_BROWSE  # no prefix yet
        drive_c = prefixes_root() / "default" / "drive_c"
        drive_c.mkdir(parents=True)
        ui["refresh_plan"]()
        settle(root)
        assert row_note(root) == gui.DEST_WINE, row_note(root)
        assert ui["dest_widgets"]["browse"]._state == "normal"

        ui["dest_var"].set(CHOSEN)  # typed; Setup's wizard
        settle(root)
        assert "'/DIR=C:\\Spiele\\Mein Ordner'" in plan(), plan()
        assert "the wizard shows it as its default folder" in plan(), plan()
        assert ("install folder: C:\\Spiele\\Mein Ordner (your answer; Setup's default is "
                "{autopf}\\Test App)") in plan(), plan()
        assert not run_off(), plan()

        panel.silent.invoke()  # unattended: the same folder with Inno's silent switches
        settle(root)
        assert ui["unattended_var"].get()
        assert "/VERYSILENT" in plan() and "'/DIR=C:\\Spiele\\Mein Ordner'" in plan(), plan()
        assert "install folder: C:\\Spiele\\Mein Ordner (the folder you chose;" in plan()

        picked["path"] = str(drive_c / "Apps")  # Browse: the folder it goes in
        (drive_c / "Apps").mkdir()
        ui["browse_dest"]()
        settle(root)
        assert ui["dest_var"].get() == "C:\\Apps\\Mein Ordner", ui["dest_var"].get()
        assert "'/DIR=C:\\Apps\\Mein Ordner'" in plan(), plan()

        ui["dest_var"].set("C:\\windows\\x")  # refused as on the native route
        settle(root)
        assert "Wine's own folder" in plan() and run_off(), plan()
        (drive_c / "Apps" / "Mein Ordner").mkdir()  # an existing folder: Setup would merge
        ui["dest_var"].set("C:\\Apps\\Mein Ordner")
        settle(root)
        assert "The install folder already exists" in plan() and run_off(), plan()
        ui["dest_var"].set("C:\\Apps\\Neu")
        settle(root)
        assert not run_off(), plan()
        ui["run_clicked"]()
        assert messages and "/DIR=C:\\Apps\\Neu" in messages[-1], (messages, errors)
        assert "install folder: C:\\Apps\\Neu (your answer" in messages[-1], messages[-1]

        chosen["path"] = other  # not Inno Setup: the row goes back to the default
        button(root, "Browse...")._click(None)
        pump(root, lambda: ui["dest_var"].get() == "C:\\Games\\default", "the reset")
        settle(root)
        assert "/DIR=" not in plan(), plan()
        ui["dest_var"].set("C:\\Apps\\X")
        settle(root)
        assert "only works with Inno Setup installers" in plan() and run_off(), plan()
        result["ok"] = True
        root.destroy()

    gui.main(start="details", driver=driver)
    assert result.get("ok"), "scenario did not finish"
    assert not errors, errors
    print("OK folder")
    return 0


if __name__ == "__main__":
    sys.exit(main())
