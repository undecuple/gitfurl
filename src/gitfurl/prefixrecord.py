"""gitfurl's own record of a prefix: which runtime built it and which program the user chose.

One small JSON file per prefix, `prefix-records/<name>.json` beside gitfurl's log folder
($XDG_STATE_HOME/gitfurl, or the portable folder in portable mode), written through
prefsfile.write_json (mode 0600). It is never written or removed through a link: the file
itself, the prefix-records folder and the folder holding it must not be links. It holds the
prefix's path, so a record left from another games folder with the same name is not used for
this one, and a runtime is recorded only for the prefix at that path.

What is recorded:
  * the runtime: when gitfurl creates a prefix (wineboot) or runs Setup in it, the runtime
    (wine or proton), the tool's path as gitfurl found it on PATH, and the Wine version only
    when gitfurl already knew it (no program is run to find it out);
  * the program: the .exe the user chose under the prefix's drive_c (Library, "Program…").
    A guess may be shown, but nothing is ever chosen for the user.

A prefix made before this record existed has no runtime record. gitfurl then looks only in its
own logs of runs in that prefix (the newest `.events.jsonl` start event or `.log` header that
names this prefix's path): umu-run there means a Proton prefix; a wine path is used and
named as taken from the log. With nothing to go on, no start command is given (it is never
guessed as `wine`).

Nothing here starts a program. `start_command` only returns the text of a command line for
the user to copy; listing reads names and metadata, never file contents, and skips links.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import stat
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from gitfurl import prefsfile
from gitfurl.prefixes import MENU_BUILDER_OFF, prefix_path, validate_prefix_name

FOLDER = "prefix-records"
MAX_BYTES = 64 * 1024
MAX_PATH_CHARS = 4096
MAX_LISTED = 2000  # .exe files listed for the chooser
MAX_ENTRIES = 200_000  # directory entries looked at while listing
MAX_DEPTH = 32
MAX_SECONDS = 2.0  # time spent listing, so the window does not hang on a huge drive_c
MAX_LOGS = 50  # gitfurl's own log files looked at for a prefix without a runtime record
LOG_HEAD = 64 * 1024  # bytes read from the start of each
SKIP_TOP = frozenset({"windows"})  # drive_c/windows: Wine's own programs

NOT_RECORDED = "runtime not recorded"
NO_RUNTIME = (f"{NOT_RECORDED}, and gitfurl's logs do not say which runtime this prefix was "
              "made or used with, so no start command is given")
PROTON_NOT_YET = "not available for Proton prefixes yet"
NO_PROGRAM = "no program chosen yet"
UNUSABLE = "runtime record not usable"
RECORD_LINE = ("gitfurl records the runtime it used for this prefix in a small file of its own "
               "(mode 0600, beside its logs); nothing is started from it")


class RecordRefused(Exception):
    """Why a choice was not saved or a command cannot be given; nothing was changed."""


@dataclass(frozen=True)
class Runtime:
    kind: str  # "wine" or "proton"
    tool: str  # the wine (or umu-run) path gitfurl used
    version: str | None = None  # only when gitfurl already knew it
    proton_path: str | None = None
    how: str = ""  # "prefix creation" or "Setup run"
    when: str = ""
    source: str = ""  # not recorded: the gitfurl log file it was taken from

    def line(self) -> str:
        if self.source:
            name = "Proton" if self.kind == "proton" else "Wine"
            return (f"runtime: {name} ({self.tool}); {NOT_RECORDED}, taken from gitfurl's log "
                    f"{self.source}")
        if self.kind == "proton":
            return (f"runtime: Proton ({self.proton_path or 'folder not recorded'}, through "
                    f"{self.tool}); recorded at {self.how or 'a run'}")
        version = self.version or "version not recorded"
        return f"runtime: Wine ({self.tool}, {version}); recorded at {self.how or 'a run'}"


@dataclass(frozen=True)
class Program:
    path: str  # relative to drive_c, with '/' (as listed)
    when: str = ""

    def windows(self) -> str:
        return windows_path(self.path)


@dataclass(frozen=True)
class Record:
    runtime: Runtime | None = None
    program: Program | None = None
    problem: str | None = None  # the record is there but its runtime cannot be used


def records_dir(env=None) -> Path:
    """Beside gitfurl's log folder: $XDG_STATE_HOME/gitfurl/prefix-records, or
    prefix-records/ in the portable folder."""
    from gitfurl.runner import logs_root

    return logs_root(env).parent / FOLDER


def record_path(name: str, env=None) -> Path:
    return records_dir(env) / f"{validate_prefix_name(name)}.json"


def _no_linked_folder(env) -> None:
    """Raise prefsfile.SymlinkRefused when the prefix-records folder or the folder holding it
    is a link (the record is never written or removed through one)."""
    folder = records_dir(env)
    for d in (folder, folder.parent):
        try:
            st = os.lstat(d)
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(st.st_mode):
            raise prefsfile.SymlinkRefused(f"{d} is a link; gitfurl does not write its "
                                           "prefix records through links")
        if not stat.S_ISDIR(st.st_mode):
            raise prefsfile.SymlinkRefused(f"{d} is not a folder")


def _clean_text(value, limit: int = MAX_PATH_CHARS) -> str | None:
    if (isinstance(value, str) and value and len(value) <= limit
            and not any(c in value for c in "\0\n\r")):
        return value
    return None


def _clean_rel(value) -> str | None:
    """A saved program path: relative to drive_c, '/'-separated, no '..' or empty parts."""
    text = _clean_text(value)
    if text is None or text.startswith("/") or "\\" in text:
        return None
    parts = text.split("/")
    if any(p in ("", ".", "..") for p in parts) or not parts[-1].lower().endswith(".exe"):
        return None
    return text


def _read(name: str, env) -> dict:
    """The raw record for prefix `name` when it belongs to this games folder's prefix."""
    raw = prefsfile.read_json(record_path(name, env), MAX_BYTES)
    if not isinstance(raw, dict) or raw.get("prefix") != str(prefix_path(name, env)):
        return {}
    return raw


