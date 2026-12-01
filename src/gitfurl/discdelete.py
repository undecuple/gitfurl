"""Delete the disc image (.iso) after a successful install: an opt-in, never remembered.

Off by default. It applies only to a disc image gitfurl attached itself, and only when the user
asked for it for this run (`--delete-image`, or the window's checkbox). Only the image file is
deleted: never a file beside it, never its folder. No toolkit code; the command line and the
Tk window both call finish().

The order of operations (finish() follows it; tests/test_discdelete.py pins it):

1. Success. The Wine route exited with status 0 and nobody stopped it, or the native route
   finished with every file's CRC-32 matching (none kept against a mismatch) and nothing
   stopped. Anything else keeps the image and says why. An image the user chose through a
   link (a linked file or folder in the path as given, DiscImage.given) is kept here too:
   deleting it is never offered or asked.
2. Clean detach. AttachedDisc.detach() returned without an error and the disc is no longer
   recorded as attached (unmounted, and the loop device removed or freed). A failed or partial
   detach keeps the image.
3. Identity. The image's folder is opened one component at a time from / with
   O_RDONLY|O_DIRECTORY|O_NOFOLLOW, so a link anywhere on the folder path is refused. The name
   is then stat'ed with dir_fd and follow_symlinks=False: it must be a regular file (not a
   link), with one name only (no hard links), whose (st_dev, st_ino, st_size, st_mtime_ns) is
   what the probe recorded when the disc was planned. The file itself is opened on the same
   dir_fd (O_RDONLY|O_NOFOLLOW|O_NONBLOCK) and fstat'ed: that identity must match too. The
   folder and the file must be the user's. The image may not be, or be inside, a protected
   root (the games folder in use, the default and the saved one, the logs folder) or a Wine
   prefix, and its folder may not be group- or world-writable (the sticky bit does not
   help: others could still add names). A system without dir_fd or follow_symlinks=False
   support is refused; there is no fallback to a path call.
4. Confirmation. A last question, "Delete <name> (N GB)? It cannot be undone.", with Keep as
   the default. The caller decides how it is asked (a typed "yes", or a dialog whose default
   button is Cancel); the switch alone is never enough. Ctrl-C at the question keeps it.
5. Unlink. The identity check of step 3 is made again on the same folder fd and name, and
   os.unlink(name, dir_fd=fd) follows it at once. The fd is closed afterwards.

The outcome, "Deleted <name>" or "Kept <name>: <reason>", goes to the timeline, the log and the
result. A refused or failed delete is only a message: it never changes the install's result
or exit status. An unexpected error while checking the place, opening the folder or asking
keeps the image with the reason.
"""
from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from gitfurl.media import DiscError, plain

LABEL = "Delete the disc image after a successful install"
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


class Refused(Exception):
    """The image is kept; the text says why."""


@dataclass(frozen=True)
class Outcome:
    deleted: bool
    name: str
    reason: str = ""

    def line(self) -> str:
        return f"Deleted {self.name}" if self.deleted else f"Kept {self.name}: {self.reason}"


def size_text(n: int) -> str:
    from gitfurl.gamesfolder import size_text as sized

    return sized(n)


def shown_name(image) -> str:
    """The image's file name as plain text (control characters shown as '?')."""
    return plain(Path(image.path).name)


def _size(image) -> str:
    return size_text(image.identity[2])


LINK_REASON = "you chose a link to it; gitfurl deletes only a file chosen directly"
LINK_LINE = "after a successful install: the image will be kept (it was chosen through a link)"


def through_link(image) -> bool:
    """Whether the path the user gave reached the image through a link (the file itself or a
    folder on the way): the probe's resolved path differs from the path as given. Such an
    image is never deleted, nor is deleting it offered."""
    given = getattr(image, "given", None)
    if given is None:
        return False
    return os.path.normpath(os.path.abspath(given)) != os.path.normpath(str(image.path))


