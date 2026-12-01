"""Drives the window's native route inside gitfurl.gui.main() (run by tests/test_gui_native_xvfb.py).

Run under a virtual display: `xvfb-run -a python tests/gui_native_driver.py SCENARIO INSTALLER`.
The installer is a synthetic one (an Inno Setup header and FreeArc archives from
tests/farc_writer.py) and the prefix folder already exists, so no Wine is used. Only the
outside of the window is patched: mainloop, the message boxes, the file dialog and, for the
stop scenario, the unpack (a fake that waits for Stop). HOME and the XDG folders must point at
a temporary folder.
"""
from __future__ import annotations

import os
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox
from unittest import mock

from gui_stop_driver import button, label_texts, pump, settle, walk

from gitfurl import activity, doctor, gui, route
from gitfurl.extract import ExtractResult

dialogs: list[str] = []
errors: list[str] = []
answers: dict[str, object] = {}
started = threading.Event()
activity_displayed = threading.Event()


messages: list[str] = []
summaries: list[str] = []  # the approval's short text, beside the full plan


def ask(title, message="", *_a, **_k):
    dialogs.append(title)
    messages.append(message)
    ans = answers[title]
    return ans() if callable(ans) else ans


def waiting_run(plan, cancel=None, **_kw):
    """Stands in for the unpack: waits for Stop, then reports a stopped run."""
    started.set()
    assert cancel.wait(30), "Stop never reached the unpack"
    return route.NativeResult(130, ExtractResult(plan.extract.dest, stopped=True),
                              Path("native.log"), None,
                              ["stopped: files already written are kept"])


