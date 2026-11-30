"""Synthetic saved timelines (the shape gitfurl.timeline writes) for the History tests:
a built native run, a stopped Wine run and a failed native run. No real installer."""
import os
from pathlib import Path

SEP = " \u2014 "


def row(time: str, what: str, why: str = "") -> str:
    return f"{time}  {what}" + (SEP + why if why else "")


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text + "\n")
    return path


def make_runs(log_dir: Path, prefixes: Path) -> dict[str, Path]:
    """Three runs in `log_dir`, oldest first: built (with its log), stopped, failed."""
    dest = prefixes / "built-game" / "drive_c" / "Games" / "built-game"
    dest.mkdir(parents=True)
    built = write(log_dir / "built-game-20261128-101500.timeline.txt", "\n".join([
        row("10:15:00", "Detected Inno Setup (likely)", "setup data format 6.7.0"),
        row("10:15:00", "Route: native (gitfurl unpacks the archives itself; gitfurl chose it)"),
        row("10:15:01", "Prefix built-game: new", "it does not exist yet"),
        row("10:15:02", "You approved the plan", "in the window"),
        row("10:15:03", "Creating the prefix with wineboot", "Wine's dialogs are off"),
        row("10:15:09", "Prefix created", "wineboot exited with status 0"),
        row("10:15:09", "Destination: C:\\Games\\built-game",
            f"a new folder in the prefix ({dest}); it must not exist yet"),
        row("10:15:09", "Started the unpack with gitfurl's own reader", "2 archives"),
        row("10:15:12", "5 files written (46.9 KiB)", "all checksums OK"),
        row("10:15:12", "The game files are unpacked: 5 files, all checksums OK",
            "They are in Games/built-game"),
    ]))
    write(log_dir / "built-game-20261128-101500.log", "gitfurl run log\nRAW LOG LINE 1\n")
    stopped = write(log_dir / "wine-game-20261129-201000.timeline.txt", "\n".join([
        row("20:10:00", "Route: wine (Setup runs under Wine/Proton; you chose it)"),
        row("20:10:01", "You approved the plan", "in the window"),
        row("20:10:02", "Started Setup (setup.exe) under Wine, with its own windows",
            "you approved the plan"),
        row("20:12:40", "You stopped Setup before it finished",
            'Files written so far are kept in prefix "wine-game"'),
    ]))
    failed = write(log_dir / "bad-game-20261130-090500.timeline.txt", "\n".join([
        row("09:05:00", "Route: native (gitfurl unpacks the archives itself; gitfurl chose it)"),
        row("09:05:01", "You approved the plan", "in the window"),
        row("09:05:02", "Started the unpack with gitfurl's own reader", "1 archive"),
        row("09:05:04", "The unpack ended with an error: data block 3 is damaged",
            "Files written so far are kept"),
    ]))
    return {"built": built, "stopped": stopped, "failed": failed}
