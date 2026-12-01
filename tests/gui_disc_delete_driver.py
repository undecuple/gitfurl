"""Drives "Delete the disc image after a successful install" inside gitfurl.gui.main() (run by
tests/test_discdelete.py under Xvfb).

`xvfb-run -a python tests/gui_disc_delete_driver.py IMAGE MOUNTPOINT OTHER LOG`: IMAGE is a
synthetic UDF image, MOUNTPOINT a folder holding setup.exe that the faked udisksctl "mounts",
OTHER an ordinary installer, LOG a file the fake run names as its log. As in gui_disc_driver.py
only the outside is patched: the approval dialog, the message boxes, the file dialog,
udisksctl/findmnt (tests/test_media.FakeUdisks) and run_tracked (a fake run that returns the
status the scenario sets; no process is started, no Wine is used).

The checkbox is hidden without a disc, shown (off) once a disc is attached, and back to off
and hidden for another installer; it is not shown for an image chosen through a linked folder. A failed run asks nothing and keeps the image (the disc
stays attached). A successful run detaches the disc, then asks; Keep (the default answer)
keeps the image, Delete deletes it. The plan's approval names the image; the result line,
the timeline and the log say what happened.
"""
from __future__ import annotations

import sys
from pathlib import Path
from tkinter import filedialog, messagebox

from gui_stop_driver import button, pump
from test_media import FakeUdisks

from gitfurl import gui, planview
from gitfurl.memlimit import Availability

asked: list[tuple[str, str, str]] = []  # (title, summary, full) of every approval
answers: dict[str, list[bool]] = {}
errors: list[str] = []
run = {"status": 0, "log": None, "count": 0}


def fake_run_tracked(plan, tool, create, track, env=None, run_=None, options=None):
    run["count"] += 1
    return (run["status"], Path(run["log"]), None)


def approve(_root, title, summary, full, *_a):
    asked.append((title, summary, full))
    return answers[title].pop(0)


def main() -> int:
    image, mountpoint, other, log = (Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3],
                                     sys.argv[4])
    run["log"] = log
    chosen = {"path": str(image)}
    gui.run_tracked = fake_run_tracked
    planview.memory_availability = lambda *_a, **_k: Availability(
        True, "test", "/fake/systemd-run", "/fake/systemctl")
    gui.memory_limit_problem = lambda *_a, **_k: None
    gui.ask_approval = approve
    messagebox.showerror = lambda title, msg, **_k: errors.append(f"{title}: {msg}")
    messagebox.showwarning = lambda title, msg, **_k: errors.append(f"{title}: {msg}")
    filedialog.askopenfilename = lambda **_k: chosen["path"]
    result = {}

    with FakeUdisks(image, mountpoint) as fake:
        def attach(root, ui):
            chosen["path"] = str(image)
            answers["Attach the disc image?"] = [True]
            button(root, "Browse...")._click(None)
            root.update()
            assert fake.mounted, fake.calls

        def finished(ui, n):
            return run["count"] >= n and not ui["busy"]["on"] and \
                not ui["pending"].get("disc_hold")

        def driver(root, ui):
            box, var = ui["delete_image_box"], ui["delete_image_var"]
            root.update()
            assert not box.winfo_manager(), "shown without a disc"
            attach(root, ui)
            assert box.winfo_manager() and not var.get(), "not shown, or not off"
            var.set(True)
            # Another installer: back to off, and hidden.
            chosen["path"] = other
            button(root, "Browse...")._click(None)
            root.update()
            assert not var.get() and not box.winfo_manager()
            assert not fake.mounted

            # Chosen through a linked folder: attached, but deleting it is not offered.
            via = image.parent.parent / "via"
            via.symlink_to(image.parent)
            chosen["path"] = str(via / image.name)
            answers["Attach the disc image?"] = [True]
            button(root, "Browse...")._click(None)
            root.update()
            assert fake.mounted and not box.winfo_manager(), "offered for a link"
            chosen["path"] = other
            button(root, "Browse...")._click(None)
            root.update()
            assert not fake.mounted

            # A failed run: nothing is asked, the image is kept and the disc stays attached.
            attach(root, ui)
            assert not var.get()
            var.set(True)
            run["status"] = 1
            answers["Run this installer?"] = [True]
            button(root, "Run installer")._click(None)
            pump(root, lambda: finished(ui, 1), "the failed run")
            title, summary, full = asked[-1]
            assert title == "Run this installer?", asked
            assert "After a successful install: delete disc.iso (" in summary, summary
            assert "this cannot be undone" in full, full
            assert not var.get(), "remembered after the approval"
            assert all(t != "Delete the disc image?" for t, _s, _f in asked), asked
            assert image.exists() and fake.mounted
            assert "Kept disc.iso: the installer exited with status 1" in \
                ui["status_var"].get(), ui["status_var"].get()

            # Success, then Keep (the default): detached first, then asked; kept.
            var.set(True)
            run["status"] = 0
            answers["Run this installer?"] = [True]
            answers["Delete the disc image?"] = [False]
            button(root, "Run installer")._click(None)
            pump(root, lambda: finished(ui, 2), "the run, then Keep")
            title, summary, _full = asked[-1]
            assert title == "Delete the disc image?", asked
            assert summary.startswith("Delete disc.iso (") and \
                summary.endswith("? It cannot be undone."), summary
            assert image.exists() and not (fake.mounted or fake.looped), fake.calls
            assert "Kept disc.iso: you chose to keep it" in ui["status_var"].get()
            assert ui["installer_var"].get() == ""  # the disc is gone from the field

            # Success, then Delete: only the image goes.
            attach(root, ui)
            var.set(True)
            answers["Run this installer?"] = [True]
            answers["Delete the disc image?"] = [True]
            button(root, "Run installer")._click(None)
            pump(root, lambda: finished(ui, 3), "the run, then Delete")
            assert not image.exists()
            assert Path(other).exists() and Path(log).exists() and image.parent.is_dir()
            assert "Deleted disc.iso" in ui["status_var"].get(), ui["status_var"].get()
            tl = ui["timeline"]["tl"]
            assert any(e.what == "Deleted disc.iso" for e in tl.entries()), tl.lines()
            assert "Deleted disc.iso" in Path(log).read_text()
            result["ok"] = True
            ui["on_close"]()

        assert gui.main(start="details", driver=driver) == 0
    assert result.get("ok"), "scenario did not finish"
    assert not errors, errors
    print("OK disc delete")
    return 0


if __name__ == "__main__":
    sys.exit(main())
