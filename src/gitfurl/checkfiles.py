"""Check files: compare the files a native unpack wrote with the record gitfurl kept of them.

The record ("file record") is written by the native route while it unpacks (Recorder, given
to extract.extract): one file per unpack in gitfurl's log folder (logs/ in the portable
folder in portable mode), named `<prefix>-<stamp>.files.jsonl` like the run's log, mode 0600,
created new (O_EXCL, never through a link). It is JSON Lines:

    {"schema": "gitfurl.files/1", "prefix": ..., "prefix_path": ..., "prefix_id": [dev, inode],
     "destination": "<the folder on disk>", "target": "C:\\\\Games\\\\...", "checksum": "crc32"}
    {"path": "Data/a.bin", "size": 123, "crc32": "1A2B3C4D"}      one line per file written
    {"end": {"files": 1, "complete": true}}                         when the unpack ended

`path` is relative to the destination, with "/" between folders. `crc32` is zlib's CRC-32 of
the bytes as they were written, computed while writing (for an archive with another CRC-32
variant it is computed beside that one). Only files that were written completely and kept are
listed: a file removed again for a CRC-32 mismatch, or one cut short by Stop, is not.

check() reads the records of one prefix and re-reads each listed file (read-only, O_NOATIME
when allowed, no link followed on the way), comparing its size and CRC-32. It reports counts
and the relative paths of files that changed or are missing; it reads nothing but the bytes
it hashes, and never looks at other files in the destination (files added since are not
counted). Stop (a cancel flag) is checked between files and between chunks of a large file.

A record belongs to the prefix folder it was made in (its device and inode number): records
of an earlier prefix of the same name are left aside. When one destination has several
records (it was deleted and unpacked again), only the newest is used; an older record whose
folder is gone, when a newer one went to another folder, is left aside.

Nothing in a record is trusted beyond what is checked: its destination must be the prefix
folder or below it (as written and with links resolved; otherwise the record is refused and
nothing is read) and is opened from the prefix without following a link; a file line must be
a plain relative path (else it is counted "unreadable", as is a line over LINE_MAX). "All
match" (status 0) needs every listed file to match, no unreadable line, an end line that
agrees with the lines, and a finished unpack.

The Wine/Proton route keeps no record: Setup wrote the files, so gitfurl does not know them.

Nothing here runs a program, uses the network, or creates or deletes a file, except the
record itself, written by Recorder during an approved unpack.
"""
from __future__ import annotations

import errno
import json
import os
import re
import stat
import zlib
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA = "gitfurl.files/1"
SUFFIX = ".files.jsonl"
CHUNK = 1 << 20
LISTED_MAX = 10_000  # changed or missing paths kept in a result (the counts are exact)
RECORDS_MAX = 64  # records of one prefix read
TAIL_BYTES = 4096  # read from the end of a record to find its end line
LINE_MAX = 64 * 1024  # a longer record line is read past and counted as unreadable
PARTS_MAX = 64  # folders and file name in one record path; a deeper path is unreadable
DIR_CACHE = 64

EMPTY = "The record lists no files."
NO_RECORD = ("gitfurl has no record of these files (installed by Setup, or before this "
             "version)")
NOT_LOOKED = ("Only the files gitfurl wrote are checked; files added since are not looked at, "
              "and nothing was changed.")

_NAME = re.compile(r"(?P<p>.+)-(?P<s>\d{8}-\d{6})(?:-(?P<n>\d))?" + re.escape(SUFFIX))


class _Stopped(Exception):
    pass


# --- writing the record (during an approved native unpack) ---------------------------------

