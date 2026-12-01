"""The games folder: where gitfurl keeps its prefixes. No toolkit code; the Tk and Qt windows and
the command line all call this module.

By default prefixes live in $XDG_DATA_HOME/gitfurl/prefixes (prefixes.default_prefixes_root()).
The user may choose another folder, for example on a second drive. The choice is one key,
`games_folder`, in install-defaults.json (installprefs; mode 0600), written only by an explicit
Save. `gitfurl cli --games-folder DIR` chooses one for a single run without saving it.

check() says whether a folder can hold Wine prefixes: an absolute path; an existing folder that
is not a link, is yours and is writable, or a new one whose parent exists (made with mode 0700
only on Save); not /, /home, your home folder or a folder that contains it, not a system folder,
not one of your home's dot folders other than the XDG data folder, not one of gitfurl's or the
desktop's own folders (in portable mode also the portable folder and its subfolders, apart
from its prefixes/ folder, the default there); and on a Linux file system (NTFS, FAT and exFAT
are refused, also for the portable default folder: see gitfurl.paths). It also
reports the file system and the free space. Nothing here moves or deletes a prefix: prefixes
made in the old folder stay there.
"""
from __future__ import annotations

import os
import pwd
import stat
from dataclasses import dataclass
from pathlib import Path

KEY = "games_folder"
MAX_PATH_CHARS = 1024
MOUNTINFO = Path("/proc/self/mountinfo")
SYSFS_BLOCK = Path("/sys/class/block")

# File systems that cannot hold a Wine prefix: no Unix permissions, no symbolic links (dosdevices
# needs them), no case-sensitive names. fuseblk is how ntfs-3g (and exFAT through FUSE) appear.
REFUSED_FS = {
    "ntfs": "NTFS", "ntfs3": "NTFS", "fuseblk": "NTFS or exFAT (through FUSE)",
    "fuse.ntfs-3g": "NTFS", "fuse.ntfs": "NTFS", "vfat": "FAT", "msdos": "FAT", "fat": "FAT",
    "umsdos": "FAT", "exfat": "exFAT", "fuse.exfat": "exFAT",
}
NETWORK_FS = {"nfs", "nfs4", "cifs", "smb3", "smbfs", "fuse.sshfs", "sshfs", "9p",
              "fuse.rclone", "ceph", "glusterfs", "fuse.glusterfs", "fuse.davfs2", "davfs",
              "afs", "fuse.s3fs"}
MEMORY_FS = {"tmpfs", "ramfs"}
# File systems whose files live on another computer, in plain words for the plan's note about
# an installer on such a mount (remote_mount()). Read from the mount table only.
REMOTE_FS = {
    "nfs": "NFS", "nfs4": "NFS", "cifs": "an SMB share", "smb3": "an SMB share",
    "smbfs": "an SMB share", "9p": "a 9p share", "ceph": "Ceph", "glusterfs": "GlusterFS",
    "afs": "AFS", "davfs": "WebDAV", "sshfs": "sshfs", "fuse.sshfs": "sshfs",
    "fuse.rclone": "rclone", "fuse.s3fs": "s3fs", "fuse.davfs2": "WebDAV",
    "fuse.curlftpfs": "FTP (curlftpfs)", "fuse.smbnetfs": "an SMB share",
    "fuse.glusterfs": "GlusterFS", "fuse.ceph-fuse": "Ceph", "fuse.ceph": "Ceph",
    "fuse.gvfsd-fuse": "a GVfs mount",
}
# GVfs (/run/user/UID/gvfs) also serves local things: a phone, a camera, an archive, a disc.
GVFS_LOCAL = ("mtp:", "gphoto2:", "afc:", "archive:", "cdda:", "burn:", "trash:", "recent:",
              "computer:", "admin:")
SYSTEM_DIRS = ("/usr", "/etc", "/nix", "/boot", "/proc", "/sys", "/dev", "/run", "/bin",
               "/sbin", "/lib", "/lib64", "/root", "/var/lib", "/var/log", "/gnu")
# General-purpose folders in your home: the folder itself is refused (a folder inside is fine).
HOME_FOLDERS = ("Desktop", "Documents", "Downloads", "Music", "Pictures", "Videos", "Public",
                "Templates")
LOW_SPACE = 2 * 1024 ** 3


