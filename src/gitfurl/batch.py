"""The install queue: several installers approved once and run one after another.

Toolkit-free; the command line (`gitfurl cli queue`) and the window both use it. Nothing here
runs an installer or writes a file. It holds:

- the queue's entries and the refusal of two entries with the same prefix (planning time);
- `check_plan`, the approved execution plan, its input files, and the read-only checks;
- `differences`, how a check made just before an entry starts differs from the approved one
  (any difference skips the entry; it is never planned again silently);
- `QueueRun`, the order of the run: the next entry to start, the outcome of each, stop on the
  first failure unless "keep going", and the end summary with each entry's log.
"""
from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

DONE, FAILED, SKIPPED, STOPPED, NOT_RUN = "done", "failed", "skipped", "stopped", "not run"
STATE_WORDS = {DONE: "Done", FAILED: "Failed", SKIPPED: "Skipped", STOPPED: "Stopped",
               NOT_RUN: "Not started"}
MISSING, READY, INCOMPLETE = "missing", "ready", "incomplete"
PREFIX_WORDS = {MISSING: "new", READY: "exists", INCOMPLETE: "not completely created"}

HALT_FAILED = "an earlier entry failed and 'keep going' was off"
HALT_STOPPED = "you stopped the queue"

RECHECK_LINE = ("Before each entry starts, gitfurl compares the plan and its inputs with the "
                "approval, then checks the prefix, free space and memory. An entry that "
                "changed is skipped with the reason.")
SPACE_LINE = ("A new or changed space shortfall skips an entry. A space warning shown at "
              "approval can still be accepted for a Setup run.")
SETUP_CHOOSES = "the folder Setup chooses"
MEMORY_ONLY = ("The queue is kept only while gitfurl is open; it is not saved when you close "
               "the window.")


class QueueRefused(ValueError):
    """The queue cannot be planned as given (nothing was run)."""


@dataclass
class Entry:
    """One installer in the queue. `options` is whatever the caller plans with (the window's
    model.Options, or the command line's arguments); `title` is a name to show."""

    installer: Path
    prefix: str
    destination: str = ""
    options: object = None
    title: str = ""
    extra: dict = field(default_factory=dict)  # the caller's own (the window's choices)

    @property
    def name(self) -> str:
        return self.title or Path(self.installer).name


def derive_prefix(installer: Path, root: Path, title: str | None = None) -> str:
    """The prefix name a single install in the window would get: the setup's application
    name (else the installer's folder name), as letters, digits and '-', with -2, -3 ... when
    a folder of that name exists. Reads the installer's header only."""
    from gitfurl.qt.model import auto_prefix, installer_title  # toolkit-free helpers

    return auto_prefix(title or installer_title(Path(installer)), root)


def collisions(entries) -> list[str]:
    """Why the entries cannot form one queue: two of them use the same prefix. Empty when
    every prefix is used once."""
    seen: dict[str, int] = {}
    out = []
    for i, entry in enumerate(entries, 1):
        first = seen.setdefault(entry.prefix, i)
        if first != i:
            out.append(f'entries {first} and {i} both use the prefix "{entry.prefix}"; give '
                       "each entry its own prefix")
    return out


@dataclass(frozen=True)
class Check:
    """What an entry's plan depends on, measured read-only. Two checks of the same entry are
    compared by `differences`."""

    route: str
    prefix_path: str
    destination: str
    prefix_state: str  # missing | ready | incomplete
    installer_size: int
    installer_mtime_ns: int
    space: str | None = None  # a space shortfall, or None
    memory: str | None = None  # a memory problem, or None
    blocking: tuple[str, ...] = ()  # what stops a run of this plan now
    size: int | None = None  # bytes the archives unpack to (native) or the installer's folder

    execution: object = None
    inputs: tuple = ()
    prefix_identity: tuple[int, int] | None = None

    def line(self, index: int, name: str, prefix: str) -> str:
        """The approval's one summary line for this entry."""
        size = "size unknown" if self.size is None else _gb(self.size) + (
            " to unpack" if self.route == "native" else " installer files")
        route = {"native": "native unpack", "wine": "Setup through a runtime"}.get(
            self.route, self.route)
        return f'{index}. {name}: {route}, {size}, prefix "{prefix}" ' \
               f"({PREFIX_WORDS.get(self.prefix_state, self.prefix_state)})"


def _gb(n: int) -> str:
    """A size in plain words: GB from 1 GB, else MB."""
    return f"{n / 1e9:.2f} GB" if n >= 10**9 else f"{n / 1e6:.1f} MB"