class Recorder:
    """Writes one unpack's record beside its log: `stem` is the log's path without ".log".
    Nothing is written before begin(); a record that cannot be written is noted in `problem`
    and the unpack goes on without it."""

    def __init__(self, stem: Path, prefix_name: str, prefix: Path):
        self.path = Path(f"{stem}{SUFFIX}")
        self.prefix_name, self.prefix = prefix_name, Path(prefix)
        self.problem: str | None = None
        self.files = 0
        self._fh = None

    def begin(self, dest: Path, target: str) -> None:
        try:
            st = os.stat(self.prefix)
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                         | os.O_CLOEXEC, 0o600)
            self._fh = os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape")
            self._line({"schema": SCHEMA, "prefix": self.prefix_name,
                        "prefix_path": str(self.prefix), "prefix_id": [st.st_dev, st.st_ino],
                        "destination": str(dest), "target": target, "checksum": "crc32"})
        except OSError as exc:
            self._fail(exc)

    def add(self, parts, name: str, size: int, crc: int) -> None:
        if self._fh is None:
            return
        try:
            self._line({"path": "/".join([*parts, name]), "size": size,
                        "crc32": f"{crc & 0xFFFFFFFF:08X}"})
            self.files += 1
        except OSError as exc:
            self._fail(exc)

    def finish(self, complete: bool) -> None:
        if self._fh is None:
            return
        try:
            self._line({"end": {"files": self.files, "complete": bool(complete)}})
            self._fh.close()
        except OSError as exc:
            self._fail(exc)
        self._fh = None

    def _line(self, obj: dict) -> None:
        self._fh.write(json.dumps(obj, ensure_ascii=True) + "\n")

    def _fail(self, exc: OSError) -> None:
        self.problem = f"the file record could not be written ({exc.strerror or exc})"
        if self._fh is not None:
            try:
                self._fh.close()
            except OSError:
                pass
        self._fh = None

    def log_line(self) -> str:
        if self.problem:
            return self.problem
        return f"file record (for Check files): {self.path} ({self.files} files)"


# --- reading records -------------------------------------------------------------------------

class RecordUnreadable(Exception):
    """A record whose name is a record's but whose content cannot be used."""


@dataclass
class Record:
    path: Path
    stamp: str
    destination: Path
    target: str
    prefix_id: tuple[int, int] | None
    files: int | None  # from the end line; None when it is missing or not a number
    complete: bool


def _open_read(path: Path) -> int:
    return os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)


def _lines(fh):
    """The file's lines as bytes, each at most LINE_MAX; a longer one is read past (in
    pieces, never held whole) and given as None."""
    while True:
        raw = fh.readline(LINE_MAX + 1)
        if not raw:
            return
        if len(raw) > LINE_MAX and not raw.endswith(b"\n"):
            while True:  # the rest of the over-long line
                more = fh.readline(LINE_MAX)
                if not more or more.endswith(b"\n"):
                    break
            yield None
            continue
        yield raw


def _json(raw):
    try:
        return json.loads(raw)
    except (ValueError, TypeError, OverflowError, RecursionError):
        return None


def _read_record(path: Path, stamp: str) -> Record:
    """The record's header and end line. Raises RecordUnreadable."""
    try:
        fd = _open_read(path)
    except OSError as exc:
        raise RecordUnreadable(exc.strerror or str(exc)) from None
    try:
        with os.fdopen(fd, "rb") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                raise RecordUnreadable("not a file")
            first = next(_lines(fh), None)
            head = _json(first) if first is not None else None
            size = os.fstat(fh.fileno()).st_size
            fh.seek(max(0, size - TAIL_BYTES))
            tail = fh.read(TAIL_BYTES).splitlines()
    except OSError as exc:
        raise RecordUnreadable(exc.strerror or str(exc)) from None
    if not isinstance(head, dict) or head.get("schema") != SCHEMA or \
            not isinstance(head.get("destination"), str) or \
            not os.path.isabs(head["destination"]) or "\0" in head["destination"]:
        raise RecordUnreadable("its first line is not a file record's")
    last = _json(tail[-1]) if tail else None
    end = last.get("end") if isinstance(last, dict) else None
    files = end.get("files") if isinstance(end, dict) else None
    if not isinstance(files, int) or isinstance(files, bool) or files < 0:
        files = None
    pid = head.get("prefix_id")
    pid = tuple(pid) if isinstance(pid, list) and len(pid) == 2 and \
        all(isinstance(v, int) for v in pid) else None
    return Record(path, stamp, Path(head["destination"]), str(head.get("target", "")), pid,
                  files, isinstance(end, dict) and end.get("complete") is True)