@dataclass(frozen=True)
class Check:
    """The result of check(). `path` is the folder as it would be saved (the parent's links
    resolved). `ok` is false when `problems` is not empty; `notes` never block."""
    path: Path
    ok: bool
    problems: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    free_bytes: int | None = None
    fstype: str | None = None
    exists: bool = False
    is_default: bool = False

    def lines(self) -> list[str]:
        """Plain lines for a window or the terminal: the verdict, file system and free space,
        then each problem and note."""
        out = [f"{self.path}: " + ("can hold games" if self.ok else "cannot be used")
               + ("" if self.exists or not self.ok else " (a new folder, made when you save)")]
        facts = []
        if self.fstype:
            facts.append(f"file system {fs_label(self.fstype)}")
        if self.free_bytes is not None:
            facts.append(f"{size_text(self.free_bytes)} free")
        if facts:
            text = ", ".join(facts)
            out.append(text[:1].upper() + text[1:])
        out += [f"Problem: {p}" for p in self.problems]
        out += [f"Note: {n}" for n in self.notes]
        return out


@dataclass(frozen=True)
class Where:
    """Where prefixes go now. `source`: "default", "saved" (Settings) or "run" (--games-folder).
    `problem`: why a saved folder is not used now (then `root` is the default)."""
    root: Path
    source: str = "default"
    saved: Path | None = None
    problem: str | None = None

    @property
    def chosen(self) -> bool:
        return self.source != "default"


def size_text(n: int) -> str:
    for unit, scale in (("TB", 1024 ** 4), ("GB", 1024 ** 3), ("MB", 1024 ** 2)):
        if n >= scale:
            return f"{n / scale:.1f} {unit}"
    return f"{n // 1024} KB"


def fs_label(fstype: str) -> str:
    return REFUSED_FS.get(fstype, fstype)


def _home(env) -> Path:
    home = env.get("HOME") or str(Path.home())
    return Path(os.path.normpath(home))


def _xdg(env, key: str, fallback: str) -> Path:
    value = env.get(key, "").strip()
    if value and os.path.isabs(value):
        return Path(os.path.normpath(value))
    return _home(env) / fallback


def _inside(p: Path, folder: Path) -> bool:
    """`p` is strictly inside `folder`."""
    return folder in p.parents


def _at_or_inside(p: Path, folder: Path) -> bool:
    return p == folder or folder in p.parents


def _user_name(uid: int) -> str | None:
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return None


def known_folders(env=None) -> dict[Path, str]:
    """Folders a games folder must not be, nor contain: gitfurl's own and the desktop's, and
    in portable mode the portable folder and its subfolders."""
    from gitfurl import installprefs, paths
    from gitfurl.runner import home_logs_root, logs_root

    env = os.environ if env is None else env
    home = _home(env)
    data = _xdg(env, "XDG_DATA_HOME", ".local/share")
    state = _xdg(env, "XDG_STATE_HOME", ".local/state")
    out = {
        home: "your home folder",
        data: "your data folder",
        _xdg(env, "XDG_CONFIG_HOME", ".config"): "your settings folder",
        state: "your state folder",
        _xdg(env, "XDG_CACHE_HOME", ".cache"): "your cache folder",
        data / "gitfurl": "gitfurl's data folder",
        Path(os.path.normpath(installprefs.path_for(env).parent)): "gitfurl's settings folder",
        Path(os.path.normpath(logs_root(env))).parent: "gitfurl's state folder",
        Path(os.path.normpath(logs_root(env))): "gitfurl's log folder",
        home / ".wine": "Wine's own prefix (~/.wine)",
        data / "applications": "the desktop's menu folder",
    }
    home_logs = Path(os.path.normpath(home_logs_root(env)))
    out.setdefault(home_logs.parent, "gitfurl's state folder")
    out.setdefault(home_logs, "gitfurl's log folder")
    for folder, what in paths.own_folders(env).items():
        if folder.name != "prefixes" or folder.parent != paths.portable_root(env):
            out[folder] = what  # over the generic words (logs/ is a subfolder here)
    for name in HOME_FOLDERS:
        out.setdefault(home / name, f"your {name} folder")
    return out


