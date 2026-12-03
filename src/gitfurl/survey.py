"""Survey a folder of installers: for each one, the route gitfurl would pick and why.

Only the dry run's own planning is used (gitfurl.detect.detect, gitfurl.route.choose_route,
the archives' own indexes through gitfurl.extract and gitfurl.farc). Nothing is installed,
unpacked, created or run, and without `images` nothing but file reads happens.

The installers are the `.exe` files in the folder and up to `depth` levels below it (default
one level, at most DEPTH_MAX). Links inside the selected folder are skipped. Each Row gives
the path relative to the folder, its kind, the result (native, Setup, not recognised, could
not read), one short reason, the bytes to write, the memory estimate, the number of archives,
the methods that keep it from the native route (with their status), and whether an
Inno Setup installer ships its own MD5 list. Installer planning reasons omit archive text.
Disc image errors can include cleaned helper messages. Reports escape undecodable filename
bytes.

Disc images (`.iso`) are listed and skipped, unless `images` is given: then each is attached
read-only the way a single install does (gitfurl.media.AttachedDisc, after the caller's
approval), the Setup on it is planned, and it is detached right after, also after an error,
a time-out or Stop. Attaching runs `udisksctl`, so a caller must show images_plan() and ask
first.

Each installer has a time limit (TIME_LIMIT_S). A planning that takes longer, or fails,
becomes a row ("could not read: ...") and the survey goes on; a planning left behind by the
time limit finishes on its own thread (it only reads). Stop (`cancel`) ends the survey
between installers, and also while one is being planned.
"""

from __future__ import annotations

import os
import stat
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from gitfurl import farc

PREFIX = "survey"  # the prefix name the plans are made for; nothing is created
DEPTH_DEFAULT = 1
DEPTH_MAX = 3
TIME_LIMIT_S = 60.0
GRACE_S = 10.0  # how long a disc image's planning gets to end after the limit or Stop
POLL_S = 0.05  # how often Stop is looked at while one installer is planned
MAX_ENTRIES = 20_000  # folder entries looked at in all
MAX_FOUND = 2000  # installers and disc images listed
TOP_BLOCKING = 5  # blocking methods named in the totals' line

# Row.result
NATIVE = "native"
SETUP = "setup"
NOT_RECOGNISED = "not-recognised"
SKIPPED = "skipped"
ERROR = "error"
RESULT_WORDS = {NATIVE: "native", SETUP: "Setup", NOT_RECOGNISED: "not recognised",
                SKIPPED: "skipped", ERROR: "could not read"}

# Row.kind
INNO = "inno"
FREEARC = "freearc"
UNKNOWN = "unknown"
IMAGE = "disc-image"
KIND_WORDS = {INNO: "Inno", FREEARC: "FreeArc", UNKNOWN: "unknown", IMAGE: "disc image"}

# Blocking.status (farc.METHOD_STATUS's values, where that table exists)
STATUS_SETUP = "needs-setup"
STATUS_PLANNED = "planned"
STATUS_SHORT = {STATUS_SETUP: "needs Setup", STATUS_PLANNED: "planned"}

WHY_NATIVE = "gitfurl can unpack every archive itself; Setup is not needed"
WHY_NOT_RECOGNISED = "not an Inno Setup or FreeArc installer gitfurl recognises"
WHY_NO_ARCHIVES = "no FreeArc archives beside it; Setup unpacks its own files"
WHY_NOT_LINKED = ("the archives beside it are not linked to it (by its script or by name); "
                  "gitfurl leaves the choice to Setup")
WHY_NOT_LISTED = "the archives beside it could not be listed"
WHY_METHODS = "uses a method gitfurl does not decode"
WHY_MODULE = "needs gitfurl's native module, which is not installed"
WHY_INDEX = "an archive's index could not be read (damaged, or a checksum that does not match)"
WHY_NAMES = "an archive holds names gitfurl cannot write safely"
WHY_REFUSED = "gitfurl cannot unpack the archives"
WHY_IMAGE_SKIPPED = "disc image, not attached (use --images)"
WHY_ROOT = "not attached: gitfurl does not attach disc images when run as root"
WHY_TIME = "could not read: the plan took longer than {s:g} s"
DRY_RUN = "Dry run only: nothing was installed, unpacked or run."


class SurveyError(ValueError):
    """The folder itself cannot be surveyed; the text says why."""