def records(log_dir: Path, prefix_name: str) -> tuple[list[Record], list[tuple[Path, str]]]:
    """The records of `prefix_name` in `log_dir`, oldest first, and the files named like
    one that could not be read (path, why)."""
    found = []
    try:
        names = os.listdir(log_dir)
    except OSError:
        return [], []
    for name in names:
        m = _NAME.fullmatch(name)
        if m is None or m["p"] != prefix_name:
            continue
        found.append((m["s"], int(m["n"] or 1), name))
    out, bad = [], []
    for stamp, _n, name in sorted(found)[-RECORDS_MAX:]:
        try:
            out.append(_read_record(Path(log_dir) / name, stamp))
        except RecordUnreadable as exc:
            bad.append((Path(log_dir) / name, str(exc)))
    return out, bad


def _entry(obj):
    """(path, size, crc32) of a file line, "end" for the end line, or None (unreadable)."""
    if not isinstance(obj, dict):
        return None
    if set(obj) == {"end"}:
        return "end"
    rel, size, crc = obj.get("path"), obj.get("size"), obj.get("crc32")
    if not isinstance(rel, str) or not isinstance(size, int) or isinstance(size, bool) \
            or size < 0 or not isinstance(crc, str) or not re.fullmatch(r"[0-9A-Fa-f]{8}", crc):
        return None
    parts = rel.split("/")
    if rel.startswith("/") or "\0" in rel or "\\" in rel or len(parts) > PARTS_MAX or \
            any(part in ("", ".", "..") for part in parts):
        return None  # not a relative path below the destination: never followed
    try:
        os.fsencode(rel)  # a lone surrogate that is not an undecodable byte
    except (UnicodeError, ValueError):
        return None
    return rel, size, int(crc, 16)


def _entries(rec: Record):
    """Each line after the header: (path, size, crc32), or None for an unreadable line. The
    end line is left out. Raises OSError when the record cannot be read."""
    fd = _open_read(rec.path)
    with os.fdopen(fd, "rb") as fh:
        lines = _lines(fh)
        next(lines, None)
        for raw in lines:
            if raw is not None and not raw.strip():
                continue
            got = _entry(_json(raw)) if raw is not None else None
            if got != "end":
                yield got


# --- the check ------------------------------------------------------------------------------