def plan_line(image, dry_run: bool = False) -> str:
    """The plan's and the approval's line."""
    if through_link(image):
        return LINK_LINE
    if dry_run:
        return (f"would delete {shown_name(image)} ({_size(image)}) after a successful install "
                "(dry run: nothing is deleted)")
    return (f"after a successful install: delete {shown_name(image)} ({_size(image)}); "
            "this cannot be undone")


def question(image) -> str:
    """The last question before the unlink."""
    return f"Delete {shown_name(image)} ({_size(image)})? It cannot be undone."


def protected(prefixes=(), env=None) -> list[Path]:
    """The folders the image may not be, nor be inside: the games folders (in use, default and
    saved), the logs folder and any prefix named by the caller."""
    from gitfurl.gamesfolder import protected_roots
    from gitfurl.prefixes import default_prefixes_root
    from gitfurl.runner import logs_root

    roots = [*protected_roots(env), default_prefixes_root(env), logs_root(env),
             *(Path(p) for p in prefixes)]
    out = []
    for r in roots:
        out += [Path(os.path.normpath(r)), Path(os.path.realpath(r))]
    return list(dict.fromkeys(out))


def _looks_like_prefix(folder: Path) -> bool:
    return os.path.isdir(folder / "drive_c") or os.path.isfile(folder / "system.reg")


def place_problem(image, prefixes=(), env=None) -> str | None:
    """Why the image's place alone rules a delete out (a protected root, a prefix), or None.
    Checked when the plan is made and again before the unlink."""
    path = Path(os.path.normpath(image.path))
    for root in protected(prefixes, env):
        if path == root or root in path.parents:
            return f"it is inside {plain(root)}, which gitfurl protects (games or logs folder)"
    for folder in path.parents:
        if _looks_like_prefix(folder):
            return f"it is inside a Wine prefix ({plain(folder)})"
    return None


# Read once, at import: whether this system can open, stat and unlink relative to a folder fd
# and stat without following a link. Without it there is no delete (no path-call fallback).
_SUPPORTED = (os.open in os.supports_dir_fd and os.stat in os.supports_dir_fd
              and os.unlink in os.supports_dir_fd and os.stat in os.supports_follow_symlinks)


def supported() -> bool:
    return _SUPPORTED


def open_folder(folder: Path) -> int:
    """The folder opened from / one component at a time, never through a link. Raises
    Refused."""
    if not folder.is_absolute():
        raise Refused("its folder is not an absolute path")
    fd = os.open("/", DIR_FLAGS)
    try:
        for part in folder.parts[1:]:
            if part in ("", ".", ".."):
                raise Refused("its folder path is not plain")
            try:
                nxt = os.open(part, DIR_FLAGS, dir_fd=fd)
            except OSError as exc:
                raise Refused(f"its folder could not be opened without following a link "
                              f"({plain(part)}: {exc.strerror or exc})") from exc
            os.close(fd)
            fd = nxt
    except BaseException:
        os.close(fd)
        raise
    return fd


def _identity(st) -> tuple[int, int, int, int]:
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def check_identity(dir_fd: int, name: str, image, uid: int) -> None:
    """Step 3 on an open folder fd: raises Refused unless `name` there is the file the probe
    recorded, the user's, a regular file with one name."""
    try:
        st = os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
    except OSError as exc:
        raise Refused(f"it could not be found again ({exc.strerror or exc})") from exc
    if stat.S_ISLNK(st.st_mode):
        raise Refused("it is a link now, not the file that was used")
    if not stat.S_ISREG(st.st_mode):
        raise Refused("it is not a regular file")
    if _identity(st) != tuple(image.identity):
        raise Refused("it changed after it was read (another file, size or time)")
    if st.st_nlink > 1:
        raise Refused("the image has other names (hard links); gitfurl does not delete it")
    if st.st_uid != uid:
        raise Refused("the file is not yours")
    folder = os.fstat(dir_fd)
    if folder.st_uid != uid:
        raise Refused("its folder is not yours")
    if folder.st_mode & 0o022:  # group- or world-writable: others could add or swap names
        raise Refused("its folder can be changed by other users")
    try:
        fd = os.open(name, FILE_FLAGS, dir_fd=dir_fd)
    except OSError as exc:
        raise Refused(f"it could not be opened ({exc.strerror or exc})") from exc
    try:
        opened = os.fstat(fd)
    finally:
        os.close(fd)
    if not stat.S_ISREG(opened.st_mode) or _identity(opened) != _identity(st):
        raise Refused("it changed while it was checked")