def _record_tool_ok(kind, tool) -> bool:
    """The rule for a recorded tool (the same as for one taken from a log): one line, and an
    absolute path whose name is wine or wine64 (Proton: umu-run). The bare word `wine` is
    accepted too: the native route records it when it had no path for wine."""
    if _clean_text(tool) is None:
        return False
    if kind == "wine":
        return tool == "wine" or _tool_kind(tool) == "wine"
    return kind == "proton" and os.path.isabs(tool) and os.path.basename(tool) == "umu-run"


def _shown(value) -> str:
    text = repr(value)
    return text if len(text) <= 120 else text[:117] + "..."


def load(name: str, env=None) -> Record:
    """The record of prefix `name`. A record file that is there but cannot be read (a link,
    larger than MAX_BYTES, not JSON), or whose runtime is not one gitfurl would write, gives
    Record.problem ("runtime record not usable: ..."); its runtime is then not used, and
    gitfurl's logs are not looked at instead."""
    path = record_path(name, env)
    raw = prefsfile.read_json(path, MAX_BYTES)
    if raw is None or not isinstance(raw, dict):
        if raw is None and not os.path.lexists(path):
            return Record()
        return Record(problem=f"{UNUSABLE}: {path} is not a regular JSON file of at most "
                              f"{MAX_BYTES // 1024} KiB (a link, too large or malformed)")
    if raw.get("prefix") != str(prefix_path(name, env)):
        return Record()  # another games folder's prefix of that name
    runtime = program = problem = None
    rt = raw.get("runtime")
    if isinstance(rt, dict) and rt.get("kind") in ("wine", "proton") \
            and _record_tool_ok(rt["kind"], rt.get("tool")):
        runtime = Runtime(rt["kind"], rt["tool"], _clean_text(rt.get("version"), 200),
                          _clean_text(rt.get("proton_path")), _clean_text(rt.get("how"), 80) or "",
                          _clean_text(rt.get("when"), 40) or "")
    elif isinstance(rt, dict):
        problem = (f"{UNUSABLE}: the recorded tool {_shown(rt.get('tool'))} is not an absolute "
                   "path to wine or wine64 (or to umu-run for Proton)")
    elif rt is not None:
        problem = f"{UNUSABLE}: its runtime entry is malformed"
    pg = raw.get("program")
    if isinstance(pg, dict) and _clean_rel(pg.get("path")):
        program = Program(pg["path"], _clean_text(pg.get("when"), 40) or "")
    return Record(runtime, program, problem)