def location_problem(p: Path, env=None, uid: int | None = None) -> str | None:
    """Why the absolute, normalised path `p` is a place gitfurl must not keep prefixes, or None.
    Path rules only; reads nothing on disk."""
    from gitfurl.prefixes import default_prefixes_root

    env = os.environ if env is None else env
    uid = os.getuid() if uid is None else uid
    home = _home(env)
    default = Path(os.path.normpath(default_prefixes_root(env)))
    if same_folder(p, default):
        return None  # the default folder: choosing it means "no setting"
    from gitfurl.prefixes import home_prefixes_root

    if same_folder(p, home_prefixes_root(env)):
        return None  # in portable mode, the home folder's default games folder
    if p == Path("/"):
        return "this is the top of the file system (/)"
    if p == Path("/home"):
        return "this is /home, which holds every user's home folder"
    if p in home.parents:
        return f"it contains your home folder ({home})"
    for sysdir in SYSTEM_DIRS:
        top = Path(sysdir)
        if not _at_or_inside(p, top):
            continue
        if sysdir == "/run":
            user = _user_name(uid)
            media = Path("/run/media") / user if user else None
            if media is not None and _inside(p, media) and p.parent != media:
                break  # a folder on a drive mounted at /run/media/<you>/<drive>/...
            if media is not None and p.parent == media:
                return ("this is the drive's mount point itself; choose or make a folder on "
                        "the drive")
        return f"it is a system folder ({sysdir})"
    known = known_folders(env)
    if p in known:
        return f"it is {known[p]}"
    for folder, what in known.items():
        if _inside(folder, p):
            return f"it contains {what} ({folder})"
    if _inside(default, p):
        return f"it contains the default games folder ({default})"
    if _inside(p, default):
        return f"it is inside the default games folder ({default}), next to the prefixes there"
    for folder, what in known.items():
        if what.startswith("gitfurl's") and _inside(p, folder):
            return f"it is inside {what} ({folder})"
    data = _xdg(env, "XDG_DATA_HOME", ".local/share")
    if _inside(p, home):
        first = p.relative_to(home).parts[0]
        if first.startswith(".") and not _inside(p, data):
            return (f"it is inside a hidden folder of your home ({home / first}); only your "
                    f"data folder ({data}) is allowed among those")
    return None


def same_folder(a, b) -> bool:
    """Whether two paths name the same folder, links resolved on both sides (an XDG data
    folder that is a link, a saved path that reaches the default through one)."""
    if os.path.normpath(a) == os.path.normpath(b):
        return True
    try:
        if os.path.exists(a) and os.path.exists(b):
            return os.path.samefile(a, b)
    except OSError:
        pass
    return os.path.realpath(a) == os.path.realpath(b)


def default_root(env=None) -> Path:
    """The default games folder, $XDG_DATA_HOME/gitfurl/prefixes."""
    from gitfurl.prefixes import default_prefixes_root

    return default_prefixes_root(env)


def _unescape(field_: str) -> str:
    from gitfurl.prefix_delete import _unescape_mount

    return _unescape_mount(field_)


def mount_for(path: Path, mountinfo: Path | None = None) -> tuple[str, str, str] | None:
    """(mount point, file system type, source) of the mount holding `path` (an existing,
    resolved path), from the mount table; None when the table cannot be read."""
    src = MOUNTINFO if mountinfo is None else mountinfo
    try:
        text = src.read_text(encoding="utf-8", errors="surrogateescape")
    except OSError:
        return None
    best = None
    target = str(path)
    for line in text.splitlines():
        left, sep, right = line.partition(" - ")
        fields, tail = left.split(" "), right.split(" ")
        if not sep or len(fields) < 5 or len(tail) < 2:
            continue
        point = _unescape(fields[4])
        base = point.rstrip("/") + "/"
        if target == point or target.startswith(base) or point == "/":
            if best is None or len(point) >= len(best[0]):
                best = (point, tail[0], _unescape(tail[1]))
    return best


def remote_mount(path, mountinfo: Path | None = None) -> str | None:
    """The kind of network or remote FUSE mount that holds `path` (resolved first), in plain
    words ("sshfs", "an SMB share", "NFS", "a GVfs mount"), or None for a local one or when the
    mount table cannot be read. The deepest mount wins (mount_for()). No program is run."""
    real = os.path.realpath(path)
    mount = mount_for(Path(real), mountinfo)
    if mount is None:
        return None
    point, fstype, _source = mount
    kind = REMOTE_FS.get(fstype)
    if kind and fstype == "fuse.gvfsd-fuse":
        first = real[len(point.rstrip("/")) + 1:].split("/", 1)[0]
        if first.startswith(GVFS_LOCAL):
            return None
    return kind