def _identity(info: os.stat_result) -> tuple[int, ...]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def nearby_inputs(installer: Path) -> dict[Path, tuple[int, ...]]:
    """Record adjacent regular files before planning. Do not follow symlinks."""
    files = {}
    with os.scandir(installer.parent) as entries:
        for entry in entries:
            info = entry.stat(follow_symlinks=False)
            if stat.S_ISREG(info.st_mode):
                files[Path(entry.path)] = _identity(info)
    return files


def _digest(path: Path, expected: tuple[int, ...]) -> str:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        if _identity(os.fstat(fd)) != expected:
            raise ValueError(f"an input changed while planning: {path.name}")
        content = hashlib.file_digest(stream, "sha256").hexdigest()
        if _identity(os.fstat(fd)) != expected:
            raise ValueError(f"an input changed while reading: {path.name}")
    return content


def prefix_stamp(prefix: Path) -> tuple[str, tuple[int, int] | None]:
    """Whether the prefix exists and the identity of its directory."""
    from gitfurl.prefixes import incomplete_marker

    if not prefix.is_dir():
        return MISSING, None
    info = prefix.stat()
    state = INCOMPLETE if incomplete_marker(prefix) is not None else READY
    return state, (info.st_dev, info.st_ino)


def check_plan(installer, prefix, destination, total, execution, inputs_before, prefix_before,
               *, extract=None, scan=None, space=None, blocking=()) -> Check:
    """Capture the inputs and prefix state of the plan just built.

    Native execution has an explicit archive list. Setup may read any regular file
    beside the installer, so include all of them. A scan adds its own file list.
    """
    paths = set(inputs_before) if extract is None else {ap.path for ap in extract.archives}
    paths.add(installer)
    if scan is not None:
        paths.update(map(Path, scan.files))
    inputs = []
    for path in sorted(paths):
        if path not in inputs_before:
            raise ValueError(f"an input changed while planning: {path.name}")
        inputs.append((path, _digest(path, inputs_before[path])))
    if nearby_inputs(installer) != inputs_before:
        raise ValueError("the installer's folder changed while planning")
    state, prefix_identity = prefix_stamp(prefix)
    if (prefix, (state, prefix_identity)) != prefix_before:
        raise ValueError("the prefix changed while planning")
    if state == INCOMPLETE:
        blocking = (*blocking, f"the prefix was not completely created: {prefix}")
    _dev, _inode, size, mtime, _ctime = inputs_before[installer]
    return Check("wine" if extract is None else "native", str(prefix), str(destination), state,
                 size, mtime, space=space, blocking=tuple(blocking), size=total,
                 execution=execution, inputs=tuple(inputs), prefix_identity=prefix_identity)


def wine_space_shortfall(pre) -> str | None:
    """A Setup run's space shortfall from the preflight (free space smaller than what the
    archives unpack to, or than the installer's folder), or None."""
    if pre.free_bytes is None:
        return None
    need = pre.unpacked.total if pre.unpacked is not None else pre.folder_bytes
    if pre.free_bytes < need:
        return f"free space ({_gb(pre.free_bytes)}) is smaller than {_gb(need)}"
    return None


def differences(approved: Check, now: Check) -> list[str]:
    """What matters that changed since the approval, in plain words. Any of them skips the
    entry."""
    out = []
    if now.route != approved.route:
        out.append(f"the route changed from {approved.route} to {now.route}")
    if now.prefix_path != approved.prefix_path:
        out.append(f"the prefix changed from {approved.prefix_path} to {now.prefix_path}")
    if now.destination != approved.destination:
        out.append(f"the destination changed from {approved.destination or SETUP_CHOOSES} "
                   f"to {now.destination or SETUP_CHOOSES}")
    if now.prefix_state != approved.prefix_state:
        out.append(f"the prefix was {PREFIX_WORDS[approved.prefix_state]} at the approval and "
                   f"is {PREFIX_WORDS[now.prefix_state]} now")
    if (now.installer_size, now.installer_mtime_ns) != (approved.installer_size,
                                                        approved.installer_mtime_ns):
        out.append("the installer changed (its size or time is not the approved one)")
    if now.prefix_state == approved.prefix_state and now.prefix_identity != approved.prefix_identity:
        out.append("the prefix directory was replaced")
    if now.inputs != approved.inputs:
        out.append("the installer, archive or scan inputs changed")
    if now.size != approved.size:
        out.append("the planned size changed")
    if now.execution != approved.execution:
        out.append("the execution plan changed")
    if now.space and now.space != approved.space:
        out.append(f"not enough free space now: {now.space}")
    if now.memory and not approved.memory:
        out.append(f"memory: {now.memory}")
    if not out:  # anything else that would stop the run now (Wine gone from PATH, say)
        out += [stop for stop in now.blocking if stop not in approved.blocking]
    return out