def _write(name: str, env, **parts) -> None:
    _no_linked_folder(env)
    raw = _read(name, env)
    raw.update(parts)
    raw["prefix"] = str(prefix_path(name, env))
    prefsfile.write_json(record_path(name, env), raw, prefix=".prefix-record-")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def record_runtime(name: str, tool: str, how: str, *, prefix: Path | None = None,
                   proton_path: str | None = None, version: str | None = None,
                   env=None) -> str | None:
    """Record the runtime gitfurl just used for prefix `name` at `prefix` (the path the run
    used). Returns None, or why it was not written (never raises: a record is not worth
    failing a run for). Nothing is written when `prefix` is not the prefix of that name in the
    current games folder: the record would be bound to another folder."""
    kind = "proton" if os.path.basename(tool) == "umu-run" or proton_path else "wine"
    entry = {"kind": kind, "tool": str(tool), "version": version, "how": how, "when": _now()}
    if kind == "proton":
        entry["proton_path"] = proton_path
    try:
        here = prefix_path(name, env)
    except ValueError as exc:
        return f"the runtime record was not written: {exc}"
    if prefix is not None and str(Path(prefix)) != str(here):
        return (f"the runtime record was not written: {prefix} is not the prefix {name} of "
                f"the current games folder ({here})")
    try:
        _write(name, env, runtime=entry)
    except (OSError, ValueError) as exc:
        return f"the runtime record was not written: {exc}"
    return None


def forget(name: str, env=None) -> Path | None:
    """Remove the record of prefix `name` (after the prefix was deleted). Returns the removed
    file, or None when there was none. A link in place of the file is removed as a link;
    a linked prefix-records folder is refused (prefsfile.SymlinkRefused, an OSError)."""
    path = record_path(name, env)
    _no_linked_folder(env)
    try:
        path.unlink()
    except FileNotFoundError:
        return None
    return path


def existing(name: str, env=None) -> Path | None:
    """The record file of prefix `name` when it is this games folder's prefix's, else None."""
    return record_path(name, env) if _read(name, env) else None


# --- the program ---------------------------------------------------------------------------

def windows_path(rel: str) -> str:
    """drive_c-relative 'Games/X/x.exe' as Wine sees it: 'C:\\Games\\X\\x.exe'."""
    return "C:\\" + rel.replace("/", "\\")


class Programs(list):
    """list_programs' result: (drive_c-relative path, size) pairs. `truncated` is True when
    gitfurl stopped looking (`limit` .exe files, `max_entries` folder entries or
    `max_seconds`) before it had looked everywhere, so more .exe files may be there."""

    truncated = False


def list_programs(prefix: Path, limit: int = MAX_LISTED, max_entries: int = MAX_ENTRIES,
                  max_seconds: float = MAX_SECONDS, clock=time.monotonic) -> Programs:
    """The .exe files under the prefix's drive_c as (drive_c-relative path, size), sorted by
    path. Names and metadata only (lstat); links (to files or folders) are skipped and never
    followed; drive_c/windows (Wine's own programs) is left out. Folders are looked at level
    by level (the shallower ones first); see Programs.truncated."""
    found = Programs()
    root = Path(prefix) / "drive_c"
    try:
        if not stat.S_ISDIR(os.lstat(root).st_mode):
            return found
    except OSError:
        return found
    out: list[tuple[str, int]] = []
    seen = 0
    queue: deque[tuple[Path, str, int]] = deque([(root, "", 0)])
    deadline = clock() + max_seconds  # checked before each folder
    while queue and len(out) < limit and seen < max_entries and clock() < deadline:
        folder, rel, depth = queue.popleft()
        try:
            with os.scandir(folder) as it:
                entries = list(it)
        except OSError:
            continue
        for e in entries:
            seen += 1
            sub = f"{rel}/{e.name}" if rel else e.name
            try:
                if e.is_symlink():
                    continue
                if e.is_dir(follow_symlinks=False):
                    if depth < MAX_DEPTH and not (not rel and e.name.lower() in SKIP_TOP):
                        queue.append((Path(e.path), sub, depth + 1))
                elif e.is_file(follow_symlinks=False) and e.name.lower().endswith(".exe"):
                    out.append((sub, e.stat(follow_symlinks=False).st_size))
            except OSError:
                continue
    found.extend(sorted(out[:limit], key=lambda t: t[0].lower()))
    found.truncated = len(out) > limit or bool(queue)
    return found


