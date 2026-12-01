"""Drives Browse with a disc image inside gitfurl.gui.main() (run by tests/test_media.py under
Xvfb).

`xvfb-run -a python tests/gui_disc_driver.py IMAGE MOUNTPOINT OTHER`: IMAGE is a synthetic
UDF image, MOUNTPOINT a folder holding setup.exe that the faked udisksctl "mounts", OTHER an
ordinary installer. Declining the approval attaches nothing; approving it attaches the disc
and puts its Setup into the installer field; Run with cleanup on is refused and deletes nothing; choosing OTHER detaches the disc; choosing the
disc again and closing the window detaches it too, as does a window that ends without
on_close. A detach that fails is shown with the commands and is tried again on closing.
Only the outside is patched: the approval dialog, the message boxes, the file
dialog and udisksctl/findmnt (tests/test_media.FakeUdisks).
"""
from __future__ import annotations

import sys
from pathlib import Path
from tkinter import filedialog, messagebox

from gui_stop_driver import button
from test_media import FakeUdisks

from gitfurl import gui
from gitfurl.cleanup import DISC_REFUSAL as REFUSAL

answers: list[bool] = []
asked: list[str] = []
errors: list[str] = []


def main() -> int:
    image, mountpoint, other = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    chosen = {"path": str(image)}
    gui.ask_approval = lambda _root, title, summary, full, *_a: (
        asked.append(f"{summary}\n{full}"), answers.pop(0))[1]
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
            assert asked and "read-only" in asked[-1] and "detach" in asked[-1], asked
            assert fake.calls == [], fake.calls
            assert ui["installer_var"].get() == "", ui["installer_var"].get()
            answers.append(True)
            browse._click(None)
            assert fake.mounted, fake.calls
            assert ui["installer_var"].get() == str(mountpoint / "setup.exe")
            # Cleanup never touches a disc: Run refuses before anything runs or is asked.
            ui["cleanup_var"].set("installer")
            calls, n_asked = list(fake.calls), len(asked)
            ui["run_clicked"]()
            assert errors == ["Cleanup not allowed: " + REFUSAL + ". Nothing was run."], errors
            assert fake.calls == calls and fake.mounted and len(asked) == n_asked
            assert (mountpoint / "setup.exe").exists()
            errors.clear()
            ui["cleanup_var"].set("none")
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

        assert gui.main(start="details", driver=driver) == 0
        assert not (fake.mounted or fake.looped), fake.calls
        assert result.get("calls"), "scenario did not finish"

        # A window that ends without on_close (here: the driver destroys it) still detaches.
        result.clear()

        def driver_destroys(root, ui):
            answers.append(True)
            button(root, "Browse...")._click(None)
            assert fake.mounted
            result["calls"] = list(fake.calls)
            root.destroy()

        assert gui.main(start="details", driver=driver_destroys) == 0
        assert not (fake.mounted or fake.looped), fake.calls

        # A detach that fails names the device and the commands, keeps the disc recorded,
        # and closing the window tries again.
        result.clear()

        def driver_detach_fails(root, ui):
            browse = button(root, "Browse...")
            chosen["path"] = str(image)
            answers.append(True)
            browse._click(None)
            assert fake.mounted
            fake.fail["unmount"] = 1
            chosen["path"] = other
            browse._click(None)
            assert len(errors) == 1 and errors[0].startswith("Disc not detached:"), errors
            assert ("'udisksctl unmount -b /dev/loop7', then "
                    "'udisksctl loop-delete -b /dev/loop7'") in errors[0], errors
            assert fake.mounted and fake.looped, fake.calls
            assert ui["installer_var"].get() == other
            errors.clear()
            result["calls"] = list(fake.calls)
            ui["on_close"]()

        assert gui.main(start="details", driver=driver_detach_fails) == 0
        assert result.get("calls"), "scenario did not finish"
        assert not (fake.mounted or fake.looped), fake.calls

        # Quit while running: Setup may still read the disc, so it is not unmounted under it;
        # the device and the commands are shown instead.
        result.clear()
        messagebox.askyesno = lambda *_a, **_k: True

        def driver_quit_busy(root, ui):
            chosen["path"] = str(image)
            answers.append(True)
            button(root, "Browse...")._click(None)
            assert fake.mounted
            calls = list(fake.calls)
            ui["busy"]["on"] = True
            ui["on_close"]()
            assert fake.calls == calls and fake.mounted, fake.calls
            assert len(errors) == 1 and errors[0].startswith("Disc left attached:"), errors
            assert "'udisksctl unmount -b /dev/loop7'" in errors[0], errors
            errors.clear()
            result["calls"] = calls

        assert gui.main(start="details", driver=driver_quit_busy) == 0
        assert result.get("calls"), "scenario did not finish"
        assert fake.mounted and "unmount" not in fake.calls[len(result["calls"]):]
    assert result.get("calls"), "scenario did not finish"
    assert not errors, errors
    print("OK disc")
    return 0


if __name__ == "__main__":
    sys.exit(main())
