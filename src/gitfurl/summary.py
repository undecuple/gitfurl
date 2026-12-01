"""What happened: a run's result in plain words, from what gitfurl recorded.

Pure: no Tk, nothing is read or run. The window's end panel and the command line's end text
use it. The text says only what was observed (the exit code, files gitfurl wrote, rows in the
timeline); the full, more careful wording (the heuristics, what Inno Setup's log covers) stays
in the details below it.

    outcome  one sentence
    where    where the files are, as a short path (Games/<name>), never drive_c internals
    next     what to do next
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from gitfurl.timeline import size_text

OK, WARN, FAIL = "ok", "warn", "fail"


@dataclass
class WhatHappened:
    outcome: str
    where: str = ""
    next: str = ""
    tone: str = OK
    folder: Path | None = None  # what Open folder shows (the full path stays out of the text)
    inventory: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        """One to three lines: the outcome, where, and what next."""
        return [t for t in (self.outcome, self.where, f"Next: {self.next}" if self.next else "")
                if t]


def short_place(target: str) -> str:
    """A Windows path in the prefix as a short path: C:\\Games\\Demo -> Games/Demo."""
    text = re.sub(r"^[A-Za-z]:\\?", "", target.strip())
    return "/".join(p for p in text.split("\\") if p) or "C:"


def _names(names, most: int = 2) -> str:
    names = [Path(n.replace("\\", "/")).name for n in names]
    shown = " and ".join(names[:most]) if len(names) <= most else ", ".join(names[:most])
    return shown + (f" and {len(names) - most} more" if len(names) > most else "")


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


_REGISTRY = re.compile(r"Registry values written into .+: (\d+)$")
_MENU = re.compile(r"Menu entries written: (\d+)$")


def recorded_entries(entries) -> tuple[int, int]:
    """(registry values, menu entries) gitfurl wrote, from the timeline's rows."""
    values = menus = 0
    for e in entries:
        if e.kind != "files":
            continue
        if m := _REGISTRY.match(e.what):
            values += int(m.group(1))
        elif m := _MENU.match(e.what):
            menus += int(m.group(1))
    return values, menus


def inventory(extract=None, changes=None, unattended=None, entries=()) -> list[str]:
    """A compact list of what the run left, from data gitfurl already recorded."""
    out = []
    if extract is not None:
        out.append(f"Files written: {extract.files} ({size_text(extract.bytes_written)})")
    if unattended is not None and getattr(unattended, "log_found", False):
        out.append(f"Setup's own file list: {_plural(unattended.files, 'file', 'files')}")
    if changes is not None:
        out.append(f"New in the prefix: {_plural(len(changes.prefix_new), 'file', 'files')}, "
                   f"{_plural(len(changes.keys_new), 'registry key', 'registry keys')}")
    values, menus = recorded_entries(entries)
    if extract is not None or values or menus:
        out.append(f"Registry values written by gitfurl: {values}")
        out.append(f"Shortcuts (menu entries) written by gitfurl: {menus}")
    if not out:
        out.append("Files and registry keys: not counted for this run (the changes report "
                   "was off)")
    return out