@dataclass
class CheckResult:
    prefix_name: str
    prefix: Path | None
    used: list[Record] = field(default_factory=list)
    total: int = 0  # distinct files listed in the records used
    checked: int = 0
    matched: int = 0
    changed: list[tuple[str, str]] = field(default_factory=list)  # (path, why), capped
    missing: list[str] = field(default_factory=list)  # capped
    changed_count: int = 0
    missing_count: int = 0
    unreadable: int = 0  # record lines that could not be used
    duplicates: int = 0  # file lines for a path already listed (each path counts once)
    short: list[str] = field(default_factory=list)  # records whose end line does not agree
    stopped: bool = False
    notes: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def has_record(self) -> bool:
        return bool(self.used)

    @property
    def incomplete(self) -> bool:
        return any(not r.complete for r in self.used)

    @property
    def status(self) -> int:
        """0 every file listed matches and the records are whole and from finished unpacks;
        1 otherwise; 2 nothing to check (no record, one that lists no files or cannot be used, no such
        prefix); 130 stopped."""
        if self.error:
            return 2
        if self.stopped:
            return 130
        if not self.used:
            return 2
        if self.changed_count or self.missing_count or self.unreadable or self.short or \
                self.incomplete or self.matched < self.total:
            return 1
        if self.empty:
            return 2  # nothing to check: no file to confirm
        return 0

    @property
    def empty(self) -> bool:
        """The records list no file at all (and no line was unreadable)."""
        return bool(self.used) and self.total == 0 and not self.unreadable and \
            not self.duplicates

    def summary(self) -> str:
        if self.error:
            return self.error
        if self.stopped and not self.used:
            return "Stopped before any file was checked."
        if not self.used:
            return NO_RECORD + "."
        return " ".join([self.headline(), *self.problems()])

    def headline(self) -> str:
        """The counts, as one sentence (summary() adds problems())."""
        if self.empty and not self.stopped:
            return EMPTY
        head = (f"{self.matched} of {self.total} files match; {self.changed_count} changed; "
                f"{self.missing_count} missing.")
        if self.stopped:
            return f"Stopped after {self.checked} of {self.total} files: " + head
        return head

    def problems(self) -> list[str]:
        """Why the record itself cannot vouch for every file, one sentence each."""
        out = []
        if self.unreadable:
            out.append(f"{self.unreadable} line(s) of the record could not be read.")
        if self.short:
            out.append("The record has lost lines (its end line counts more or fewer files).")
        if self.incomplete:
            out.append("That unpack did not finish, so the record lists only the files "
                       "written before it ended.")
        return out

    def lines(self) -> list[str]:
        """The changed and missing paths, then where each record points, then the notes."""
        from gitfurl.detect import clean

        out = []
        for path, why in self.changed:
            out.append(f"changed: {clean(path, 300)} ({why})")
        if self.changed_count > len(self.changed):
            out.append(f"changed: and {self.changed_count - len(self.changed)} more")
        for path in self.missing:
            out.append(f"missing: {clean(path, 300)}")
        if self.missing_count > len(self.missing):
            out.append(f"missing: and {self.missing_count - len(self.missing)} more")
        if self.unreadable:
            out.append(f"unreadable: {self.unreadable} line(s) of the record (not a file line "
                       "gitfurl writes, or longer than 64 KiB); those files were not checked")
        for name in self.short:
            out.append(f"incomplete record: {name}")
        if self.duplicates:
            out.append(f"note: {self.duplicates} file line(s) repeat a path; each path was "
                       "counted once")
        for rec in self.used:
            out.append(f"record: {clean(rec.target, 300)} ({clean(str(rec.destination), 300)}), "
                       f"unpack of {_stamp_text(rec.stamp)}"
                       + ("" if rec.complete else "; that unpack did not finish, so the record "
                          "lists only the files written before it ended"))
        out.extend(self.notes)
        return out


def _stamp_text(stamp: str) -> str:
    d, t = stamp.split("-")
    return f"{d[:4]}-{d[4:6]}-{d[6:]} {t[:2]}:{t[2:4]}:{t[4:]}"


class _Dirs:
    """Folders below one destination, opened without following a link, a few kept open."""

    def __init__(self, root: int):
        self.root = root
        self.open: dict[tuple[str, ...], int] = {}

    def fd(self, parts: tuple[str, ...]) -> int:
        if not parts:
            return self.root
        if parts in self.open:
            return self.open[parts]
        parent = self.fd(parts[:-1])
        fd = _open_dir(parent, parts[-1])
        if len(self.open) >= DIR_CACHE:
            self.close()  # the parent is no longer needed once the child is open
        self.open[parts] = fd
        return fd

    def close(self) -> None:
        for fd in self.open.values():
            os.close(fd)
        self.open.clear()


def _open_dir(parent: int, name: str) -> int:
    """A folder below `parent`, never through a link (a link raises ELOOP)."""
    try:
        return os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                       dir_fd=parent)
    except NotADirectoryError:  # a file, or a link (O_NOFOLLOW with O_DIRECTORY)
        if stat.S_ISLNK(os.stat(name, dir_fd=parent, follow_symlinks=False).st_mode):
            raise OSError(errno.ELOOP, "a link") from None
        raise


_NOATIME = getattr(os, "O_NOATIME", 0)


def _open_file(dirfd: int, name: str) -> int:
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
    if _NOATIME:
        try:
            return os.open(name, flags | _NOATIME, dir_fd=dirfd)
        except PermissionError:
            pass
    return os.open(name, flags, dir_fd=dirfd)