@dataclass(frozen=True)
class Blocking:
    name: str  # gitfurl's own spelling (farc.OTHER_NAMES), or farc.KIND_UNKNOWN / KIND_OTHER
    status: str = ""  # STATUS_SETUP, STATUS_PLANNED, or "" for a method gitfurl cannot name

    def text(self) -> str:
        words = STATUS_SHORT.get(self.status, "")
        return f"{self.name} ({words})" if words else self.name


@dataclass
class Row:
    path: str  # relative to the surveyed folder, "/"-separated, as on disk
    source: Path  # the file itself (absolute); "Use this installer" takes it
    result: str
    kind: str = UNKNOWN
    why: str = ""
    write_bytes: int | None = None
    memory: int | None = None
    archives: int | None = None
    blocking: tuple[Blocking, ...] = ()
    md5_list: bool | None = None  # Inno Setup only: the setup ships its own MD5 list
    on_disc: bool = False  # planned on the Setup of an attached disc image
    write_bytes_partial: bool = False

    @property
    def route(self) -> str | None:
        return self.result if self.result in (NATIVE, SETUP) else None

    def detail(self) -> str:
        """The row's second line: why, the blocking methods, and the MD5 list."""
        parts = [self.why]
        if self.blocking:
            parts.append("blocking: " + ", ".join(b.text() for b in self.blocking))
        if self.md5_list:
            parts.append("the setup has its own MD5 list")
        return "; ".join(p for p in parts if p)

    def write_size_text(self) -> str:
        size = size_text(self.write_bytes)
        return "at least " + size if self.write_bytes_partial else size


@dataclass
class Found:
    folder: Path
    installers: list[Path] = field(default_factory=list)
    images: list[Path] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    complete: bool = True

    def shown(self, path: Path) -> str:
        return path.relative_to(self.folder).as_posix()


@dataclass
class Survey:
    folder: Path
    depth: int
    rows: list[Row] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    total: int = 0  # installers (and with images, disc images) to plan
    done: int = 0
    stopped: bool = False
    listing_complete: bool = True
    images_attached: bool = False
    detach_failed: bool = False
    # disc images left attached while their planning still runs (LateDetach); each detaches
    # itself when that planning ends
    pending: list[LateDetach] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        return self.listing_complete and not self.stopped and self.done == self.total

    @property
    def failed_to_detach(self) -> bool:
        return self.detach_failed or any(d.error is not None for d in self.pending)

    def report_notes(self) -> list[str]:
        return self.notes + [d.line() for d in self.pending]

    def wait_pending(self, timeout: float | None = None) -> bool:
        """Wait for the late detaches; True when none is left."""
        end = None if timeout is None else time.monotonic() + timeout
        for p in self.pending:
            p.wait(None if end is None else max(0.0, end - time.monotonic()))
        return all(p.done for p in self.pending)

    def counts(self) -> dict:
        c = Counter(r.result for r in self.rows)
        blocking = Counter()
        for r in self.rows:
            for b in set(r.blocking):
                blocking[b] += 1
        return {
            "installers": sum(1 for r in self.rows if r.result != SKIPPED),
            "native": c[NATIVE], "setup": c[SETUP], "not_recognised": c[NOT_RECOGNISED],
            "could_not_read": c[ERROR], "images_skipped": c[SKIPPED],
            "blocking": [{"name": b.name, "status": b.status, "count": n}
                         for b, n in sorted(blocking.items(), key=lambda i: (-i[1], i[0].name))],
        }


# --- finding the installers ----------------------------------------------------------------