def native(status: int, extract, target: str, prefix: str, entries=(),
           message: str | None = None) -> WhatHappened:
    """The native route. `extract` is the unpack's ExtractResult, or None when it did not
    run (then `message` says why); `target` is the Windows destination."""
    place = f'They are in {short_place(target)} (prefix "{prefix}").'
    if extract is None:
        if status == 130:
            return WhatHappened("You stopped the run before anything was unpacked.",
                                next="choose Install again when you are ready.", tone=WARN)
        why = (message or "").strip().split("\n")[0]
        return WhatHappened("Nothing was unpacked." + (f" {why}" if why else ""),
                            next="see Details for every check.", tone=FAIL)
    stock = inventory(extract, entries=entries)
    folder = Path(extract.dest)
    if extract.stopped or status == 130:
        written = _plural(extract.files, "file", "files")
        return WhatHappened(f"You stopped the unpack after {written}.",
                            f"Files written so far are kept in {short_place(target)}.",
                            "delete the prefix in the Library, or unpack again into a new one.",
                            WARN, folder, stock)
    failed = extract.crc_errors + getattr(extract, "md5_errors", [])
    if failed:
        n = len(failed)
        return WhatHappened(
            f"Unpacked, but {_plural(n, 'file', 'files')} may be damaged: "
            f"{_names(failed)} did not match {'its' if n == 1 else 'their'} "
            "checksums and were removed.", place,
            "check the download or disc. If you trust it, try again with 'Keep files whose "
            "CRC-32 does not match' in Advanced.", WARN, folder, stock)
    if extract.error or status != 0:
        err = (extract.error or "").strip()
        err = f": {err[:150]}" if err else "."
        return WhatHappened(f"The unpack ended with an error{err}",
                            f"Files written so far are kept in {short_place(target)}.",
                            "see Details for the log, then try again in a new prefix.",
                            FAIL, folder, stock)
    if not extract.files:
        return WhatHappened("The unpack finished but wrote no files.", place,
                            "see Details; the archives may hold nothing for this setup.",
                            WARN, folder, stock)
    kept = extract.crc_kept + getattr(extract, "md5_kept", [])
    checks = (f"{_plural(len(kept), 'file', 'files')} did not match "
              "their checksums and were kept" if kept else "all checksums OK")
    _values, menus = recorded_entries(entries)
    shortcuts = (f"gitfurl added {_plural(menus, 'menu entry', 'menu entries')}"
                 if menus else "there are no shortcuts")
    return WhatHappened(
        f"The game files are unpacked: {_plural(extract.files, 'file', 'files')}, {checks}.",
        place, f"start the game's program from Open folder. Setup was not run, so {shortcuts}.",
        WARN if kept else OK, folder, stock)


def wine(result, prefix: str, cancelled: bool = False, target: str | None = None,
         folder: Path | None = None, changes=None, entries=()) -> WhatHappened:
    """The Wine/Proton route, from runner's ExecResult (or a plain (status, log) result, which
    says only the exit code). `target`: the folder Setup was told to use (unattended runs)."""
    unattended = getattr(result, "unattended", None)
    stock = inventory(changes=changes, unattended=unattended, entries=entries)
    where = (f'Setup was told to install into {short_place(target)} (prefix "{prefix}").'
             if target else f'Setup chose the folder inside prefix "{prefix}".')
    if not getattr(result, "started", True):
        return WhatHappened("Setup did not start.", next="see Details for why.", tone=FAIL,
                            folder=folder, inventory=stock)
    if cancelled:
        return WhatHappened("You stopped Setup before it finished.",
                            f'Files written so far are kept in prefix "{prefix}".',
                            "delete the prefix in the Library, or install again into a new one.",
                            WARN, folder, stock)
    code = getattr(result, "exit_status", None)
    code = code if code is not None else getattr(result, "status", result[0])
    allocs = getattr(result, "wine_allocation_failures", 0)
    crash = (" Wine's crash handler was seen during the run, so a program in the prefix "
             "crashed." if getattr(result, "crash_seen_s", None) is not None else "")
    if code != 0:
        if allocs:
            return WhatHappened(
                f"Setup stopped (exit code {code}); Wine printed "
                f"{_plural(allocs, 'memory-allocation error', 'memory-allocation errors')} "
                "near the end of its output. "
                "That may be the cause: a 32-bit Setup can run out of address space even with "
                f"free memory.{crash}", f'Files written so far are kept in prefix "{prefix}".',
                "try the proton runtime in Options, in a new prefix.", FAIL, folder, stock)
        return WhatHappened(f"Setup stopped with an error (exit code {code}).{crash}",
                            f'Files written so far are kept in prefix "{prefix}".',
                            "try again in a new prefix. If it fails again, copy the support "
                            "report from Details and ask for help.", FAIL, folder, stock)
    if getattr(result, "observation_measured", False) and not result.extraction_observed:
        return WhatHappened(f"Setup exited normally (exit code 0), but gitfurl saw no files "
                            f"being written.{crash}", where,
                            "open the folder to check; a short burst between samples can be "
                            "missed.", WARN, folder, stock)
    said = _plural(allocs, "memory-allocation message", "memory-allocation messages")
    noise = (f" Wine printed {said}; "
             "older 32-bit installers often do this and carry on, and it is harmless when Setup "
             "exits normally, as here." if allocs else "")
    return WhatHappened(f"Setup finished normally (exit code 0).{noise}{crash}", where,
                        "find the game's program with Open folder; gitfurl keeps Wine from "
                        "adding menu entries.",
                        WARN if crash else OK, folder, stock)
