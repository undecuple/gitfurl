"""Disc images: attach an .iso (UDF or ISO 9660) read-only for one run, then detach it.

gitfurl reads a disc image's volume descriptors itself (read-only). To read the files on it,
it asks UDisks for a read-only loop device and a read-only mount (`udisksctl`, as the
desktop's file manager does; no root). The Setup on the disc is then used like any other
installer. When the run ends, or fails, gitfurl unmounts the disc and removes the loop
device, but only the one it made: a disc mounted by someone else is left alone.
"""

from __future__ import annotations

import json
import os
import re
from shutil import which
import stat
import subprocess
from dataclasses import dataclass
from pathlib import Path

SECTOR = 2048
FIRST_DESCRIPTOR = 16  # volume descriptors start at sector 16 (ISO 9660 and UDF alike)
DESCRIPTOR_SECTORS = 32
MOUNT_OPTIONS = ("ro", "nosuid", "nodev")
SETUP_NAMES = ("setup.exe", "install.exe")
TIMEOUT_S = 60
AUTORUN_MAX = 65536
LOOP_NAME = re.compile(r"\bas (/dev/loop\d+)\.?\s*$")  # "Mapped file F as /dev/loopN."


class DiscError(ValueError):
    """Anything that stops a disc image from being used; the text says why."""


_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def plain(text) -> str:
    """Text for the terminal or a message box: control characters (from a disc's label, say,
    which becomes part of its mount point) are shown as '?'."""
    return _CONTROL.sub("?", str(text))


def by_hand(device: str) -> str:
    """The exact commands that detach a disc gitfurl could not detach itself."""
    return (f"{device} is still attached; to remove it by hand run "
            f"'udisksctl unmount -b {device}', then 'udisksctl loop-delete -b {device}'")


def _tool(name: str) -> str:
    """The full path of a tool on PATH (that path is what runs), or DiscError."""
    path = which(name)
    if path is None:
        raise DiscError(f"{name} is not on PATH; mount the disc with your file manager and "
                        "choose the Setup on it instead")
    return path


@dataclass(frozen=True)
class DiscImage:
    path: Path
    filesystem: str  # "udf" or "iso9660"
    identity: tuple[int, int, int, int]  # device, inode, size, mtime: the file that was read
    given: Path | None = None  # the path as the user gave it (absolute; links not resolved)

    def describe(self) -> list[str]:
        return [
            f"disc image: {plain(self.path)} "
            f"({'UDF' if self.filesystem == 'udf' else 'ISO 9660'})",
            "  attach: a read-only UDisks loop device for the image (udisksctl loop-setup)",
            f"  mount: read-only ({','.join(MOUNT_OPTIONS)}) by UDisks; the Setup at the "
            "disc's root is used",
            "  detach: gitfurl unmounts it and removes the loop device it made when it is "
            "done with the disc, also after an error. Nothing is written to the image.",
            "  cleanup: off; the disc is read-only and is detached afterwards",
        ]


def _identity(st: os.stat_result) -> tuple[int, int, int, int]:
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns


def _open(path: Path) -> int:
    return os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)


def probe(path_str: str | Path) -> DiscImage | None:
    """The disc image at this path, or None when the file is not one. Raises DiscError only
    for a file that looks like a disc image but cannot be used."""
    path = Path(path_str).expanduser()
    try:
        fd = _open(path)
    except OSError:
        return None  # the caller's own checks report a missing or odd path
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size < (FIRST_DESCRIPTOR + 1) * SECTOR:
            return None
        data = os.pread(fd, DESCRIPTOR_SECTORS * SECTOR, FIRST_DESCRIPTOR * SECTOR)
    except OSError as exc:
        raise DiscError(f"the disc image could not be read ({exc.strerror})") from exc
    finally:
        os.close(fd)
    ids = {data[pos + 1:pos + 6] for pos in range(0, len(data) - 5, SECTOR)}
    if ids & {b"NSR02", b"NSR03"}:
        filesystem = "udf"
    elif b"CD001" in ids:
        filesystem = "iso9660"
    else:
        return None
    return DiscImage(path.resolve(), filesystem, _identity(st), Path(os.path.abspath(path)))


