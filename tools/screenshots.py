"""Screenshots of the classic (Tk) window, with synthetic data only. The documentation now
uses the booklet window's pictures (tools/screenshots_qt.py); this one is kept for the classic
window.

    tools/screenshots.py OUTDIR

It must run on a virtual display in an empty demo home folder, for example:

    bwrap --dev-bind / / --tmpfs /home --bind EMPTY_DIR /home/demo \\
          --ro-bind CHECKOUT /opt/gitfurl --unshare-uts --hostname demo \\
          --setenv HOME /home/demo --chdir /home/demo \\
          xvfb-run -a -s "-screen 0 1300x1600x24" \\
          env PYTHONPATH=/opt/gitfurl/src:/opt/gitfurl/tests \\
          python3 /opt/gitfurl/tools/screenshots.py /home/demo/shots

ImageMagick's `import` must be on PATH, and Tk must draw with Xft for the bundled fonts.
The script refuses a HOME that is not empty. It then makes three empty example prefixes
(a folder with an empty drive_c each) and, in ~/Downloads, a synthetic Inno Setup installer built by tests/inno_writer.py with a FreeArc
archive from tests/farc_writer.py beside it. No installer, Wine or other program is run.

What the script sets by hand (say so in the captions):
- the tool checks: the Wine, bubblewrap and platform lines in Settings, and umu-run missing;
- the memory-limit check: reported as available;
- the run: the window's own native unpack of the synthetic archive runs into the "default"
  prefix, but it is held at the start of its second data block while the "run in progress"
  picture is taken, and its progress line is updated after every file instead of every few
  seconds.

Shots: library.png, plan.png, approval.png, run.png, result.png, settings.png.
"""
from __future__ import annotations

import os
import random
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "src"), str(HERE.parent / "tests")]

import inno_writer as iw  # noqa: E402
from farc_writer import F, make_archive  # noqa: E402

from gitfurl import activity, approval, doctor, gui, memlimit, route  # noqa: E402

PREFIXES = ("default", "puzzle-games", "tools")
SIZE = "1300x860"
TALL = 1580  # the plan picture: from the installer field down to the plan

def demo_home() -> Path:
    home = Path(os.environ["HOME"])
    if any(home.iterdir()):
        raise SystemExit(f"refused: {home} is not empty; use an empty demo home folder")
    data = home / ".local" / "share"
    for name in PREFIXES:
        (data / "gitfurl" / "prefixes" / name / "drive_c").mkdir(parents=True)
    src = home / "Downloads" / "Demo game"
    src.mkdir(parents=True)
    spec = iw.Spec(app_name="Demo Game", default_dir="{autopf}\\Demo Game",
                   tasks=[("desktopicon", 0), ("quicklaunch", 2)])
    data_bytes, _facts = iw.build(spec)
    (src / "setup.exe").write_bytes(data_bytes)
    noise = random.Random(1).randbytes  # synthetic bytes that do not compress
    game, level = b"MZ" + noise(900_000), noise(500_000)
    blocks = [("lzma:1mb", [F("bin", is_dir=True), F("Game.exe", game, dirnum=1),
                            F("readme.txt", b"A synthetic demo file.\n" * 400)]),
              ("lzma:1mb", [F("data", is_dir=True), F("level1.dat", level, dirnum=2),
                            F("level2.dat", level[::-1], dirnum=2)])]
    (src / "Demo-01.bin").write_bytes(make_archive(blocks, ("", "bin", "data")))
    return src / "setup.exe"


def tools_report() -> dict:
    tr = doctor.ToolReport
    return {
        "resources": "8 CPU threads, 12.0 GB memory available",
        "platform": "Linux 6.12.0 (x86_64)",
        "wine": tr("wine", "/usr/bin/wine", "wine-10.0", None),
        "bwrap": tr("bwrap", "/usr/bin/bwrap", "bubblewrap 0.11.0", None),
        "umu": tr("umu-run", None, None, "not found on PATH"),
        "innoextract": tr("innoextract", None, None, "not found on PATH"),
        "clamscan": tr("clamscan", None, None, "not found on PATH"),
        "tkinter": tr("tkinter", None, "available (importable)", None),
        "memory_limit": "available (set by the screenshot script)",
        "native": doctor.native_decoders(),
    }


def walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from walk(child)


def button(root, text):
    for wd in walk(root):
        if getattr(wd, "text", None) == text and hasattr(wd, "_click"):
            return wd
    raise AssertionError(f"no button {text!r}")


def settle(root, rounds=40):
    import time

    for _ in range(rounds):
        root.update()
        time.sleep(0.01)


def pump(root, until, what, seconds=20.0):
    import time

    end = time.monotonic() + seconds
    while not until():
        if time.monotonic() > end:
            raise AssertionError(f"timed out waiting for {what}")
        root.update()
        time.sleep(0.01)