@dataclass
class Planned:
    """An entry with its approved check, summary line and full plan text."""

    entry: Entry
    check: Check
    summary: str
    text: str
    data: dict | None = None  # the command line's --json plan of the entry
    plan: object = None


@dataclass
class Outcome:
    state: str
    reason: str = ""
    log: str | None = None


def approval_lead(count: int, keep_going: bool) -> str:
    """The queue approval's 1-3 plain lines."""
    return (f"Install {count} installer{'s' if count != 1 else ''}, one after another. One "
            "approval covers all of them.\n"
            + ("On a failure the queue goes on with the next entry (keep going)."
               if keep_going else "The queue stops at the first failure.")
            + " Stop ends the current entry and starts no other.")


def approval_text(planned: list[Planned], keep_going: bool) -> str:
    """The whole approval as plain text: the lead, one line per entry, the checks, then each
    entry's full plan."""
    out = [approval_lead(len(planned), keep_going), ""]
    out += [p.summary for p in planned]
    out += ["", RECHECK_LINE, SPACE_LINE]
    for i, p in enumerate(planned, 1):
        out += ["", f"==== entry {i} of {len(planned)}: {p.entry.name} ====", p.text.rstrip()]
    return "\n".join(out)


class QueueRun:
    """The run of an approved queue, without a toolkit: which entry starts next and how
    each ended. The caller runs the entries; `recheck(index)` returns the Check measured now
    (or raises ValueError with why no plan can be made)."""

    def __init__(self, planned: list[Planned], keep_going: bool = False):
        self.planned = planned
        self.keep_going = keep_going
        self.outcomes: list[Outcome | None] = [None] * len(planned)
        self.cursor = 0
        self.halted: str | None = None
        self.current: int | None = None

    def next(self, recheck) -> int | None:
        """The index of the next entry to start, after its recheck; entries whose plan
        changed are marked skipped on the way. None when the queue is over."""
        while self.halted is None and self.cursor < len(self.planned):
            i = self.cursor
            self.cursor += 1
            try:
                now = recheck(i)
            except (ValueError, OSError) as exc:
                self.outcomes[i] = Outcome(SKIPPED, f"no plan can be made now: {exc}")
                continue
            changed = differences(self.planned[i].check, now)
            if changed:
                self.outcomes[i] = Outcome(SKIPPED, "; ".join(changed))
                continue
            self.current = i
            return i
        self.finish()
        return None

    def record(self, index: int, state: str, reason: str = "", log=None) -> None:
        self.outcomes[index] = Outcome(state, reason, str(log) if log else None)
        self.current = None
        if state == STOPPED:
            self.halted = HALT_STOPPED
        elif state == FAILED and not self.keep_going:
            self.halted = HALT_FAILED

    def stop(self) -> None:
        """No further entry starts (the caller stops the current one)."""
        if self.halted is None:
            self.halted = HALT_STOPPED

    def finish(self) -> None:
        for i, out in enumerate(self.outcomes):
            if out is None and i != self.current:
                self.outcomes[i] = Outcome(NOT_RUN, self.halted or "")

    @property
    def over(self) -> bool:
        return self.current is None and (self.halted is not None
                                         or self.cursor >= len(self.planned))

    def counts(self) -> dict[str, int]:
        out = {k: 0 for k in STATE_WORDS}
        for o in self.outcomes:
            if o is not None:
                out[o.state] += 1
        return out

    def headline(self) -> str:
        c = self.counts()
        parts = [f"{c[k]} {STATE_WORDS[k].lower()}" for k in STATE_WORDS if c[k]]
        return "Queue ended: " + ", ".join(parts) + "."

    def summary_lines(self) -> list[str]:
        """One line per entry (done, failed, skipped, stopped or not started, with the
        reason), and its log on the next line when it made one."""
        out = []
        for i, (p, o) in enumerate(zip(self.planned, self.outcomes), 1):
            o = o or Outcome(NOT_RUN)
            out.append(f"{i}. {p.entry.name}: {STATE_WORDS[o.state]}"
                       + (f": {o.reason}" if o.reason else ""))
            if o.log:
                out.append(f"   log: {o.log}")
        return out

    def exit_status(self) -> int:
        """0 when every entry is done, else 1."""
        return 0 if all(o is not None and o.state == DONE for o in self.outcomes) else 1

    def data(self) -> list[dict]:
        return [{"index": i, "installer": str(p.entry.installer), "prefix": p.entry.prefix,
                 "state": (o.state if o else NOT_RUN), "reason": (o.reason if o else ""),
                 "log": (o.log if o else None)}
                for i, (p, o) in enumerate(zip(self.planned, self.outcomes), 1)]