def scenario(root, ui, name):
    texts = lambda: label_texts(root)  # noqa: E731
    plan_text = lambda: ui["plan_box"].get("1.0", "end")  # noqa: E731
    pump(root, lambda: "Setup is not run" in plan_text() or "native" in plan_text(),
         "the native plan preview")
    rows = ui["plan_checklist_rows"]()
    assert "not needed" in rows["runtime"][1], rows
    if name == "unpack":
        settle(root)
        preview = ui["timeline_box"].get("1.0", "end")
        assert "Route: native" in preview and "Nothing has run yet" in preview, preview
        answers["Unpack this installer?"] = True
        ui["run_clicked"]()
        assert dialogs[-1] == "Unpack this installer?", dialogs
        assert "route: native (chosen by gitfurl)" in messages[-1]
        assert len(summaries[-1].splitlines()) <= 4, summaries[-1]
        assert "Setup is not run" in summaries[-1] and 'prefix "default"' in summaries[-1]
        try:
            pump(root, lambda: "native unpack: data block" in texts(), "live activity")
            assert "in NAME-01.bin" in texts() and "archive read:" in texts()
            assert ui["busy"]["on"]
            check_live_log(root, ui)
        finally:
            activity_displayed.set()
        pump(root, lambda: "Unpacked (Setup was not run)." in texts(), "the unpack", 30)
        assert "native unpack: finished" in texts()
        assert "Local log:" in texts()
        assert not ui["busy"]["on"]
        # after the unpack: shown as done, not as a problem; no stale percentage
        settle(root)
        assert ui["head_var"].get() == "Unpacked (Setup was not run).", ui["head_var"].get()
        assert ui["body_var"].get().startswith("Extraction finished"), ui["body_var"].get()
        assert ui["progress_var"].get() == gui.RUN_ENDED, ui["progress_var"].get()
        rows = ui["plan_checklist_rows"]()
        assert rows["plan"][1].startswith("Done: the files are in"), rows
        assert ui["reason_var"].get() == gui.DONE_REASON, ui["reason_var"].get()
        assert ui["run_btn"]._state == "disabled"
        assert [ui["menubar"].entrycget(i, "label") for i in (0, 1, 2)] == [
            "File", "View", "Help"], "menu bar"
        check_timeline(root, ui)
        check_what_happened(root, ui)
    elif name == "stop":
        answers["Unpack this installer?"] = True
        ui["run_clicked"]()
        pump(root, started.is_set, "the unpack to start")
        assert ui["run"]["kind"] == "native"
        answers["Stop the unpack?"] = True
        ui["stop_clicked"]()
        assert dialogs[-1] == "Stop the unpack?", dialogs
        pump(root, lambda: "Stopped." in texts(), "the stopped result", 30)
        assert "Files already written are kept" in texts(), texts()
        settle(root)
        shown = ui["timeline_box"].get("1.0", "end")
        assert "You pressed Stop" in shown, shown
        assert shown.strip().splitlines()[-1].split("  ", 1)[1].startswith("Stopped."), shown
        assert ui["what"]["summary"].outcome.startswith("You stopped"), ui["what"]
    elif name == "setup_instead":
        ui["setup_var"].set(True)
        ui["refresh_plan"]()
        settle(root)
        assert "not needed" not in ui["plan_checklist_rows"]()["runtime"][1]
        answers["Run this installer?"] = False
        ui["run_clicked"]()
        assert dialogs[-1] == "Run this installer?", dialogs
        assert "Unpack this installer?" not in dialogs
        # The approval names the route that runs, not the automatic one.
        assert "route: wine (chosen by you)" in messages[-1], messages[-1][-1500:]
        assert "Setup is not run" not in messages[-1]
    elif name == "declined":
        # The setup entries switch: off by default; on, the plan and the approval list it.
        assert ui["entries_var"].get() is False
        assert "add the registry entries" not in plan_text()
        ui["entries_var"].set(True)
        ui["refresh_plan"]()
        settle(root)
        assert "add the registry entries" in plan_text(), plan_text()[-1500:]
        answers["Unpack this installer?"] = False
        ui["run_clicked"]()
        assert "add the registry entries" in messages[-1], messages[-1][-1500:]
        settle(root)
        assert not ui["busy"]["on"] and not started.is_set()
    elif name == "network":
        # The installer's folder is on sshfs (a faked mount table): both approvals say so.
        answers["Unpack this installer?"] = False
        ui["run_clicked"]()
        assert dialogs[-1] == "Unpack this installer?", dialogs
        assert NETWORK_NOTE in messages[-1], messages[-1][-1500:]
        ui["setup_var"].set(True)
        ui["refresh_plan"]()
        settle(root)
        answers["Run this installer?"] = False
        ui["run_clicked"]()
        assert dialogs[-1] == "Run this installer?", dialogs
        assert NETWORK_NOTE in messages[-1], messages[-1][-1500:]
        assert not started.is_set()
    elif name == "destination":
        check_destination(root, ui, plan_text, texts)
    elif name == "choices_reset":
        check_choices_reset(root, ui)
    elif name == "banner":
        assert not ui["advanced_card"].winfo_manager(), "Advanced is collapsed by default"
        ui["set_banners"](True)  # Wine missing: the native route into an existing prefix
        settle(root)
        assert not any(card.winfo_manager() for _slot, card in ui["banners"])
        ui["setup_var"].set(True)  # the Wine route needs it
        ui["refresh_plan"]()
        settle(root)
        assert all(card.winfo_manager() for _slot, card in ui["banners"])
    elif name == "packages":
        command = "apt-get --simulate install wine"
        assert command not in plan_text()
        ui["prefix_var"].set("fresh")
        ui["refresh_plan"]()
        assert command in plan_text(), plan_text()
        ui["create_var"].set(False)
        assert command not in plan_text(), plan_text()
        ui["prefix_var"].set("default")
        ui["setup_var"].set(True)
        ui["refresh_plan"]()
        assert command in plan_text(), plan_text()
        assert "install bubblewrap" not in plan_text()
        assert "install clamav" not in plan_text()
        button(root, "proton")._click(None)
        assert command not in plan_text(), plan_text()
        assert "install umu-launcher" not in plan_text()
        assert not ui["busy"]["on"] and not dialogs
    else:
        raise AssertionError(f"unknown scenario {name}")
    assert not errors, errors


def check_live_log(root, ui):
    win = show_log(root)
    box = next(child for child in walk(win) if isinstance(child, tk.Text))
    read = lambda: box.get("1.0", "end")  # noqa: E731
    assert "route: native" in read() and box.cget("state") == "disabled"

    timeline = ui["timeline"]["tl"]
    log = timeline.log_path
    fake = log.with_name("preview-fixture.txt")
    try:
        with fake.open("w", encoding="utf-8") as out:
            fake.chmod(0o600)
            out.write("synthetic log line\n" * 1600)
            out.flush()
            timeline.log_path = fake
            pump(root, lambda: "synthetic log line" in read(), "the log to follow output")
            box.yview_scroll(-1, "units")
            position = box.yview()
            assert 0.999 < position[1] < 1.0, position
            before = read()
            out.write("latest output \x1b\u2028\n")
            out.flush()
            tick = threading.Event()
            root.after(1100, tick.set)
            pump(root, tick.is_set, "a paused log refresh")
            assert read() == before and box.yview() == position
            box.see("end")
            pump(root, lambda: "latest output ??" in read(), "the log to resume following")
    finally:
        timeline.log_path = log
        win.destroy()


