"""Drives Browse with a disc image inside gitfurl.gui.main() (run by tests/test_media.py under
Xvfb).

`xvfb-run -a python tests/gui_disc_driver.py IMAGE MOUNTPOINT OTHER`: IMAGE is a synthetic
UDF image, MOUNTPOINT a folder holding setup.exe that the faked udisksctl "mounts", OTHER an
ordinary installer. Declining the approval attaches nothing; approving it attaches the disc
and puts its Setup into the installer field; choosing OTHER detaches the disc; choosing the
disc again and closing the window detaches it too. Only the outside is patched: the message
boxes, the file dialog and udisksctl/findmnt (tests/test_media.FakeUdisks).
"""
from __future__ import annotations

import sys
from pathlib import Path
from tkinter import filedialog, messagebox

from gui_stop_driver import button
from test_media import FakeUdisks

from gitfurl import gui

answers: list[bool] = []
asked: list[str] = []
errors: list[str] = []


def main() -> int:
    image, mountpoint, other = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    chosen = {"path": str(image)}
    messagebox.askokcancel = lambda title, message="", **_k: (asked.append(message),
                                                              answers.pop(0))[1]
    messagebox.showerror = lambda title, msg, **_k: errors.append(f"{title}: {msg}")
    messagebox.showwarning = lambda title, msg, **_k: errors.append(f"{title}: {msg}")
    filedialog.askopenfilename = lambda **_k: chosen["path"]
    result = {}

    with FakeUdisks(image, mountpoint) as fake:
        def driver(root, ui):
            browse = button(root, "Browse...")
            root.update()
            answers.append(False)
            browse._click(None)
            assert asked and "read-only" in asked[-1], asked
            assert fake.calls == [], fake.calls
            assert ui["installer_var"].get() == "", ui["installer_var"].get()
            answers.append(True)
            browse._click(None)
            assert fake.mounted, fake.calls
            assert ui["installer_var"].get() == str(mountpoint / "setup.exe")
            chosen["path"] = other
            browse._click(None)
            assert not (fake.mounted or fake.looped), fake.calls
            assert ui["installer_var"].get() == other
            chosen["path"] = str(image)
            answers.append(True)
            browse._click(None)
            assert fake.mounted
            result["calls"] = list(fake.calls)
            ui["on_close"]()

        gui.main(start="details", driver=driver)
        assert not (fake.mounted or fake.looped), fake.calls
    assert result.get("calls"), "scenario did not finish"
    assert not errors, errors
    print("OK disc")
    return 0


if __name__ == "__main__":
    sys.exit(main())