def _udisks(args: list[str], pass_fds: tuple[int, ...] = ()) -> str:
    try:
        done = subprocess.run([_tool("udisksctl"), *args, "--no-user-interaction"],
                              capture_output=True, text=True, errors="replace",
                              timeout=TIMEOUT_S, pass_fds=pass_fds, check=False,
                              env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DiscError(f"udisksctl {args[0]} did not complete ({exc})") from exc
    if done.returncode != 0:
        detail = (done.stderr or done.stdout).strip().splitlines()
        raise DiscError(f"udisksctl {args[0]} failed: "
                        f"{plain(detail[-1]) if detail else done.returncode}")
    return done.stdout


def _mount_of(device: str) -> dict | None:
    """findmnt's record for this device (target, fstype, options), or None if not mounted.
    All mounts are listed, so a nonzero exit is an error, never "not mounted"."""
    try:
        done = subprocess.run([_tool("findmnt"), "--json", "--list",
                               "--output", "SOURCE,TARGET,FSTYPE,OPTIONS"],
                              capture_output=True, text=True, errors="replace",
                              timeout=TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DiscError(f"findmnt did not complete ({exc})") from exc
    if done.returncode != 0:
        raise DiscError(f"findmnt failed (exit status {done.returncode})")
    try:
        found = [fs for fs in json.loads(done.stdout)["filesystems"]
                 if fs.get("source") == device]
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise DiscError("findmnt's answer could not be read") from exc
    if len(found) > 1:
        raise DiscError(f"{device} is mounted {len(found)} times; gitfurl leaves it alone")
    if not found:
        return None
    if not all(isinstance(found[0].get(k), str) for k in ("target", "fstype", "options")):
        raise DiscError("findmnt's answer could not be read")  # a field missing or null
    return found[0]


def _backing_file(device: str) -> bytes | None:
    try:
        return (Path("/sys/class/block") / Path(device).name / "loop/backing_file") \
            .read_bytes().rstrip(b"\n")
    except OSError:
        return None


def _loop_devices() -> list[str]:
    """The loop devices there are now. Raises OSError when /sys cannot be read."""
    return sorted(f"/dev/{e.name}" for e in Path("/sys/class/block").iterdir()
                  if re.fullmatch(r"loop\d+", e.name))


def _loops_backing(path: Path) -> set[str] | None:
    """The loop devices whose backing file is exactly this image (the same check as detach),
    or None when that cannot be told."""
    wanted = os.fsencode(str(path))
    try:
        return {d for d in _loop_devices() if _backing_file(d) == wanted}
    except OSError:
        return None


def _set_autoclear(device: str) -> bool:
    """Ask UDisks to free the loop device by itself once it is unmounted, so a run that is
    killed leaves at most a mount behind (unmounting it then frees the device). Best-effort,
    through systemd's busctl: False when that could not be set."""
    busctl = which("busctl")
    if busctl is None:
        return False
    path = f"/org/freedesktop/UDisks2/block_devices/{Path(device).name}"
    try:
        done = subprocess.run([busctl, "--system", "call", "org.freedesktop.UDisks2", path,
                               "org.freedesktop.UDisks2.Loop", "SetAutoclear", "ba{sv}", "true",
                               "1", "auth.no_user_interaction", "b", "true"],
                              capture_output=True, text=True, timeout=TIMEOUT_S, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


NO_SETUP = ("no single Setup at the disc's root (setup.exe, install.exe or the program "
            "autorun.inf names); open the disc and choose its Setup")


def find_setup(root: Path) -> Path:
    """The Setup at the disc's root: setup.exe or install.exe, else the program autorun.inf
    names. Exactly one is accepted. Links inside the disc are allowed, but the Setup must
    resolve to a regular file on the disc: nothing may lead outside it."""
    try:
        entries = {e.name.casefold(): e for e in root.iterdir()}
    except OSError as exc:
        raise DiscError(f"{NO_SETUP} (the disc could not be read: {exc.strerror})") from exc
    found = [entries[n] for n in SETUP_NAMES if n in entries]
    if not found and "autorun.inf" in entries:
        target = _autorun_open(entries["autorun.inf"])
        if target is not None:
            found = [p for p in [_resolve_inside(root, target)] if p is not None]
    if len(found) != 1:
        raise DiscError(NO_SETUP)
    setup = found[0]
    # A link on the disc (the file, or a folder on the way) could lead to a file of this
    # computer, which would then run as "the Setup on the disc".
    disc, real = os.path.realpath(root), os.path.realpath(setup)
    if setup.is_symlink() or os.path.commonpath([disc, real]) != disc or real == disc:
        raise DiscError("the Setup on the disc is a link or leads outside the disc; gitfurl "
                        "does not use it. Open the disc and choose its Setup")
    try:
        regular = stat.S_ISREG(os.lstat(real).st_mode)
    except OSError:
        regular = False
    if not regular:
        raise DiscError("the Setup on the disc is not a regular file; open the disc and "
                        "choose its Setup")
    return setup


def _autorun_open(path: Path) -> str | None:
    """The `open=` program of an autorun.inf's [autorun] section (its first word). Only a
    regular file is read (at most 64 KiB): a link, a FIFO or anything else counts as no
    autorun.inf, so reading can neither block nor leave the disc."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        data = b""
        while len(data) < AUTORUN_MAX:
            chunk = os.read(fd, AUTORUN_MAX - len(data))
            if not chunk:
                break
            data += chunk
    except OSError:
        return None
    finally:
        os.close(fd)
    text = data.decode("latin-1")
    section = None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("["):
            section = line.strip("[]").strip().casefold()
        elif section == "autorun" and line.casefold().startswith("open="):
            value = line.split("=", 1)[1].strip()
            if value.startswith('"'):  # a quoted program name may hold spaces
                return value[1:].split('"', 1)[0] or None
            return value.split()[0] if value else None
    return None


def _resolve_inside(root: Path, name: str) -> Path | None:
    """Follow a Windows-style relative name on the disc, matching each part without regard
    to case. None when it leaves the disc or does not exist."""
    current = root
    for part in re.split(r"[\\/]+", name):
        if part in ("", "."):
            continue
        if part == ".." or ":" in part:
            return None
        try:  # a part may name a file, not a folder (open=setup.exe\x), or be unreadable
            matches = [e for e in current.iterdir() if e.name.casefold() == part.casefold()]
        except OSError:
            return None
        if len(matches) != 1:
            return None
        current = matches[0]
    return current if current != root else None


class AttachedDisc:
    """`with AttachedDisc(image) as disc:` attaches read-only and finds `disc.setup`; leaving
    the block (also by an error or Ctrl-C) detaches what was attached."""

    def __init__(self, image: DiscImage):
        self.image = image
        self.device: str | None = None
        self.mountpoint: Path | None = None
        self.setup: Path | None = None

    def __enter__(self) -> AttachedDisc:
        for tool in ("udisksctl", "findmnt"):
            _tool(tool)
        try:
            self._attach()
        except BaseException as exc:
            try:
                self.detach()
            except DiscError as again:
                if isinstance(exc, Exception):
                    raise DiscError(f"{exc}; {again}") from exc
                raise again from exc  # Ctrl-C: the device that is left is named
            raise
        return self

    def __exit__(self, *exc) -> None:
        self.detach()

    def _attach(self) -> None:
        fd = _open(self.image.path)
        try:
            if _identity(os.fstat(fd)) != self.image.identity:
                raise DiscError("the disc image changed after it was read; choose it again")
            before = _loops_backing(self.image.path)
            # The descriptor, not the path: the loop device gets the file that was checked.
            try:
                out = _udisks(["loop-setup", "--read-only", "--no-partition-scan",
                               "--file", f"/proc/self/fd/{fd}"], pass_fds=(fd,))
            except DiscError as exc:  # also a timeout after UDisks made the device
                self._name_new_devices(before, exc)
                raise
        finally:
            os.close(fd)
        match = LOOP_NAME.search(out.strip())
        if match is None:
            exc = DiscError("udisksctl did not name the loop device it made")
            self._name_new_devices(before, exc)
            raise exc
        self.device = match[1]
        _udisks(["mount", "--block-device", self.device, "--filesystem-type",
                 self.image.filesystem, "--options", ",".join(MOUNT_OPTIONS)])
        mount = _mount_of(self.device)
        if mount is None:
            raise DiscError("the disc was mounted, but its mount could not be found")
        options = set(mount.get("options", "").split(","))
        if mount.get("fstype") != self.image.filesystem or not set(MOUNT_OPTIONS) <= options:
            raise DiscError("the disc was not mounted read-only as asked")
        self.mountpoint = Path(mount["target"])
        # Only now: set before the mount, UDisks' own probe would close the device and free it.
        _set_autoclear(self.device)
        self.setup = find_setup(self.mountpoint)

    def _name_new_devices(self, before: set[str] | None, exc: DiscError) -> None:
        """loop-setup failed or said nothing usable, but UDisks may have made the device
        anyway. A loop device that newly shows this exact image is named with the commands
        that remove it; it is never removed automatically, since someone else may have
        attached the same image meanwhile. When the devices cannot be listed, that is said."""
        after = _loops_backing(self.image.path)
        if before is None or after is None:
            raise DiscError(f"{exc}; gitfurl cannot tell whether a loop device was left for "
                            "this image: 'udisksctl status' lists them, and 'udisksctl "
                            "loop-delete -b /dev/loopN' removes one") from exc
        new = sorted(after - before)
        if new:
            raise DiscError(f"{exc}; a loop device for this image may be left: "
                            + "; ".join(by_hand(d) for d in new)) from exc

    def detach(self) -> None:
        """Unmount and remove the loop device gitfurl made (no-op when nothing is attached).
        The device stays recorded until both steps are done, so a later call tries again;
        a failure names the device and the commands that remove it by hand."""
        if self.device is None:
            return
        device = self.device
        ours = os.fsencode(str(self.image.path))
        try:
            mount = _mount_of(device)
            if mount is not None:
                if self.mountpoint is not None and Path(mount["target"]) != self.mountpoint:
                    raise DiscError(f"{device} is now mounted at {plain(mount['target'])}, "
                                    "not where gitfurl mounted it; gitfurl leaves it alone")
                _udisks(["unmount", "--block-device", device])
            backing = _backing_file(device)
            if backing == ours:
                try:
                    _udisks(["loop-delete", "--block-device", device])
                except DiscError:
                    if _backing_file(device) == ours:  # not freed by autoclear meanwhile
                        raise
        except DiscError as exc:
            raise DiscError(f"{exc}; {by_hand(device)}") from exc
        self.device = None
        self.mountpoint = self.setup = None
        if backing is not None and backing != ours:  # None: freed (autoclear after unmount)
            raise DiscError(f"{device} was left attached: it no longer shows this disc image, "
                            "so gitfurl did not remove it; 'losetup -l "
                            f"{device}' or 'udisksctl info -b {device}' shows what it holds")