def _check_one(dirs: _Dirs, rel: str, size: int, crc: int, stop) -> str | None:
    """None when the file matches, "missing", or why it changed."""
    parts = tuple(rel.split("/"))
    try:
        fd = _open_file(dirs.fd(parts[:-1]), parts[-1])
    except (FileNotFoundError, NotADirectoryError):
        return "missing"
    except OSError as exc:
        if exc.errno == errno.ELOOP:  # a link where the file or a folder was
            return "now a link"
        return f"could not be read: {exc.strerror or exc}"
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return "not a file"
        if st.st_size != size:
            return f"size {st.st_size}, was {size}"
        got = 0
        while True:
            stop()
            piece = os.read(fd, CHUNK)
            if not piece:
                break
            got = zlib.crc32(piece, got)
        return None if got == crc else "content differs"
    except OSError as exc:
        return f"could not be read: {exc.strerror or exc}"
    finally:
        os.close(fd)


def below_prefix(dest: Path, prefix: Path) -> tuple[str, ...] | None:
    """The destination's parts below the prefix folder, or None when it is not the prefix or
    below it, as written (no '..') and once links are resolved."""
    try:  # a name that cannot be a file name here (a lone surrogate) is refused too
        norm = os.path.normpath(str(dest))
        if norm != str(dest).rstrip("/") or not os.path.isabs(norm):
            return None
        rel = Path(norm).relative_to(Path(os.path.normpath(str(prefix))))
        real, real_prefix = os.path.realpath(norm), os.path.realpath(prefix)
        if os.path.commonpath([real, real_prefix]) != real_prefix:
            return None
    except (ValueError, OSError):  # UnicodeEncodeError is a ValueError
        return None
    return rel.parts