def finish(image, disc, *, success: bool, why_not: str = "", confirm, prefixes=(), env=None,
           uid: int | None = None) -> Outcome:
    """Steps 1-5 above for the disc `disc` (an AttachedDisc of `image`). `confirm(question)`
    returns True only for an explicit yes. Never raises for a refusal: the Outcome says it."""
    name = shown_name(image)

    def kept(reason: str) -> Outcome:
        return Outcome(False, name, reason)

    # 1. success
    if not success:
        return kept(why_not or "the install did not succeed")
    if through_link(image):  # never offered: nothing is detached or asked for it here
        return kept(LINK_REASON)
    # 2. clean detach
    try:
        disc.detach()
    except DiscError as exc:
        return kept(f"the disc was not detached cleanly ({exc})")
    if disc.device is not None:
        return kept("the disc is still attached")
    # 3. identity
    if not supported():
        return kept("this system cannot check the file safely before deleting it")
    try:
        problem = place_problem(image, prefixes, env)
    except Exception as exc:  # noqa: BLE001 - an unknown place is never deleted
        return kept(f"its place could not be checked ({exc})")
    if problem:
        return kept(problem)
    uid = os.getuid() if uid is None else uid
    path = Path(image.path)
    try:
        dir_fd = open_folder(path.parent)
    except Refused as exc:
        return kept(str(exc))
    except Exception as exc:  # noqa: BLE001
        return kept(f"its folder could not be opened ({exc})")
    try:
        try:
            check_identity(dir_fd, path.name, image, uid)
        except Refused as exc:
            return kept(str(exc))
        # 4. confirmation (Keep is the default; Ctrl-C at the question keeps it too)
        try:
            yes = confirm(question(image))
        except KeyboardInterrupt:
            yes = False
        except Exception as exc:  # noqa: BLE001
            return kept(f"the question could not be asked ({exc})")
        if not yes:
            return kept("you chose to keep it")
        # 5. unlink, right after the same check on the same fd and name
        try:
            check_identity(dir_fd, path.name, image, uid)
        except Refused as exc:
            return kept(str(exc))
        try:
            os.unlink(path.name, dir_fd=dir_fd)
        except OSError as exc:
            return kept(f"it could not be deleted ({exc.strerror or exc})")
    finally:
        os.close(dir_fd)
    return Outcome(True, name)


def native_success(res) -> tuple[bool, str]:
    """(success, why not) of a native unpack for --delete-image: status 0, the unpack not
    stopped and without an error, and every file's CRC-32 matching (none kept against a
    mismatch, none removed for one)."""
    result = getattr(res, "result", None)
    if res.status != 0 or result is None:
        return False, "the unpack did not complete"
    if result.stopped:
        return False, "the unpack was stopped"
    md5_errors, md5_kept = getattr(result, "md5_errors", []), getattr(result, "md5_kept", [])
    if result.error or result.crc_errors or result.crc_kept or md5_errors or md5_kept:
        if md5_errors or md5_kept:
            return False, ("files whose MD5 does not match the setup's list were kept"
                           if md5_kept else "not every file matched the setup's MD5 list")
        return False, ("files whose CRC-32 does not match were kept" if result.crc_kept else
                       "not every file's CRC-32 matched")
    return True, ""


def append_log(log_path, line: str) -> None:
    """Add the outcome to the run's log (an existing file; never through a link). Best-effort."""
    if log_path is None:
        return
    try:
        fd = os.open(log_path, os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError:
        return
    try:
        os.write(fd, f"\n[gitfurl] {line}\n".encode("utf-8", "replace"))
    except OSError:
        pass
    finally:
        os.close(fd)