def guess(programs: list[tuple[str, int]]) -> str | None:
    """A suggestion only (shown, never chosen): the largest .exe whose name does not look
    like a setup, an uninstaller or a redistributable (the same rules as changes.py)."""
    from gitfurl.changes import _JUNK, _SKIP_DIRS

    best = None
    for rel, size in programs:
        padded = "/" + rel.lower()
        if any(f"/{d}/" in padded for d in _SKIP_DIRS) or "/temp/" in padded:
            continue
        if _JUNK.search(rel.rsplit("/", 1)[-1]):
            continue
        if best is None or size > best[1]:
            best = (rel, size)
    return best[0] if best else None


def _check_program(prefix: Path, rel: str) -> None:
    """Raise RecordRefused unless drive_c/`rel` is a regular .exe reached with no link on
    the way, in a prefix without the incomplete marker."""
    from gitfurl.prefixes import incomplete_marker

    if _clean_rel(rel) is None:
        raise RecordRefused("not a .exe path inside the prefix's drive_c")
    if incomplete_marker(prefix) is not None:
        raise RecordRefused("the prefix is marked incomplete")
    here = Path(prefix)
    for part in ["drive_c", *rel.split("/")]:
        here = here / part
        try:
            st = os.lstat(here)
        except OSError as exc:
            raise RecordRefused(f"{here} is not there ({exc.strerror})") from None
        if stat.S_ISLNK(st.st_mode):
            raise RecordRefused(f"{here} is a link; gitfurl does not follow links there")
    if not stat.S_ISREG(st.st_mode):
        raise RecordRefused(f"{here} is not a regular file")


def choose_program(name: str, rel: str, env=None) -> Program:
    """Save the user's choice of program for prefix `name`. Raises RecordRefused (nothing
    saved) when it is not a regular .exe in the prefix's drive_c, or OSError on a write
    failure."""
    prefix = prefix_path(name, env)
    _check_program(prefix, rel)
    when = _now()
    _write(name, env, program={"path": rel, "when": when})
    return Program(rel, when)


# --- the start command (text only; nothing is started) ---------------------------------------

@dataclass(frozen=True)
class StartCommand:
    argv: list[str]
    env: dict[str, str]
    notes: list[str]

    def text(self) -> str:
        """The command line for a POSIX shell, every part quoted (shlex.quote)."""
        env = [f"{k}={shlex.quote(v)}" for k, v in self.env.items()]
        return " ".join(env + [shlex.quote(a) for a in self.argv])


def _read_head(path: Path) -> str | None:
    """The first LOG_HEAD bytes of a regular file, opened without following a link."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = os.read(fd, LOG_HEAD)
    except OSError:
        return None
    finally:
        os.close(fd)
    return data.decode("utf-8", errors="replace")


def _tool_kind(tool) -> str | None:
    if not isinstance(tool, str) or _clean_text(tool) is None:
        return None
    base = os.path.basename(tool)
    if base == "umu-run":
        return "proton"
    if base in ("wine", "wine64") and os.path.isabs(tool):
        return "wine"
    return None


def _from_events(text: str, prefix: str) -> tuple[str, str] | None:
    for line in text.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("event") == "start" and ev.get("prefix") == prefix:
            kind = _tool_kind(ev.get("wine"))
            return (kind, ev["wine"]) if kind else None
    return None


def _from_log(text: str, prefix: str) -> tuple[str, str] | None:
    head = text.split("\n---\n", 1)[0].splitlines()
    if f"prefix: {prefix}" not in head:
        return None
    command = next((ln[len("command: "):] for ln in head if ln.startswith("command: ")), None)
    try:
        argv = shlex.split(command) if command else []
    except ValueError:
        return None
    umu = [a for a in argv if os.path.basename(a) == "umu-run"]
    if umu:
        return ("proton", umu[0])
    # the program itself comes after the last "--" (memory scope, portable sandbox)
    rest = argv[len(argv) - argv[::-1].index("--"):] if "--" in argv else argv
    if rest and _tool_kind(rest[0]) == "wine":
        return ("wine", rest[0])
    return None


def runtime_from_logs(name: str, env=None) -> Runtime | None:
    """For a prefix without a runtime record: the runtime named in gitfurl's own newest log
    of a run in this prefix (its path must match), or None. Reads at most MAX_LOGS files of
    gitfurl's log folder, LOG_HEAD bytes each, without following links; runs nothing."""
    from gitfurl.runner import logs_root

    prefix = str(prefix_path(name, env))
    log_dir = logs_root(env)
    pattern = re.compile(re.escape(validate_prefix_name(name))
                         + r"-(\d{8}-\d{6})\.(events\.jsonl|log)")
    try:
        names = os.listdir(log_dir)
    except OSError:
        return None
    found = []
    for fname in names:
        m = pattern.fullmatch(fname)
        if m:  # newest first; for one run the event log before the plain log
            found.append((m[1], m[2] == "events.jsonl", fname))
    for _stamp, is_events, fname in sorted(found, reverse=True)[:MAX_LOGS]:
        text = _read_head(log_dir / fname)
        if text is None:
            continue
        hit = _from_events(text, prefix) if is_events else _from_log(text, prefix)
        if hit:
            return Runtime(hit[0], hit[1], source=fname)
    return None