def _open_dest(prefix: Path, parts: tuple[str, ...]) -> int | None:
    """The destination's fd, walked from the prefix folder without following a link; None
    when it is gone. Raises OSError (ELOOP for a link on the way)."""
    fd = os.open(prefix, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        for part in parts:
            try:
                nxt = _open_dir(fd, part)
            except (FileNotFoundError, NotADirectoryError):
                return None
            os.close(fd)
            fd = nxt
        out, fd = fd, None
        return out
    finally:
        if fd is not None:
            os.close(fd)


def _gone(prefix: Path, parts: tuple[str, ...]) -> bool:
    try:
        fd = _open_dest(prefix, parts)
    except OSError:
        return False
    if fd is None:
        return True
    os.close(fd)
    return False


def check(prefix_name: str, env=None, cancel=None, on_progress=None,
          log_dir: Path | None = None) -> CheckResult:
    """Check the files the native route wrote into `prefix_name`. Read-only.
    `on_progress(checked, total)` is called after each file (on this thread). Ctrl-C (or the
    cancel flag) gives a stopped result, never an exception."""
    from gitfurl.prefixes import prefix_path

    prefix = prefix_path(prefix_name, env)
    res = CheckResult(prefix_name, prefix)
    try:
        _check(res, prefix, env, cancel, on_progress, log_dir)
    except (_Stopped, KeyboardInterrupt):
        res.stopped = True
    except RecordUnreadable as exc:
        res.error = f"the file record could not be read: {exc}"
    if not res.error:
        res.notes.append(NOT_LOOKED)
    return res


def _check(res: CheckResult, prefix: Path, env, cancel, on_progress, log_dir) -> None:
    from gitfurl.detect import clean
    from gitfurl.runner import logs_root

    def stop():
        if cancel is not None and cancel.is_set():
            raise _Stopped

    try:
        pst = os.stat(prefix)
    except OSError:
        res.error = f"there is no prefix {res.prefix_name} in the games folder ({prefix})"
        return
    log_dir = logs_root(env) if log_dir is None else Path(log_dir)
    found, bad = records(log_dir, res.prefix_name)
    stop()
    mine = [r for r in found if r.prefix_id == (pst.st_dev, pst.st_ino)]
    if len(found) > len(mine):
        res.notes.append(f"{len(found) - len(mine)} record(s) of an earlier prefix with this "
                         "name were left aside")
    if bad and not mine:
        path, why = bad[-1]
        raise RecordUnreadable(f"{path.name} ({why})")
    for path, why in bad:
        res.notes.append(f"a file record could not be read and was left aside: {path.name} "
                         f"({why})")
    newest: dict[Path, Record] = {}
    for rec in mine:  # oldest first: a later record of the same destination replaces it
        newest[Path(os.path.normpath(str(rec.destination)))] = rec
    used = sorted(newest.values(), key=lambda r: r.stamp)
    where: dict[str, tuple[str, ...]] = {}
    for rec in used:
        parts = below_prefix(rec.destination, prefix)
        if parts is None:
            raise RecordUnreadable(f"{rec.path.name} names a folder outside the prefix "
                                   f"({clean(str(rec.destination), 200)}); nothing was read "
                                   "there")
        where[rec.stamp + str(rec.path)] = parts
    # An older unpack whose folder is gone, when a newer one went to another folder: left aside.
    kept = []
    for i, rec in enumerate(used):
        if i < len(used) - 1 and _gone(prefix, where[rec.stamp + str(rec.path)]):
            res.notes.append(f"the record of {clean(rec.target, 200)} (unpack of "
                             f"{_stamp_text(rec.stamp)}) was left aside: that folder is gone "
                             "and a newer unpack went to another folder")
            continue
        kept.append(rec)
    res.used = kept
    if not res.used:
        return
    for rec in res.used:  # a first pass: how many files, for the progress
        stop()
        n = 0
        try:
            for got in _entries(rec):
                n += 1
                if got is not None:
                    res.total += 1
        except OSError as exc:
            raise RecordUnreadable(f"{rec.path.name} ({exc.strerror or exc})") from None
        if rec.files is None or rec.files != n:
            res.short.append(f"{rec.path.name}: the end line counts "
                             f"{'no number of' if rec.files is None else rec.files} files, "
                             f"the record lists {n}")
    for rec in res.used:
        stop()
        try:
            root = _open_dest(prefix, where[rec.stamp + str(rec.path)])
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise RecordUnreadable(f"a folder on the way to {clean(rec.target, 200)} is now "
                                       "a link; gitfurl does not follow links") from None
            raise RecordUnreadable(f"{clean(rec.target, 200)} could not be opened "
                                   f"({exc.strerror or exc})") from None
        dirs = _Dirs(root) if root is not None else None
        seen: set[str] = set()
        try:
            for got in _entries(rec):
                stop()
                if got is None:
                    res.unreadable += 1
                    continue
                rel, size, crc = got
                if rel in seen:
                    res.duplicates += 1
                    res.total -= 1
                    continue
                seen.add(rel)
                try:
                    why = "missing" if dirs is None else _check_one(dirs, rel, size, crc, stop)
                except RecursionError:  # a fallback: paths are capped at PARTS_MAX parts
                    res.unreadable += 1
                    res.total -= 1
                    continue
                res.checked += 1
                if why is None:
                    res.matched += 1
                elif why == "missing":
                    res.missing_count += 1
                    if len(res.missing) < LISTED_MAX:
                        res.missing.append(rel)
                else:
                    res.changed_count += 1
                    if len(res.changed) < LISTED_MAX:
                        res.changed.append((rel, why))
                if on_progress is not None:
                    on_progress(res.checked, res.total)
        except OSError as exc:
            raise RecordUnreadable(f"{rec.path.name} ({exc.strerror or exc})") from None
        finally:
            if dirs is not None:
                dirs.close()
                os.close(root)


def data(res: CheckResult) -> dict:
    """The result as gitfurl.check/1 (docs/cli.md)."""
    from gitfurl.jsonout import CHECK

    return {"schema": CHECK, "prefix": res.prefix_name,
            "prefix_path": str(res.prefix) if res.prefix else None,
            "has_record": res.has_record,
            "records": [{"file": str(r.path), "destination": str(r.destination),
                         "target": r.target, "stamp": r.stamp, "complete": r.complete}
                        for r in res.used],
            "files": res.total, "checked": res.checked, "matched": res.matched,
            "changed_count": res.changed_count, "missing_count": res.missing_count,
            "unreadable": res.unreadable, "duplicates": res.duplicates,
            "changed": [{"path": p, "why": w} for p, w in res.changed],
            "missing": list(res.missing), "stopped": res.stopped,
            "summary": res.summary(), "notes": [*res.short, *res.notes]}