def removable(source: str, sysfs: Path | None = None) -> bool:
    """Whether the block device `source` (/dev/sdb1) is marked removable in sysfs."""
    if not source.startswith("/dev/"):
        return False
    base = SYSFS_BLOCK if sysfs is None else sysfs
    name = os.path.basename(os.path.realpath(source)) if sysfs is None else source[5:]
    dev = base / name
    for candidate in (dev / "removable", dev.resolve().parent / "removable"):
        try:
            if candidate.read_text(encoding="ascii").strip() == "1":
                return True
        except (OSError, ValueError):
            continue
    return False


def check(path, env=None, *, mountinfo: Path | None = None, statvfs=os.statvfs,
          uid: int | None = None, sysfs: Path | None = None, must_exist: bool = False) -> Check:
    """Whether `path` can be the games folder. Reads only; creates nothing. With `must_exist`
    a missing folder is a problem (used when a saved folder is read back)."""
    from gitfurl.prefixes import default_prefixes_root

    env = os.environ if env is None else env
    uid = os.getuid() if uid is None else uid
    raw = str(path)
    if not raw.strip():
        return Check(Path(raw), False, ("no folder was given",))
    if len(raw) > MAX_PATH_CHARS or "\n" in raw or "\0" in raw:
        return Check(Path(raw[:80]), False, ("the path is too long or holds a line break",))
    if not os.path.isabs(raw):
        return Check(Path(raw), False, ("use a full path that starts with /",))
    given = Path(os.path.normpath(raw))
    problems: list[str] = []
    notes: list[str] = []
    # Resolve the parent's links so the saved path has none (prefix delete needs that); the
    # last part itself must not be a link.
    parent_real = Path(os.path.realpath(given.parent))
    p = parent_real / given.name if given != Path("/") else given
    if p != given:
        notes.append(f"{given} goes through a link; gitfurl saves it as {p}")
    for candidate in dict.fromkeys((given, p)):
        why = location_problem(candidate, env, uid)
        if why:
            problems.append(f"{candidate} cannot be used: {why}")
            return Check(p, False, tuple(problems), tuple(notes))
    default = Path(os.path.normpath(default_prefixes_root(env)))
    is_default = same_folder(p, default) or same_folder(given, default)
    if is_default and not os.path.lexists(p) and not _portable_problem(env):
        return Check(default, True, notes=("this is the default folder; gitfurl makes it when "
                                           "it first needs it",), is_default=True)
    exists = False
    probe = p
    try:
        st = os.lstat(p)
        exists = True
    except FileNotFoundError:
        st = None
    except OSError as exc:
        return Check(p, False, (f"{p} could not be read ({exc.strerror})",), tuple(notes))
    if st is not None:
        if stat.S_ISLNK(st.st_mode):
            problems.append(f"{p} is a symbolic link; choose the folder it points to instead")
        elif not stat.S_ISDIR(st.st_mode):
            problems.append(f"{p} is not a folder")
        else:
            try:
                fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            except OSError as exc:
                problems.append(f"{p} could not be opened ({exc.strerror})")
            else:
                try:
                    fst = os.fstat(fd)
                finally:
                    os.close(fd)
                if (fst.st_dev, fst.st_ino) != (st.st_dev, st.st_ino):
                    problems.append(f"{p} changed while it was checked")
                elif fst.st_uid != uid:
                    problems.append(f"{p} belongs to another user; gitfurl uses only folders "
                                    "you own")
                elif not os.access(p, os.W_OK | os.X_OK):
                    problems.append(f"you cannot write in {p}")
                else:
                    try:
                        count = sum(1 for _ in zip(os.scandir(p), range(1000)))
                    except OSError:
                        count = 0
                    if count and not is_default:
                        notes.append("the folder is not empty; gitfurl lists each folder in it "
                                     "as a game in the Library (it never changes what it did "
                                     "not make)")
    else:
        if must_exist:
            return Check(p, False, (f"{p} does not exist (is its drive connected?)",),
                         tuple(notes), is_default=is_default)
        probe = p.parent
        try:
            pst = os.stat(probe)
        except OSError:
            problems.append(f"{probe} does not exist; choose a folder whose parent exists")
            return Check(p, False, tuple(problems), tuple(notes), is_default=is_default)
        if not stat.S_ISDIR(pst.st_mode):
            problems.append(f"{probe} is not a folder")
        elif not os.access(probe, os.W_OK | os.X_OK):
            problems.append(f"you cannot make a folder in {probe}")
    free = None
    try:
        sv = statvfs(probe)
        free = sv.f_bavail * sv.f_frsize
    except OSError:
        notes.append("the free space could not be read")
    fstype = None
    mount = mount_for(Path(os.path.realpath(probe)), mountinfo)
    if mount is None:
        notes.append("the file system could not be read from the mount table")
    else:
        point, fstype, source = mount
        sub = fstype.split(".", 1)[1] if fstype.startswith("fuse.") else None
        label = REFUSED_FS.get(fstype) or (REFUSED_FS.get(sub) if sub else None)
        if label and is_default and _portable_problem(env):
            problems.append(_portable_problem(env))
        elif label:
            problems.append(f"Wine prefixes need Linux file permissions and links; this drive "
                            f"uses {label}. Choose a folder on a drive formatted with a Linux "
                            "file system such as ext4, btrfs or xfs")
        elif fstype in NETWORK_FS or (sub and sub in {"sshfs", "rclone", "davfs2", "s3fs"}):
            notes.append(f"this is a network file system ({fstype}); games may be slow and "
                         "work only while it is connected")
        elif fstype in MEMORY_FS:
            notes.append(f"this folder is in memory ({fstype}); everything in it is lost when "
                         "the computer shuts down")
        if (removable(source, sysfs) or point.startswith("/run/media/")
                or point.startswith("/media/")):
            notes.append("this is a removable drive; its games work only while it is connected "
                         "(gitfurl uses the default folder while it is not)")
    if free is not None and free < LOW_SPACE and not problems:
        notes.append(f"only {size_text(free)} is free; many games need more")
    if is_default:
        notes.append("this is the default folder")
    return Check(p, not problems, tuple(problems), tuple(notes), free, fstype, exists,
                 is_default)