def known_runtime(name: str, env=None) -> Runtime | None:
    """The recorded runtime of prefix `name`, else the one gitfurl's own logs name for it
    (Runtime.source set), else None (also when the record is not usable)."""
    record = load(name, env)
    if record.problem:
        return None
    return record.runtime or runtime_from_logs(name, env)


def _tool_missing(tool: str, env=None) -> str | None:
    """Why the wine `tool` cannot be used: it must be a file that is there and executable
    (os.access; nothing is run). The bare word `wine` is looked up on PATH."""
    path = tool
    if tool == "wine":
        path = shutil.which(tool, path=(os.environ if env is None else env).get("PATH"))
    if path and os.path.isfile(path) and os.access(path, os.X_OK):
        return None
    where = " on PATH" if tool == "wine" else ""
    return f"{tool} is not there{where} or not executable"


def usable_runtime(name: str, env=None) -> tuple[Runtime | None, str | None]:
    """(runtime, why a start command cannot use it). The runtime is the recorded one or the
    one gitfurl's logs name (None when neither or when the record is not usable); why is None
    when it can be used, for a Proton runtime and for no runtime at all."""
    record = load(name, env)
    if record.problem:
        return None, record.problem
    runtime = record.runtime or runtime_from_logs(name, env)
    if runtime is None or runtime.kind == "proton":
        return runtime, None
    missing = _tool_missing(runtime.tool, env)
    if missing is None:
        return runtime, None
    if runtime.source:
        return runtime, f"the wine path taken from gitfurl's log {runtime.source}: {missing}"
    return runtime, f"{UNUSABLE}: {missing}"


def start_command(name: str, env=None) -> StartCommand:
    """The command that would start the chosen program in prefix `name` with its recorded
    runtime (or, without a record, the one gitfurl's logs name). Raises RecordRefused when no
    program is chosen, for a Proton prefix, when the runtime is not known (`wine` is never
    guessed), when the record is not usable, or when the wine path is not there or not
    executable (checked with os.access). Nothing is run."""
    record = load(name, env)
    runtime, why = usable_runtime(name, env)
    if runtime is not None and runtime.kind == "proton":
        raise RecordRefused(f"start command: {PROTON_NOT_YET}")
    if record.problem:  # before "no program": an unreadable record hides the choice too
        raise RecordRefused(f"{record.problem}, so no start command is given")
    if record.program is None:
        raise RecordRefused(NO_PROGRAM)
    if why:
        raise RecordRefused(f"{why}, so no start command is given")
    if runtime is None:
        raise RecordRefused(NO_RUNTIME)
    notes = []
    if runtime.source:
        notes.append(f"{NOT_RECORDED}: the wine path is taken from gitfurl's log "
                     f"{runtime.source}")
    return StartCommand([runtime.tool, record.program.windows()],
                        {"WINEPREFIX": str(prefix_path(name, env)),
                         "WINEDLLOVERRIDES": MENU_BUILDER_OFF},
                        notes)


def runtime_line(name: str, env=None) -> str:
    runtime, why = usable_runtime(name, env)
    if runtime is None:
        return why or NOT_RECORDED
    return f"{runtime.line()} ({why})" if why else runtime.line()