def show_log(root):
    button(root, "Open run log")._click(None)
    settle(root)
    return next(child for child in root.winfo_children()
                if isinstance(child, tk.Toplevel) and child.title() == "Run log")


def check_window_text_sizes(root, ui):
    def size(widget):
        return int(root.tk.call("font", "configure", widget.cget("font"), "-size"))

    def heading(name):
        return next(child for child in walk(root)
                    if isinstance(child, tk.Label) and child.cget("text") == name
                    and child.winfo_ismapped())

    def samples():
        ui["show"]("library")
        settle(root)
        library = size(heading("Library"))
        ui["show"]("settings")
        settle(root)
        settings = size(heading("Settings"))
        ui["show"]("details")
        settle(root)
        return library, settings, size(ui["plan_box"]), size(ui["menus"]["file"]), size(help_box)

    os.environ["XDG_CURRENT_DESKTOP"] = "niri"
    ui["menus"]["help"].invoke(0)
    settle(root)
    help_win = next(child for child in root.winfo_children()
                    if isinstance(child, tk.Toplevel) and child.title() == "Keys")
    help_box = next(child for child in walk(help_win) if isinstance(child, tk.Text))
    assert "Mod+Shift+F" in help_box.get("1.0", "end")
    normal = samples()
    ui["menus"]["view"].invoke(2)  # Larger text
    larger = samples()
    assert all(a > b for a, b in zip(larger, normal, strict=True)), (larger, normal)
    help_win.destroy()
    root.focus_force()
    root.update()
    root.event_generate("<Control-0>")
    settle(root)
    assert size(ui["plan_box"]) == normal[2]


def check_destination(root, ui, plan_text, texts):
    """The Install folder row: the default, Browse (the folder dialog is a stand-in) inside and
    outside the prefix's drive_c, a typed folder that is refused, the unpack into a nested new
    folder, and the reset when another prefix is chosen."""
    from gitfurl.prefixes import prefixes_root

    drive_c = prefixes_root() / "default" / "drive_c"
    settle(root)
    assert ui["dest_var"].get() == "C:\\Games\\default", ui["dest_var"].get()
    assert ui["dest_widgets"]["browse"]._state == "normal"
    picked = {"path": str(drive_c / "Apps" / "Studio")}
    seen: list[dict] = []
    filedialog.askdirectory = lambda **k: (seen.append(k), picked["path"])[1]
    ui["browse_dest"]()
    settle(root)
    assert seen[-1]["initialdir"] == str(drive_c), seen
    assert ui["dest_var"].get() == "C:\\Apps\\Studio\\default", ui["dest_var"].get()
    assert "destination: C:\\Apps\\Studio\\default" in plan_text(), plan_text()[-1500:]
    picked["path"] = str(drive_c.parent)  # the prefix folder itself: outside drive_c
    ui["browse_dest"]()
    settle(root)
    assert errors and errors[-1].startswith("Destination refused:"), errors
    assert "is not inside this prefix's drive C:" in errors[-1], errors
    errors.clear()
    assert ui["dest_var"].get() == "C:\\Apps\\Studio\\default"  # unchanged
    ui["dest_var"].set("C:\\windows\\x")  # typed: refused, Run is off
    settle(root)
    assert "Wine's own folder" in plan_text(), plan_text()[-1500:]
    assert ui["run_btn"]._state == "disabled"
    ui["dest_var"].set("C:\\Apps\\Studio\\My Game")
    settle(root)
    assert "destination: C:\\Apps\\Studio\\My Game" in plan_text(), plan_text()[-1500:]
    assert "the folder you chose" in plan_text()
    answers["Unpack this installer?"] = True
    ui["run_clicked"]()
    assert "destination: C:\\Apps\\Studio\\My Game" in messages[-1], messages[-1][-2000:]
    pump(root, lambda: "Unpacked (Setup was not run)." in texts(), "the unpack", 30)
    settle(root)
    assert (drive_c / "Apps" / "Studio" / "My Game" / "bin" / "Game.exe").is_file()
    assert ui["plan_checklist_rows"]()["plan"][1].startswith("Done: the files are in")
    ui["prefix_var"].set("other")  # another prefix: back to the default, nothing remembered
    ui["refresh_plan"]()
    settle(root)
    assert ui["dest_var"].get() == "C:\\Games\\other", ui["dest_var"].get()
    assert ui["dest_widgets"]["browse"]._state == "disabled"  # "other" does not exist yet