def find(folder, depth: int = DEPTH_DEFAULT) -> Found:
    """The `.exe` files and disc images (`.iso`) in `folder` and up to `depth` levels below it,
    sorted by their path. The selected folder may be a link. Links inside it are skipped. Raises
    SurveyError when the folder itself cannot be read."""
    if not 0 <= depth <= DEPTH_MAX:
        raise SurveyError(f"the depth must be 0 to {DEPTH_MAX}")
    root = Path(os.path.abspath(os.path.expanduser(str(folder))))
    try:
        st = os.stat(root)
    except OSError as exc:
        raise SurveyError(f"the folder could not be read ({exc.strerror})") from exc
    except ValueError as exc:  # an embedded NUL byte
        raise SurveyError("the folder's path cannot be used") from exc
    if not stat.S_ISDIR(st.st_mode):
        raise SurveyError("this is not a folder")
    found = Found(root)
    queue: list[tuple[Path, int]] = [(root, 0)]
    seen = 0
    full = False
    while queue and not full:
        here, level = queue.pop(0)
        try:
            it = os.scandir(here)
        except OSError as exc:
            if here == root:
                raise SurveyError(f"the folder could not be read ({exc.strerror})") from exc
            found.notes.append(f"a folder could not be read: {found.shown(here)} "
                               f"({exc.strerror})")
            found.complete = False
            continue
        subs = []
        with it:
            for e in it:
                seen += 1
                if seen > MAX_ENTRIES:
                    found.notes.append(f"only the first {MAX_ENTRIES:,} folder entries were "
                                       "looked at")
                    full = True
                    found.complete = False
                    break
                try:
                    if e.is_dir(follow_symlinks=False):
                        if level < depth:
                            subs.append(Path(e.path))
                        continue
                    if not e.is_file(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                low = e.name.casefold()
                if not low.endswith((".exe", ".iso")):
                    continue
                if len(found.installers) + len(found.images) == MAX_FOUND:
                    found.notes.append(f"only the first {MAX_FOUND:,} installers and disc "
                                       "images were listed")
                    full = True
                    found.complete = False
                    break
                paths = found.installers if low.endswith(".exe") else found.images
                paths.append(Path(e.path))
        queue.extend((p, level + 1) for p in sorted(subs))
    key = lambda p: found.shown(p).casefold()  # noqa: E731
    found.installers.sort(key=key)
    found.images.sort(key=key)
    return found


# --- one installer -------------------------------------------------------------------------

def method_status(name: str) -> str:
    """A named method's status: farc.method_status where gitfurl has that table, else
    "needs Setup" for every method gitfurl knows of but does not decode."""
    fn = getattr(farc, "method_status", None)
    if fn is not None:
        return fn(name)
    return STATUS_SETUP if name.casefold() in farc.OTHER_NAMES else ""


def _refusal(paths) -> tuple[str, tuple[Blocking, ...]]:
    """Why plan_extract refused these archives, in gitfurl's own short words, and the methods
    that block them. Reads the archives' own indexes again (bounded, as the plan does)."""
    from gitfurl import farc_codecs

    named: set[str] = set()
    unknown = other = module = index = False
    for path in paths:
        try:
            arc = farc.read_archive(path)
        except farc.FarcError:
            index = True
            continue
        for blk in arc.unsupported:
            if blk.method.named:
                named.add(blk.method.named)
            elif blk.method.unknown:
                unknown = True
            else:
                other = True
        if any(farc_codecs.native_missing(b.method) for b in arc.blocks if b.method.supported):
            module = True
        if arc.crc_poly != farc.CRC_STANDARD and not farc.crc_native():
            module = True
    blocking = [Blocking(n, method_status(n)) for n in sorted(named)]
    if unknown:
        blocking.append(Blocking(farc.KIND_UNKNOWN))
    if other and not named:
        blocking.append(Blocking(farc.KIND_OTHER))
    if blocking:
        return WHY_METHODS, tuple(blocking)
    if module:
        return WHY_MODULE, ()
    if index:
        return WHY_INDEX, ()
    return WHY_NAMES, ()


def _is_inno(det) -> bool:
    from gitfurl.detect import CONF_LIKELY

    return any(ev.format == "Inno Setup" and ev.confidence == CONF_LIKELY
               for ev in det.evidence)


def plan_one(path: Path, shown: str) -> Row:
    """One installer's row, from the dry run's own planning. Reads only; never writes, never
    runs anything. Raises only for what the caller turns into a "could not read" row."""
    from gitfurl.detect import detect
    from gitfurl.extract import ExtractRefused, find_archives, md5_list_offered
    from gitfurl.route import ROUTE_NATIVE, choose_route, setup_unpacked

    path = Path(path)
    try:  # the file itself first: its own reason, in a few words
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as exc:
        return Row(shown, path, ERROR, why=f"could not read: {_lower(exc.strerror)}")
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return Row(shown, path, ERROR, why="could not read: not a regular file")
    finally:
        os.close(fd)
    det = detect(path)
    if not det.readable:
        return Row(shown, path, ERROR, why="could not read: the file could not be read")
    inno = _is_inno(det)
    kind = INNO if inno else FREEARC if farc.has_signature(path) else UNKNOWN
    if kind == UNKNOWN:
        return Row(shown, path, NOT_RECOGNISED, kind, WHY_NOT_RECOGNISED)
    md5 = md5_list_offered(path) if inno else None
    choice = choose_route(path, PREFIX, det, "auto")
    if choice.route == ROUTE_NATIVE:
        plan = choice.extract
        return Row(shown, path, NATIVE, kind, WHY_NATIVE, plan.total_size, plan.memory,
                   len(plan.archives), md5_list=md5)
    try:
        paths, _notes = find_archives(path)
    except (ExtractRefused, OSError):
        return Row(shown, path, SETUP, kind, WHY_NOT_LISTED, md5_list=md5)
    first = choice.reasons[1] if len(choice.reasons) > 1 else ""
    blocking: tuple[Blocking, ...] = ()
    if not paths:
        why = WHY_NO_ARCHIVES
    elif first.startswith("the archives cannot be unpacked by gitfurl"):
        why, blocking = _refusal(paths)
    elif any("use --route native" in r for r in choice.reasons):
        why = WHY_NOT_LINKED
    else:
        why = WHY_REFUSED
    unpacked = setup_unpacked(path, det) if paths else None
    return Row(shown, path, SETUP, kind, why, unpacked.total if unpacked else None, None,
               len(paths), blocking, md5,
               write_bytes_partial=unpacked is not None and unpacked.read < unpacked.found)


def _lower(text) -> str:
    text = str(text or "an error")
    return text[:1].lower() + text[1:]


def _error_text(exc: BaseException) -> str:
    """A planning error in a few words of gitfurl's own (an exception's text may quote the
    archive, so it is not shown)."""
    if isinstance(exc, OSError):
        return f"could not read: {_lower(exc.strerror or 'the file could not be read')}"
    if isinstance(exc, MemoryError):
        return "could not read: there was not enough memory"
    return "could not read: the plan could not be made"


def _start(fn) -> tuple[threading.Event, dict]:
    """Run planning on a daemon thread and signal when it can no longer read the disc."""
    box: dict = {}
    finished = threading.Event()

    def work():
        try:
            box["row"] = fn()
        except BaseException as exc:  # noqa: BLE001 - becomes a row
            box["error"] = exc
        finally:
            finished.set()

    threading.Thread(target=work, name="gitfurl-survey-plan", daemon=True).start()
    return finished, box


def _wait(finished: threading.Event, limit: float, cancel) -> str:
    """"done", "time" (the limit passed) or "stopped" (Stop); the thread may still run."""
    deadline = time.monotonic() + limit
    while not finished.is_set():
        if cancel is not None and cancel.is_set():
            return "stopped"
        left = deadline - time.monotonic()
        if left <= 0:
            return "time"
        finished.wait(min(left, POLL_S))
    return "done"


def _timed(fn, limit: float, cancel) -> tuple[str, object]:
    """("row", value), ("error", exception), ("time", None) or ("stopped", None). A planning
    of a file on a local folder that the time limit or Stop leaves behind ends on its own (it
    only reads); a disc image's planning is waited for before the detach (_image_row)."""
    finished, box = _start(fn)
    what = _wait(finished, limit, cancel)
    if what != "done":
        return what, None
    if "error" in box:
        return "error", box["error"]
    return "row", box.get("row")


def _planned(planner, path: Path, shown: str, limit: float, cancel) -> Row | None:
    """The planner's row, or a "could not read" row; None when stopped."""
    what, value = _timed(lambda: planner(path, shown), limit, cancel)
    if what == "stopped":
        return None
    if what == "time":
        return Row(shown, path, ERROR, why=WHY_TIME.format(s=limit))
    if what == "error":
        return Row(shown, path, ERROR, why=_error_text(value))
    return value


# --- the survey ----------------------------------------------------------------------------

def images_plan(found: Found) -> tuple[str, list[str]]:
    """The approval's lead and plan lines for surveying the disc images too."""
    n = len(found.images)
    lead = (f"{n} disc image{'s' if n != 1 else ''} will be attached read-only, one at a time, "
            "so the Setup on each can be planned. Attaching runs udisksctl; each one is "
            "detached right after, also after an error or Stop.")
    lines = [*(f"disc image: {escaped(found.shown(p))}" for p in found.images),
             "attach: a read-only UDisks loop device for the image (udisksctl loop-setup), "
             "mounted read-only (ro,nosuid,nodev); the Setup at the disc's root is planned",
             "detach: gitfurl unmounts it and removes the loop device it made as soon as that "
             "Setup is planned, also after an error, a time-out or Stop",
             "nothing is installed, unpacked or run from the disc; nothing is written to "
             "the image"]
    return lead, lines


class LateDetach:
    """A disc image whose planning did not end within GRACE_S after the time limit, Stop or
    Ctrl-C: it stays attached while that planning may still read from it, and a (non-daemon)
    thread detaches it as soon as the planning ends, so the program also waits for it before
    it exits. No thread is ever killed."""

    def __init__(self, shown: str, disc, planning: threading.Event):
        self.shown, self.disc, self.planning = shown, disc, planning
        self.error: str | None = None  # the detach's own error, if it failed
        self.finished = threading.Event()
        self.thread = threading.Thread(target=self._run, name="gitfurl-survey-detach",
                                       daemon=False)
        self.thread.start()
        _LATE.append(self)

    def _run(self) -> None:
        from gitfurl import media

        self.planning.wait()
        try:
            self.disc.__exit__(None, None, None)
        except Exception as exc:  # noqa: BLE001 - a failed detach must block the next attach
            self.error = media.plain(exc)
        finally:
            self.finished.set()

    @property
    def done(self) -> bool:
        return self.finished.is_set()

    def wait(self, timeout: float | None = None) -> bool:
        if not self.finished.wait(timeout):
            return False
        self.thread.join()
        return True

    def line(self) -> str:
        if not self.done:
            return still_attached(self.shown)
        if self.error is not None:
            return f"{self.shown}: the disc was not detached cleanly: {self.error}"
        return f"{self.shown}: its planning ended and the disc image was detached"


_LATE: list[LateDetach] = []  # every late detach of this process (for Ctrl-C's message)


def late_detaches() -> list[LateDetach]:
    """The late detaches of this process that have not ended yet."""
    return [d for d in _LATE if not d.done]


def still_attached(shown: str) -> str:
    return (f"{shown} is still attached: its planning did not end within {GRACE_S:g} s, and "
            "gitfurl does not detach a disc while something may still read from it. It is "
            "detached as soon as that planning ends (gitfurl waits for it before it exits).")


def _image_row(path: Path, shown: str, planner, limit: float, cancel, probe, attach,
               out: Survey) -> Row | None:
    """The row for one disc image: attached, its Setup planned, then detached, but never
    while its planning may still read from it: after the time limit, Stop or Ctrl-C the
    planning gets GRACE_S to end; if it does not, the image stays attached and a LateDetach
    detaches it when it ends (out.pending, and a note that says so)."""
    from gitfurl import media
    from gitfurl.procgroup import SigintGuard

    try:
        image = probe(path)
    except ValueError as exc:  # DiscError, or a path it cannot use
        return Row(shown, path, ERROR, IMAGE, f"could not read: {_lower(media.plain(exc))}")
    if image is None:
        return Row(shown, path, ERROR, IMAGE,
                   "could not read: not a disc image gitfurl reads (UDF or ISO 9660)")
    disc = None
    try:
        disc = attach(image)
        disc = disc.__enter__() or disc  # it detaches what it attached when this fails
    except media.DiscError as exc:
        text = media.plain(exc)
        out.notes.append(f"{shown}: {text}")
        if getattr(disc, "device", None) is not None:
            out.detach_failed = True
        return Row(shown, path, ERROR, IMAGE, f"the disc image could not be used: {text}")
    out.images_attached = True
    planning, box, what, interrupted = None, {}, "stopped", None
    try:
        with SigintGuard() as guard:
            planning, box = _start(lambda: planner(Path(disc.setup), shown))
        if guard.hits:
            raise KeyboardInterrupt
        what = _wait(planning, limit, cancel)
    except BaseException as exc:  # noqa: BLE001 - Ctrl-C: released below, then raised again
        interrupted = exc
    if planning is not None and not planning.is_set():
        try:
            planning.wait(GRACE_S)  # the planning reads from the disc: never detach under it
        except KeyboardInterrupt as exc:  # a second Ctrl-C: the late detach still follows
            interrupted = interrupted or exc
    detach_error = None
    with SigintGuard() as guard:
        if planning is not None and not planning.is_set():
            out.pending.append(LateDetach(shown, disc, planning))
        else:
            try:
                disc.__exit__(None, None, None)
            except Exception as exc:  # noqa: BLE001 - a failed detach must block the next attach
                out.detach_failed = True
                detach_error = media.plain(exc)
                out.notes.append(f"{shown}: {detach_error}")
                if interrupted is not None or guard.hits:
                    raise media.DiscError(detach_error) from exc
    if interrupted is not None:
        raise interrupted
    if guard.hits:
        raise KeyboardInterrupt
    if what == "stopped":
        return None
    if what == "time":
        row = Row(shown, path, ERROR, IMAGE, WHY_TIME.format(s=limit), on_disc=True)
    elif "error" in box:
        row = Row(shown, path, ERROR, IMAGE, _error_text(box["error"]), on_disc=True)
    else:
        row = box["row"]
        row.source, row.on_disc = path, True
        if row.result != ERROR:  # an error row keeps its "could not read: ..."
            row.why = f"on the disc: {row.why}" if row.why else "on the disc"
    if detach_error is not None:
        row.why += f"; the disc was not detached cleanly: {detach_error}"
    return row


def run(folder, *, depth: int = DEPTH_DEFAULT, images: bool = False,
        time_limit: float = TIME_LIMIT_S, cancel: threading.Event | None = None,
        on_progress=None, on_row=None, on_wait=None, planner=plan_one, probe=None, attach=None,
        found: Found | None = None) -> Survey:
    """Survey `folder` (see the module's text). `on_progress(done, total)` and `on_row(row)`
    are called on this thread, as is `on_wait(note)` before waiting for a late detach.
    `found` is find()'s result when the caller already has it.
    With `images`, the caller must have asked for approval (images_plan). Raises
    SurveyError when the folder cannot be read."""
    from gitfurl import media
    from gitfurl.safety import running_as_root

    found = found if found is not None else find(folder, depth)
    probe = probe or media.probe
    attach = attach or media.AttachedDisc
    out = Survey(found.folder, depth, notes=list(found.notes),
                 listing_complete=found.complete)
    out.total = len(found.installers) + (len(found.images) if images else 0)

    def add(row: Row) -> None:
        out.rows.append(row)
        if on_row is not None:
            on_row(row)

    def step() -> None:
        out.done += 1
        if on_progress is not None:
            on_progress(out.done, out.total)

    if on_progress is not None:
        on_progress(0, out.total)
    for path in found.installers:
        if cancel is not None and cancel.is_set():
            out.stopped = True
            return out
        row = _planned(planner, path, found.shown(path), time_limit, cancel)
        if row is None:
            out.stopped = True
            return out
        add(row)
        step()
    root = images and running_as_root()
    for path in found.images:
        shown = found.shown(path)
        if not images:
            add(Row(shown, path, SKIPPED, IMAGE, WHY_IMAGE_SKIPPED))
            continue
        if out.pending and not out.pending[-1].done:
            detach = out.pending[-1]
            if on_wait is not None:
                on_wait(still_attached(detach.shown))
            while not detach.wait(POLL_S):
                if cancel is not None and cancel.is_set():
                    out.stopped = True
                    return out
        if cancel is not None and cancel.is_set():
            out.stopped = True
            return out
        if out.failed_to_detach:
            out.notes.append("The remaining disc images were skipped after the detach failed.")
            return out
        if root:
            row = Row(shown, path, ERROR, IMAGE, WHY_ROOT)
        else:
            row = _image_row(path, shown, planner, time_limit, cancel, probe, attach, out)
        if row is None:
            out.stopped = True
            return out
        add(row)
        step()
    return out


# --- what is shown -------------------------------------------------------------------------

def size_text(n: int | None) -> str:
    return "-" if n is None else farc._size(n)


def escaped(text: str) -> str:
    """Keep undecodable filename bytes printable in UTF-8 reports."""
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


def image_summary(s: Survey) -> str:
    if any(not d.done for d in s.pending):
        return "Disc images were attached read-only. A detach is pending."
    if not s.images_attached:
        return ("No disc images were attached for planning. A detach failed."
                if s.failed_to_detach else "No disc images were attached.")
    if s.failed_to_detach:
        return "Disc images were attached read-only. A detach failed."
    return "Disc images were attached read-only and detached again."


def totals_lines(s: Survey) -> list[str]:
    c = s.counts()
    n = c["installers"]
    lines = [f"{n} installer{'s' if n != 1 else ''}: {c['native']} native, {c['setup']} Setup, "
             f"{c['not_recognised']} not recognised, {c['could_not_read']} could not be read."]
    if c["images_skipped"]:
        k = c["images_skipped"]
        lines.append(f"{k} disc image{'s' if k != 1 else ''} skipped (not attached; use "
                     "--images, or Include disc images in the window).")
    top = c["blocking"][:TOP_BLOCKING]
    if top:
        more = len(c["blocking"]) - len(top)
        lines.append("Most common blocking methods: "
                     + ", ".join(f"{Blocking(b['name'], b['status']).text()} {b['count']}"
                                 for b in top)
                     + (f", and {more} more" if more > 0 else "") + ".")
    if s.stopped:
        lines.append(f"Stopped after {s.done} of {s.total}.")
    return lines


def summary_lines(s: Survey) -> list[str]:
    """One to three plain lines for the top of the window's dialog."""
    c = s.counts()
    n = c["installers"]
    first = (f"{n} installer{'s' if n != 1 else ''} in {s.folder.name or s.folder}: "
             f"{c['native']} native, {c['setup']} Setup, {c['not_recognised']} not "
             f"recognised, {c['could_not_read']} could not be read.")
    lines = [first]
    if c["blocking"]:
        b = c["blocking"][0]
        lines.append(f"Most common blocking method: {Blocking(b['name'], b['status']).text()} "
                     f"({b['count']}).")
    lines.append(("Stopped. " if s.stopped else "") + DRY_RUN + " " + image_summary(s))
    return [escaped(line) for line in lines]


HEADER = f"{'RESULT':<15} {'KIND':<10} {'ARCHIVES':>8} {'TO WRITE':>10} {'MEMORY':>10}  INSTALLER"


def row_line(r: Row) -> str:
    arcs = "-" if r.archives is None else str(r.archives)
    return (f"{RESULT_WORDS.get(r.result, r.result):<15} {KIND_WORDS.get(r.kind, r.kind):<10} "
            f"{arcs:>8} {r.write_size_text():>10} {size_text(r.memory):>10}  {r.path}")


def table_lines(s: Survey) -> list[str]:
    """The plain table: a row per installer with its detail below, indented."""
    lines = [HEADER]
    for r in s.rows:
        lines.append(row_line(r))
        detail = r.detail()
        if detail:
            lines.append(f"{'':4}{detail}")
    return lines


def text(s: Survey) -> str:
    """The whole survey as plain text (the command line's output, and Save as text)."""
    lines = [f"Survey of {s.folder} (depth {s.depth}). {DRY_RUN} {image_summary(s)}", "",
             *table_lines(s), "", *totals_lines(s)]
    lines.extend(f"note: {n}" for n in s.report_notes())
    return escaped("\n".join(lines) + "\n")


def data(s: Survey) -> dict:
    """The --json object (schema gitfurl.survey/1; keys in docs/cli.md)."""
    from gitfurl import jsonout

    rows = [{"path": escaped(r.path), "result": r.result, "kind": r.kind, "route": r.route,
             "why": escaped(r.why), "write_bytes": r.write_bytes,
             "write_bytes_partial": r.write_bytes_partial, "memory_bytes": r.memory,
             "archives": r.archives,
             "blocking": [{"name": b.name, "status": b.status} for b in r.blocking],
             "md5_list": r.md5_list, "on_disc": r.on_disc} for r in s.rows]
    values = {"schema": jsonout.SURVEY, "folder": escaped(str(s.folder)), "depth": s.depth,
              "images": s.images_attached, "complete": s.complete, "stopped": s.stopped,
              "rows": rows, "totals": s.counts(), "notes": [escaped(n) for n in s.report_notes()]}
    return {k: values[k] for k in jsonout.SURVEY_KEYS}


def save_text(path, s: Survey) -> str | None:
    """Write text(s) to a new file, mode 0600. An existing file or a link there is refused.
    Returns what went wrong, or None."""
    report = text(s)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        fd = os.open(path, flags, 0o600)
    except FileExistsError:
        return "that file already exists; choose a new name. Nothing was written."
    except OSError as exc:
        return f"the file could not be written ({exc.strerror}). Nothing was written."
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            os.fchmod(fh.fileno(), 0o600)  # whatever the umask
            fh.write(report)
    except OSError as exc:
        return f"the file could not be written completely ({exc.strerror})."
    return None