def _portable_problem(env=None) -> str | None:
    """Why the portable default games folder cannot hold prefixes (FAT, exFAT, NTFS), or None
    (also when portable mode is off)."""
    from gitfurl import paths

    return paths.prefix_problem(env)


# ---- the setting and the one-run choice ---------------------------------------------------

_run: dict[str, Path | None] = {"root": None}


def use_for_this_run(path) -> Check:
    """Use `path` as the games folder until clear_run() (gitfurl cli --games-folder). It must
    already exist and pass check(); it is not saved. Raises ValueError otherwise."""
    c = check(path, must_exist=True)
    if not c.ok:
        raise ValueError("--games-folder: " + "; ".join(c.problems))
    _run["root"] = c.path
    return c


def clear_run() -> None:
    _run["root"] = None


def saved(env=None) -> Path | None:
    """The folder saved in Settings, or None (the default). Not checked."""
    from gitfurl import installprefs

    value = installprefs.load_games_folder(installprefs.path_for(env))
    return Path(value) if value else None


def current(env=None, **check_kw) -> Where:
    """Where prefixes go now: the one-run folder, else the saved one if it passes check(),
    else the default (with `problem` saying why a saved one is not used)."""
    from gitfurl.prefixes import default_prefixes_root

    default = default_prefixes_root(env)
    if _run["root"] is not None:
        return Where(_run["root"], "run")
    chosen = saved(env)
    if chosen is None:
        return Where(default)
    c = check(chosen, env, must_exist=True, **check_kw)
    if c.is_default and c.ok:
        return Where(default)
    if not c.ok:
        return Where(default, "default", chosen, "; ".join(c.problems))
    return Where(c.path, "saved", chosen)


def save(path, env=None, **check_kw) -> tuple[Check | None, str | None]:
    """Save `path` as the games folder (None or the default folder clears the setting). The
    folder is checked again; a missing one is made with mode 0700 (its parent must exist).
    Returns (the check, a problem or None). Nothing is moved."""
    from gitfurl import installprefs

    target = installprefs.path_for(env)
    if path is None:
        return None, installprefs.save_games_folder(None, target)
    c = check(path, env, **check_kw)
    if not c.ok:
        return c, "the games folder was not saved: " + "; ".join(c.problems)
    if c.is_default:
        return c, installprefs.save_games_folder(None, target)
    if not c.exists:
        try:
            os.mkdir(c.path, 0o700)
        except OSError as exc:
            return c, f"the games folder could not be made: {exc.strerror or exc}"
        c = check(c.path, env, must_exist=True, **check_kw)
        if not c.ok:
            return c, "the games folder was not saved: " + "; ".join(c.problems)
    return c, installprefs.save_games_folder(str(c.path), target)