def check_timeline(root, ui):
    """The Timeline panel after the unpack: the route and its reason, every step, and the
    done line last; then the library's Last run shows the same saved timeline."""
    settle(root)
    shown = ui["timeline_box"].get("1.0", "end").strip()
    assert "Route: native (gitfurl unpacks the archives itself; gitfurl chose it)" in shown, shown
    assert "gitfurl can unpack them itself" in shown, shown  # the route's reason
    assert "You approved the plan" in shown, shown
    assert "Opened NAME-01.bin" in shown and "files written" in shown, shown
    last = shown.splitlines()[-1]
    assert last.split("  ", 1)[1].startswith("Unpacked (Setup was not run)."), last
    tl = ui["timeline"]["tl"]
    assert tl.ended and tl.path is not None and tl.path.stat().st_mode & 0o777 == 0o600
    check_support_report(root, ui, tl.path)
    ui["show"]("library")
    settle(root)
    assert "default" in ui["timeline"]["buttons"], ui["timeline"]["buttons"]
    ui["timeline"]["buttons"]["default"]._click(None)
    settle(root)
    win, box = ui["timeline"]["last_run"]["default"]
    saved = box.get("1.0", "end")
    assert "Route: native" in saved and "Unpacked (Setup was not run)." in saved, saved
    assert str(box.cget("state")) == "disabled"  # read-only
    button(win, "Copy support report")
    button(win, "Save…")
    win.destroy()
    ui["show"]("details")
    settle(root)


def check_support_report(root, ui, path):
    """The Timeline card's "Copy support report": the scrubbed report shown read-only first,
    the same text as the command line's helper for this run; Copy and Save... only on a press."""
    import os
    import shutil

    from gitfurl import report

    root.clipboard_clear()
    root.clipboard_append("before")
    button(root, "Copy support report")._click(None)
    settle(root)
    shown = ui["timeline"]["report"]
    assert shown["notice"] == report.WINDOW_NOTICE, shown["notice"]
    assert str(shown["box"].cget("state")) == "disabled"
    assert root.clipboard_get() == "before", "copied before a press"
    expected = gui.support_report_view(path, wine_version="wine-9.0",
                                       umu=shutil.which("umu-run") is not None)[1]
    assert shown["text"] == expected, (shown["text"], expected)
    assert shown["box"].get("1.0", "end-1c") == expected
    assert shown["text"].startswith(report.HEADER.format(sizes=report.SIZES_ROUNDED))
    for gone in ("NAME-01", "NAME game", "Game.exe", os.environ["HOME"]):
        assert gone not in shown["text"], gone
    shown["buttons"]["copy"]._click(None)
    settle(root)
    assert root.clipboard_get() == expected
    target = os.path.join(os.environ["HOME"], "report.txt")
    filedialog.asksaveasfilename = lambda **_k: target
    shown["buttons"]["save"]._click(None)
    settle(root)
    assert os.stat(target).st_mode & 0o777 == 0o600
    with open(target, encoding="utf-8") as fh:
        assert fh.read() == expected
    shown["buttons"]["save"]._click(None)  # the file exists now: refused, not replaced
    settle(root)
    assert errors and "exists" in errors[-1], errors
    errors.clear()
    shown["win"].destroy()


def check_what_happened(root, ui):
    """The end panel: three plain lines, Open folder and Details (the full result text, the
    inventory and the timeline, with the careful wording kept)."""
    got = ui["what"]["summary"]
    assert got is not None and got.outcome.startswith("The game files are unpacked: 5 files"), got
    assert got.where == 'They are in Games/default (prefix "default").', got.where
    assert "drive_c" not in "\n".join(got.lines())
    panel = [wd for wd in walk(root) if isinstance(wd, tk.Label) and wd.cget("text") ==
             got.outcome]
    assert panel and panel[0].winfo_manager(), "the outcome is shown"
    head = [wd for wd in walk(root) if isinstance(wd, tk.Label) and
            str(wd.cget("textvariable")) == str(ui["head_var"])]
    assert head and not head[0].winfo_manager(), "the long result moved into Details"
    opened = []
    gui.open_folder = lambda path: opened.append(Path(path)) or None
    button(root, "Open folder")._click(None)
    assert opened == [got.folder] and got.folder.name == "default", opened
    button(root, "Details")._click(None)
    settle(root)
    win, box = ui["what"]["details"]
    text = box.get("1.0", "end")
    for part in ("Files extracted; nothing was installed.", "Inventory", "Files written: 5 (",
                 "Timeline", "Route: native"):
        assert part in text, (part, text[-2000:])
    win.destroy()