def fit(root, height: int = 0) -> None:
    """The whole window (menu bar included) at SIZE, in the top left corner of the screen."""
    width, normal = (int(n) for n in SIZE.split("x"))
    height = height or normal
    root.geometry(f"{width}x{height - 30}+0+0")
    settle(root)
    root.geometry(f"{width}x{height - root.winfo_rooty()}+0+0")  # rooty: the menu bar
    settle(root)


def scroll_to(root, ui, heading: str, above: int = 0) -> None:
    """Scroll the details page so that the heading (or a y offset above it) is at the top."""
    inner, canvas = ui["inners"]["details"], ui["canvases"]["details"]
    settle(root)
    label = next(wd for wd in walk(inner) if isinstance(wd, tk.Label)
                 and str(wd.cget("text")).startswith(heading))
    y = label.winfo_rooty() - inner.winfo_rooty() - above
    canvas.yview_moveto(max(0, y) / max(1, inner.winfo_height()))


def shoot(root, path: Path, window=None) -> None:
    """The main window with its menu bar, or only `window` (a dialog), from the screen."""
    settle(root)
    if window is None:
        box = f"{root.winfo_width()}x{root.winfo_rooty() + root.winfo_height()}+0+0"
    else:
        box = (f"{window.winfo_width()}x{window.winfo_height()}"
               f"+{window.winfo_rootx()}+{window.winfo_rooty()}")
    subprocess.run(["import", "-window", "root", "-crop", box, "+repage", str(path)],
                   check=True)
    print("wrote", path.name)


def main() -> int:
    out = Path(sys.argv[1])
    installer = demo_home()
    out.mkdir(parents=True, exist_ok=True)
    gui.run_doctor = tools_report
    real_which = gui.shutil.which
    fake_paths = {"wine": "/usr/bin/wine", "bwrap": "/usr/bin/bwrap", "umu-run": None}
    gui.shutil.which = lambda tool, *a, **k: (fake_paths[tool] if tool in fake_paths
                                              else real_which(tool, *a, **k))
    ok = memlimit.Availability(True, "", "systemd-run")
    gui.memory_availability = lambda *_a, **_k: ok
    filedialog.askopenfilename = lambda **_k: str(installer)
    errors: list[str] = []
    messagebox.showerror = lambda title, msg, **_k: errors.append(f"{title}: {msg}")

    hold, held = threading.Event(), threading.Event()
    blocks_seen: list[int] = []
    begin_block = activity.Activity.begin_block

    def held_block(record, *args, **kwargs):
        begin_block(record, *args, **kwargs)
        blocks_seen.append(1)
        if len(blocks_seen) == 2:  # the first block's files are written: hold the second
            held.set()
            hold.wait(60)

    activity.Activity.begin_block = held_block
    real_perform = route.perform_native  # progress after every file, not every few seconds
    route.perform_native = lambda *a, **kw: real_perform(*a, **{**kw, "progress_interval": 0})

    def approve(root, title, summary, full, label="Approve"):
        dialog = approval.ApprovalDialog(root, title, summary, full, label)
        x = root.winfo_rootx() + (root.winfo_width() - dialog.WIDTH) // 2
        y = root.winfo_rooty() + (root.winfo_height() - dialog.HEIGHT) // 3
        dialog.top.geometry(f"+{x}+{y}")
        dialog.top.after(600, lambda: (shoot(root, out / "approval.png", dialog.top),
                                       dialog._close(True)))
        return dialog.show()

    gui.ask_approval = approve
    result = {}

    def driver(root, ui):
        fit(root)
        ui["show"]("library")
        shoot(root, out / "library.png")
        ui["show"]("settings")
        shoot(root, out / "settings.png")
        ui["prefix_var"].set("default")
        ui["show"]("details")
        button(root, "Browse...")._click(None)
        pump(root, lambda: ui["choices_panel"].loaded is not None, "the setup's questions")
        settle(root, 80)
        fit(root, TALL)
        scroll_to(root, ui, "INSTALLER", 8)
        shoot(root, out / "plan.png")
        fit(root)
        ui["run_clicked"]()
        pump(root, held.is_set, "the unpack's second block", 60)
        pump(root, lambda: "%" in ui["progress_var"].get(), "a progress sample")
        settle(root, 120)
        scroll_to(root, ui, "PROGRESS", 8)
        shoot(root, out / "run.png")
        hold.set()
        pump(root, lambda: ui["what"]["summary"] is not None, "the result", 60)
        settle(root, 80)
        ui["canvases"]["details"].yview_moveto(0)
        shoot(root, out / "result.png")
        result["ok"] = True
        root.destroy()

    gui.main(start="library", driver=driver)
    if errors:
        print("errors:", errors, file=sys.stderr)
    return 0 if result.get("ok") and not errors else 1


if __name__ == "__main__":
    sys.exit(main())