def blocked(env=None) -> str | None:
    """Why a run that creates or changes something must stop now, or None: the folder saved
    in Settings cannot be used (its drive is not connected, it is gone or read-only). gitfurl
    never puts a game on another disk than the one chosen; --games-folder for one run, or
    saving "Use the default", is the way out. Read-only views use current() and show it."""
    where = current(env)
    if where.source == "default":
        portable = _portable_problem(env)
        if portable:
            return (f"The default games folder {where.root} cannot be used: {portable}. Or "
                    "pass --games-folder for this run.")
    if not where.problem:
        return None
    return (f"The games folder you chose, {where.saved}, cannot be used now: {where.problem}. "
            "Connect the drive, or choose 'Use the default' in Settings, or pass "
            "--games-folder for this run.")


def protected_roots(env=None) -> list[Path]:
    """The folders a cleanup must never delete or contain: the games folder in use, the
    default one (it may still hold prefixes), the saved one even when it cannot be used now
    (as stored, and resolved), and gitfurl's own folders: in portable mode the portable folder
    and each of its subfolders, with the home folder's default games folder and log folder
    (they may hold what gitfurl made before)."""
    from gitfurl import paths
    from gitfurl.prefixes import default_prefixes_root, home_prefixes_root
    from gitfurl.runner import home_logs_root, logs_root

    roots = [current(env).root, default_prefixes_root(env)]
    chosen = saved(env)
    if chosen is not None:
        roots += [chosen, Path(os.path.realpath(chosen))]
    own = list(paths.own_folders(env))
    if own:
        roots += [*own, *(Path(os.path.realpath(p)) for p in own), logs_root(env),
                  home_prefixes_root(env), home_logs_root(env)]
    return list(dict.fromkeys(roots))


# ---- words for plans, the Library and the doctor --------------------------------------------

def _short(p: Path, env) -> str:
    home = str(_home(os.environ if env is None else env))
    text = str(p)
    return "~" + text[len(home):] if text.startswith(home + "/") else text


def plan_lines(prefix: Path | None = None, env=None) -> list[str]:
    """Lines for a plan: which games folder holds the prefix when it is not the default, and
    why a saved folder is not used now; in portable mode where prefixes and logs go. Empty for
    the default folder outside portable mode."""
    from gitfurl import paths

    portable = paths.plan_lines(env)
    if portable:
        return [*_plan_lines(prefix, env), *portable]
    return _plan_lines(prefix, env)


def _plan_lines(prefix: Path | None = None, env=None) -> list[str]:
    where = current(env)
    if where.problem:
        return [f"games folder: the folder saved in Settings ({where.saved}) cannot be used "
                f"now ({where.problem}); this plan uses the default folder {where.root}"]
    if not where.chosen or (prefix is not None and Path(prefix).parent != where.root):
        return []
    how = ("chosen for this run with --games-folder" if where.source == "run" else
           "the games folder chosen in Settings")
    return [f"games folder: {where.root} ({how})"]


def old_prefixes(env=None) -> list[str]:
    """Folders still in the default folder while another games folder is in use."""
    from gitfurl.prefixes import default_prefixes_root

    where = current(env)
    default = default_prefixes_root(env)
    if not where.chosen or same_folder(where.root, default) or not default.is_dir():
        return []
    try:
        return sorted(e.name for e in os.scandir(default) if e.is_dir(follow_symlinks=False))
    except OSError:
        return []


def old_note(env=None) -> str | None:
    """'3 games are still in the old folder ...', or None."""
    from gitfurl.prefixes import default_prefixes_root

    names = old_prefixes(env)
    if not names:
        return None
    n = len(names)
    what = "1 game is" if n == 1 else f"{n} games are"
    return (f"{what} still in the old folder {_short(default_prefixes_root(env), env)}; gitfurl "
            "leaves them there. To use them, choose \"Use the default\" in Settings (or "
            "--games-folder with that folder for one run).")


def describe(env=None) -> str:
    """One line for the doctor and the Settings page."""
    where = current(env)
    if where.problem:
        return (f"{where.root} (default; the saved folder {where.saved} cannot be used now: "
                f"{where.problem})")
    how = {"default": "default", "saved": "chosen in Settings",
           "run": "chosen for this run"}[where.source]
    c = check(where.root, env) if where.root.is_dir() else None
    facts = ""
    if c is not None and c.fstype:
        facts = f", {fs_label(c.fstype)}"
    if c is not None and c.free_bytes is not None:
        facts += f", {size_text(c.free_bytes)} free"
    return f"{where.root} ({how}{facts})"
