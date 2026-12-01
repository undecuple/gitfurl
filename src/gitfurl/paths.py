"""Portable mode: settings, logs and prefixes in a `gitfurl-data` folder beside the program.

Portable mode is on when either
- the environment variable GITFURL_PORTABLE names a folder (an absolute path), or
- a folder named `gitfurl-data` is next to the running program: for the release build the
  folder of the program file itself (sys.executable, not the build's temporary unpack folder);
  from source, the folder of the `gitfurl` command that was started (sys.argv[0] named
  `gitfurl` as a full path, or a bare name found on PATH; never the current folder;
  `python -m gitfurl` has no such folder, so use GITFURL_PORTABLE there).

gitfurl never creates `gitfurl-data`; the user makes it. A `gitfurl-data` that is a symbolic
link, is not a folder, belongs to another user or is writable by group or others (also one of
its subfolders, when it exists) turns nothing on: gitfurl refuses to start
with a plain message (PortableRefused), and never falls back to the home folder silently.

The layout under the folder (each subfolder made with mode 0700 when first needed):
    config/    view.json and install-defaults.json
    logs/      the run logs, timelines and event logs
    staging/   a Setup run's temporary folder of name links
    prefixes/  the default games folder

The file system is read from the mount table (/proc/self/mountinfo, through
gamesfolder.mount_for; no program is run). On FAT, exFAT or NTFS, settings and logs work but
cannot be private (no Unix permissions), and the default games folder is refused: a Wine
prefix needs links and permissions. A games folder chosen in Settings on a Linux file system
works as usual.

This module reads only; it creates nothing.
"""
from __future__ import annotations

import os
import shutil
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

ENV = "GITFURL_PORTABLE"
DIR_NAME = "gitfurl-data"
SUBDIRS = ("config", "logs", "staging", "prefixes")
# File systems with no Unix permissions or links (fuseblk is how ntfs-3g and FUSE exFAT appear).
NO_LINKS_FS = {"vfat", "exfat", "ntfs", "ntfs3", "fuseblk", "msdos", "fat", "umsdos",
               "fuse.exfat", "fuse.ntfs-3g", "fuse.ntfs"}


class PortableRefused(RuntimeError):
    """Portable mode was asked for but its folder cannot be used; nothing was written."""


def program_dir() -> Path | None:
    """The folder of the running program, where `gitfurl-data` is looked for: the release
    build's own file, else the `gitfurl` command started from source. None otherwise."""
    if getattr(sys, "frozen", False):
        return Path(os.path.dirname(os.path.abspath(sys.executable)))
    argv0 = sys.argv[0] if sys.argv else ""
    if os.path.basename(argv0) != "gitfurl":
        return None
    if os.path.isabs(argv0):
        return Path(os.path.dirname(os.path.normpath(argv0)))
    if "/" in argv0:  # relative to the current folder: not the program's own place
        return None
    found = shutil.which(argv0)  # a bare name: the one on PATH, when that is a full path
    if found and os.path.isabs(found):
        return Path(os.path.dirname(os.path.normpath(found)))
    return None


def _candidate(env) -> tuple[Path, str] | None:
    """(the folder asked for, how) or None when portable mode is not asked for."""
    value = env.get(ENV, "")
    if value.strip():
        return Path(value), ENV
    where = program_dir()
    if where is not None:
        beside = where / DIR_NAME
        if os.path.lexists(beside):
            return beside, "beside the program"
    return None


def _check(path: Path, how: str, uid: int) -> Path:
    """The usable portable folder (its parent's links resolved), or PortableRefused."""
    raw = str(path)
    if "\n" in raw or "\0" in raw or not os.path.isabs(raw):
        raise PortableRefused(f"portable mode: {ENV} must be a full path that starts with /; "
                              "nothing was written")
    given = Path(os.path.normpath(raw))
    if given == Path("/"):
        raise PortableRefused("portable mode: / cannot be the portable folder")
    real = Path(os.path.realpath(given.parent)) / given.name
    try:
        st = os.lstat(real)
    except FileNotFoundError:
        raise PortableRefused(f"portable mode: {real} does not exist. gitfurl never makes "
                              f"this folder; make it yourself, or unset {ENV}") from None
    except OSError as exc:
        raise PortableRefused(f"portable mode: {real} could not be read "
                              f"({exc.strerror or exc})") from None
    if stat.S_ISLNK(st.st_mode):
        raise PortableRefused(f"portable mode: {real} is a symbolic link. gitfurl uses only a "
                              "real folder there; replace the link with a folder, or remove it "
                              "to keep your files in the home folder")
    if not stat.S_ISDIR(st.st_mode):
        raise PortableRefused(f"portable mode: {real} is not a folder")
    if st.st_uid != uid:
        raise PortableRefused(f"portable mode: {real} belongs to another user. gitfurl uses "
                              "only a folder you own; nothing was written")
    _private(real, st)
    for name in SUBDIRS:  # gitfurl makes these 0700; one made by someone else is refused
        sub = real / name
        try:
            sst = os.lstat(sub)
        except FileNotFoundError:
            continue
        except OSError as exc:
            raise PortableRefused(f"portable mode: {sub} could not be read "
                                  f"({exc.strerror or exc})") from None
        if stat.S_ISLNK(sst.st_mode) or not stat.S_ISDIR(sst.st_mode):
            raise PortableRefused(f"portable mode: {sub} is a symbolic link or not a folder; "
                                  "gitfurl uses only a real folder there")
        if sst.st_uid != uid:
            raise PortableRefused(f"portable mode: {sub} belongs to another user; gitfurl "
                                  "uses only folders you own")
        _private(sub, sst)
    return real


