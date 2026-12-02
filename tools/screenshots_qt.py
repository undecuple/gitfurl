"""Retake the documentation screenshots from the booklet (Qt) window, with synthetic data only.

    tools/screenshots_qt.py OUTDIR

It must run in an empty demo home folder, on a virtual display or offscreen, for example
(inside `nix develop .#qt`, with xvfb-run on PATH):

    bwrap --dev-bind / / --tmpfs /home --bind EMPTY_DIR /home/demo \\
          --ro-bind CHECKOUT /home/checkout --bind OUTDIR /home/shots \\
          --unshare-uts --hostname demo --setenv HOME /home/demo --chdir /home/demo \\
          xvfb-run -a -s "-screen 0 1600x1800x24" \\
          env QT_QPA_PLATFORM=xcb PYTHONPATH=/home/checkout/src:/home/checkout/tests \\
          python3 /home/checkout/tools/screenshots_qt.py /home/shots

Then make the pictures smaller (lossy, at most 256 colours, then lossless):

    pngquant --quality 80-100 --speed 1 --strip --force --ext .png OUTDIR/*.png
    oxipng -o max --strip safe OUTDIR/*.png

The script refuses a HOME that is not empty. It then makes three empty example prefixes (a
folder with an empty drive_c each) and, in ~/Downloads, a synthetic Inno Setup installer built
by tests/inno_writer.py with a FreeArc archive from tests/farc_writer.py beside it. Each
picture is the window's own drawing (QWidget.grab()), not the screen. No installer, Wine or
other program is run.

What the script sets by hand (say so in the captions):
- the tool checks: Wine and bubblewrap found (with made-up versions in Settings), umu-run
  missing, and the platform line;
- the memory-limit check: reported as available;
- the prefix: the build goes into the existing example prefix "default";
- the run: the window's own native unpack of the synthetic archive runs, but it is held at the
  start of its second data block while the "run in progress" picture is taken, and its
  progress line is updated after every file instead of every few seconds.

Shots: build.png (the README's picture), plan.png, approval.png, run.png, result.png,
settings.png.
"""
from __future__ import annotations

import os
import random
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "src"), str(HERE.parent / "tests")]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import inno_writer as iw  # noqa: E402
from farc_writer import F, make_archive  # noqa: E402

PREFIXES = ("default", "puzzle-games", "tools")
SIZE = (1440, 900)  # the window's own default size
TALL = 1700  # at most this tall: the plan and Settings pictures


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
    from gitfurl import doctor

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


def which(tool, *_a, **_k):
    """Wine and bubblewrap found, umu-run and everything else missing (set by hand)."""
    return {"wine": "/usr/bin/wine", "bwrap": "/usr/bin/bwrap"}.get(tool)


def main() -> int:
    out = Path(sys.argv[1])
    installer = demo_home()
    out.mkdir(parents=True, exist_ok=True)

    from PySide6.QtTest import QTest

    from gitfurl import activity, memlimit, planview, route
    from gitfurl.qt import window as qw

    def wait(cond, what, seconds=60.0):
        end = time.monotonic() + seconds
        while not cond():
            if time.monotonic() > end:
                raise AssertionError(f"timed out waiting for {what}")
            QTest.qWait(20)

    def shoot(widget, name):
        QTest.qWait(300)
        path = out / name
        if not widget.grab().save(str(path)):
            raise AssertionError(f"could not write {path}")
        print("wrote", name)

    ok = memlimit.Availability(True, "", "systemd-run")
    planview.memory_availability = lambda *_a, **_k: ok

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

    app = qw.application()
    win = qw.BookletWindow(which=which)
    win.doctor = tools_report
    errors: list[str] = []

    def approve(dialog):
        dialog.show()
        shoot(dialog, "approval.png")
        dialog.close()
        return True

    def notice(title, lead, text=""):
        errors.append(f"{title}: {lead} {text}")

    win.confirm = approve
    win.notice = notice
    win.opts.existing_prefix = "default"
    win.resize(*SIZE)
    win.show()
    app.processEvents()
    QTest.qWait(200)

    def whole(scroll, name, tall=TALL):
        """The window as tall as the page in `scroll` (at most `tall`), from the top."""
        QTest.qWait(300)
        extra = win.height() - scroll.viewport().height()
        win.resize(SIZE[0], min(tall, scroll.widget().sizeHint().height() + extra))
        QTest.qWait(300)
        scroll.verticalScrollBar().setValue(0)
        shoot(win, name)
        win.resize(*SIZE)
        QTest.qWait(200)

    win.show_page("settings")
    wait(lambda: win.env_report is not None, "the tool checks")
    whole(win.settings.widget, "settings.png", 1450)  # down to Save and its note

    win.show_page("build")
    win.set_installer(str(installer))
    QTest.qWait(300)
    win.scroll_area.verticalScrollBar().setValue(0)
    shoot(win, "build.png")
    win.toggle_advanced()  # the plan picture shows Advanced open
    whole(win.scroll_area, "plan.png")
    win.toggle_advanced()

    win.install_clicked()
    wait(held.is_set, "the unpack's second block")
    wait(lambda: win.bar.value() > 0, "a progress sample")
    QTest.qWait(1500)
    win.scroll_area.ensureWidgetVisible(win.runview, 0, 0)
    shoot(win, "run.png")
    hold.set()
    wait(lambda: win.run is None and win.last is not None, "the result")
    QTest.qWait(500)
    win.scroll_area.ensureWidgetVisible(win.what, 0, 0)
    shoot(win, "result.png")
    if errors:
        print("errors:", errors, file=sys.stderr)
    result = win.last.get("result", "") if isinstance(win.last, dict) else ""
    print("result:", str(result).splitlines()[:1])
    win.hide()
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