def check_choices_reset(root, ui):
    """The Setup choices buttons turn "Run Setup instead" on for this installer only: a
    native-capable installer chosen next takes the native route again."""
    import shutil

    panel = ui["choices_panel"]
    pump(root, lambda: str(panel.wizard.cget("state")) == "normal", "the wizard button")
    panel.wizard.invoke()
    settle(root)
    assert ui["setup_var"].get()
    assert "not needed" not in ui["plan_checklist_rows"]()["runtime"][1]
    first = Path(ui["installer_var"].get())
    other = first.parent.parent / "NAME other"  # archives named after the folder
    shutil.copytree(first.parent, other)
    ui["installer_var"].set(str(other / first.name))
    settle(root)
    pump(root, lambda: "not needed" in ui["plan_checklist_rows"]()["runtime"][1],
         "the native route for the next installer")
    assert not ui["setup_var"].get()


NETWORK_NOTE = "This installer is on a network mount (sshfs). Reading it may be slow"


def main() -> int:
    name, installer = sys.argv[1], sys.argv[2]
    if name == "network":
        from gitfurl import gamesfolder

        table = Path(installer).parent.parent / "mountinfo"
        point = os.path.realpath(Path(installer).parent).replace(" ", "\\040")
        table.write_text("22 1 0:21 / / rw,relatime shared:1 - btrfs /dev/nvme0n1p2 rw\n"
                         f"40 22 0:40 / {point} rw,relatime shared:9 - fuse.sshfs "
                         "otherpc:/srv/games rw\n")
        gamesfolder.MOUNTINFO = table
    if name == "stop":
        real = route.perform_native
        route.perform_native = lambda *a, **kw: real(*a, run=waiting_run, **kw)
    if name == "unpack":
        begin_block = activity.Activity.begin_block

        def pause_for_activity(record, *args, **kwargs):
            begin_block(record, *args, **kwargs)
            # Keep the real decoder's first block visible for a Tk timer tick.
            assert activity_displayed.wait(20), "Activity never showed the current block"

        activity.Activity.begin_block = pause_for_activity
    messagebox.askyesno = ask
    gui.ask_approval = lambda _root, title, summary, full, *_a: (
        summaries.append(summary), ask(title, full))[1]
    messagebox.showerror = lambda title, msg, **_k: errors.append(f"{title}: {msg}")
    filedialog.askopenfilename = lambda **_k: installer
    result = {}

    def driver(root, ui):
        root.update()
        if name == "unpack":
            check_window_text_sizes(root, ui)
            win = show_log(root)
            box = next(child for child in walk(win) if isinstance(child, tk.Text))
            assert "No log for this run" in box.get("1.0", "end")
            win.destroy()
        button(root, "Browse...")._click(None)
        root.update()
        scenario(root, ui, name)  # an exception here is reported by gui.main's driver hook
        result["ok"] = True
        root.destroy()

    if name == "packages":
        missing = doctor.ToolReport("missing", None, None, "not found on PATH")
        report = dict.fromkeys(("wine", "bwrap", "umu", "innoextract", "clamscan"), missing)
        report["platform"] = "Linux test"
        actual_which = doctor.shutil.which

        def which(tool, **kwargs):
            if tool == "apt-get":
                return "/fixture/apt-get"
            if tool == "wine":
                return None
            return actual_which(tool, **kwargs)

        with mock.patch.object(gui, "run_doctor", return_value=report), \
                mock.patch.object(doctor.shutil, "which", side_effect=which), \
                mock.patch.object(doctor.platform, "freedesktop_os_release",
                                  return_value={"ID": "debian"}):
            gui.main(start="details", driver=driver)
    else:
        gui.main(start="details", driver=driver)
    assert result.get("ok"), "scenario did not finish"
    print("OK", name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