def _private(path: Path, st: os.stat_result) -> None:
    """Refuse a folder other users can write in (they could add or replace files there)."""
    if st.st_mode & 0o022:
        raise PortableRefused(f"portable mode: other users can write in {path} (mode "
                              f"{stat.S_IMODE(st.st_mode):04o}). Make it yours alone, for "
                              f"example with: chmod go-w {path}")


def portable_root(env=None, uid: int | None = None) -> Path | None:
    """The portable folder, or None when portable mode is off. Raises PortableRefused when it
    is asked for (the variable, or a `gitfurl-data` beside the program) but cannot be used."""
    env = os.environ if env is None else env
    found = _candidate(env)
    if found is None:
        return None
    return _check(found[0], found[1], os.getuid() if uid is None else uid)


def refusal(env=None) -> str | None:
    """Why portable mode is asked for but refused, or None (off, or on and usable)."""
    try:
        portable_root(env)
    except PortableRefused as exc:
        return str(exc)
    return None


def config_dir(env=None) -> Path | None:
    root = portable_root(env)
    return None if root is None else root / "config"


def logs_dir(env=None) -> Path | None:
    root = portable_root(env)
    return None if root is None else root / "logs"


def staging_dir(env=None) -> Path | None:
    root = portable_root(env)
    return None if root is None else root / "staging"


def prefixes_dir(env=None) -> Path | None:
    root = portable_root(env)
    return None if root is None else root / "prefixes"


def own_folders(env=None) -> dict[Path, str]:
    """The portable folder and its subfolders, with words for them (empty when off)."""
    root = portable_root(env)
    if root is None:
        return {}
    out = {root: "gitfurl's portable folder"}
    for name in SUBDIRS:
        out[root / name] = f"gitfurl's portable {name} folder"
    return out


@dataclass(frozen=True)
class Info:
    root: Path
    how: str  # "GITFURL_PORTABLE" or "beside the program"
    fstype: str | None  # None when the mount table could not be read

    @property
    def no_links(self) -> bool:
        """The folder's file system has no Unix permissions or links (FAT, exFAT, NTFS)."""
        return self.fstype in NO_LINKS_FS

    @property
    def fs_label(self) -> str:
        from gitfurl.gamesfolder import fs_label

        return fs_label(self.fstype) if self.fstype else "file system not known"

    def prefix_problem(self) -> str | None:
        if not self.no_links:
            return None
        return (f"this drive's filesystem ({self.fs_label}) can't hold a Wine prefix: no links "
                "or permissions; choose a games folder on a Linux filesystem in Settings")

    def log_note(self) -> str | None:
        if not self.no_links:
            return None
        return (f"this drive's filesystem ({self.fs_label}) has no Unix permissions, so "
                "settings and logs in the portable folder cannot be private (mode 0600); "
                "anyone who can read the drive can read them")

    def line(self) -> str:
        """'portable: <folder> (<fstype>)' for the doctor, Settings and the footer."""
        return f"portable: {self.root} ({self.fstype or 'file system not known'})"


def info(env=None, mountinfo: Path | None = None) -> Info | None:
    """Portable mode with its file system, or None when off. Raises PortableRefused."""
    from gitfurl.gamesfolder import mount_for

    env = os.environ if env is None else env
    found = _candidate(env)
    if found is None:
        return None
    root = portable_root(env)
    mount = mount_for(Path(os.path.realpath(root)), mountinfo)
    return Info(root, found[1], mount[1] if mount else None)


def prefix_problem(env=None, mountinfo: Path | None = None) -> str | None:
    """Why the portable default games folder cannot hold prefixes, or None."""
    try:
        i = info(env, mountinfo)
    except PortableRefused as exc:
        return str(exc)
    return None if i is None else i.prefix_problem()


def menu_refusal(env=None) -> str | None:
    """In portable mode gitfurl writes no menu entries (the program may move, and the menu
    would keep pointing at the old place); the reason, or None when off."""
    try:
        root = portable_root(env)
    except PortableRefused as exc:
        return str(exc)
    if root is None:
        return None
    return ("portable mode is on: gitfurl writes no menu entries on this computer (the program "
            "and its folder may move to another place or computer)")


def plan_lines(env=None) -> list[str]:
    """Plan lines in portable mode: where prefixes and logs go. Empty when off."""
    try:
        i = info(env)
    except PortableRefused as exc:
        return [str(exc)]
    if i is None:
        return []
    from gitfurl.gamesfolder import current
    from gitfurl.runner import logs_root

    lines = [f"portable mode: {i.root} ({i.fstype or 'file system not known'})",
             f"  prefixes go to: {current(env).root}",
             f"  logs go to: {logs_root(env)}"]
    note = i.log_note()
    if note:
        lines.append(f"  note: {note}")
    return lines


_warned = {"done": False}


def warn_once(stream=None, env=None) -> str | None:
    """Write the FAT/exFAT/NTFS log note once per process (to `stream`, default stderr);
    returns it, or None when there is nothing to say."""
    try:
        i = info(env)
    except PortableRefused:
        return None
    note = i.log_note() if i else None
    if note and not _warned["done"]:
        _warned["done"] = True
        print(f"gitfurl: {note}", file=sys.stderr if stream is None else stream)
    return note
