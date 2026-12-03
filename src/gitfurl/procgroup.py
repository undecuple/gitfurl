"""Small helpers shared by anything that starts Wine in its own process group."""

from __future__ import annotations

import fcntl
import os
import shutil
import signal
import stat
import struct
import sys
import threading
from pathlib import Path


class SigintGuard:
    """Hold SIGINT back on the main thread: remember it instead of raising KeyboardInterrupt.

    Outside the main thread (where Python never delivers SIGINT) it does nothing.
    """

    def __init__(self):
        self.hits = 0
        self._previous = None
        self._active = False

    def __enter__(self):
        if threading.current_thread() is threading.main_thread():
            try:
                self._previous = signal.signal(signal.SIGINT, self._note)
                self._active = True
            except (ValueError, OSError):
                pass
        return self

    def _note(self, signum, frame):
        self.hits += 1

    def release(self) -> None:
        """Put the previous SIGINT handler back. Safe to call more than once."""
        if self._active and self._previous is not None:
            self._active = False
            signal.signal(signal.SIGINT, self._previous)

    def __exit__(self, *exc):
        self.release()
        return False


def group_alive(pgid: int) -> bool:
    """True while a live (not zombie) process is in process group `pgid`. Read-only.

    The caller must keep the group leader unreaped, so the id cannot be reused meanwhile.
    """
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        try:
            with open(f"/proc/{entry}/stat", encoding="utf-8", errors="replace") as fh:
                fields = fh.read().rpartition(")")[2].split()
            if int(fields[2]) == pgid and fields[0] != "Z":
                return True
        except (OSError, ValueError, IndexError):
            continue
    return False


def group_members(pgid: int | None, proc: str = "/proc") -> list[int]:
    """The live (not zombie) processes of process group `pgid` (gitfurl's own run), from
    /proc/<pid>/stat only. Empty for None."""
    if pgid is None:
        return []
    found = []
    try:
        entries = os.listdir(proc)
    except OSError:
        return found
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            with open(f"{proc}/{entry}/stat", encoding="utf-8", errors="replace") as fh:
                fields = fh.read().rpartition(")")[2].split()
            if int(fields[2]) == pgid and fields[0] != "Z":
                found.append(int(entry))
        except (OSError, ValueError, IndexError):
            continue
    return sorted(found)


def wineserver_for(wine: str) -> str | None:
    """`wineserver` beside an absolute wine path, else found on PATH. Always an absolute path.

    A relative result (an empty or "." PATH entry) would resolve against the current
    directory, so it is refused.
    """
    if os.path.isabs(wine):
        beside = Path(wine).with_name("wineserver")
        if beside.is_file():
            return str(beside)
    found = shutil.which("wineserver")
    return found if found and os.path.isabs(found) else None


def wine_server_dir(prefix: Path, tmp: str = "/tmp") -> Path:
    """The folder a Wine server for `prefix` works in: <tmp>/.wine-<uid>/server-<dev>-<inode>,
    from the prefix folder's device and inode numbers (hex), as Wine names it. Reads the
    prefix folder's metadata only."""
    st = os.stat(prefix)
    return Path(tmp) / f".wine-{os.getuid()}" / f"server-{st.st_dev:x}-{st.st_ino:x}"


def wine_server_locked(env: dict[str, str]) -> bool | None:
    """Is Wine's server lock held for WINEPREFIX? None if the check is unavailable."""
    prefix = env.get("WINEPREFIX")
    if not prefix or sys.platform != "linux" or struct.calcsize("@l") != 8:
        return None
    # Linux LP64 struct flock: two shorts, aligned off_t start/length, pid_t, tail padding.
    # Ask whether a read lock over the whole file would conflict with Wine's write lock.
    flock = struct.Struct("@hhqqi4x")
    query = flock.pack(fcntl.F_RDLCK, os.SEEK_SET, 0, 0, 0)
    try:
        lock = wine_server_dir(Path(prefix)) / "lock"
        fd = os.open(lock, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None
            result = fcntl.fcntl(fd, fcntl.F_GETLK, query)
        finally:
            os.close(fd)
    except (OSError, ValueError):
        return None
    return flock.unpack(result)[0] == fcntl.F_WRLCK


def wine_server_stop_note(was_running: bool | None) -> str:
    """Explain what the snapshot before launch showed when stopping a Wine run."""
    if was_running is True:
        return ("this prefix's Wine server was already running before the run, so it was left "
                "running. Programs started through it may still run")
    if was_running is False:
        return "no Wine server was running before the run"
    return "could not tell whether the Wine server was running before the run"


def prefix_server_running(prefix: Path, proc: str = "/proc", tmp: str = "/tmp") -> str | None:
    """Why a Wine server for `prefix` seems to be running, or None. Read-only.

    It looks for a process whose working folder is the prefix's server folder (a Wine server
    works from there) and for a lock held on that folder's lock file (/proc/locks). A
    left-over socket of a server that has ended is not counted. Processes of other users
    cannot be looked at; their servers use other folders anyway.
    """
    try:
        sdir = wine_server_dir(Path(prefix), tmp)
    except OSError:
        return None
    if not os.path.isdir(sdir):
        return None
    want = str(sdir)
    try:
        entries = os.listdir(proc)
    except OSError:
        entries = []
    for entry in entries:
        if not entry.isdigit():
            continue
        try:
            if os.readlink(f"{proc}/{entry}/cwd") == want:
                return f"process {entry} works in this prefix's Wine server folder ({sdir})"
        except OSError:
            continue
    try:
        st = os.lstat(sdir / "lock")
    except OSError:
        return None
    try:
        with open(f"{proc}/locks", encoding="ascii", errors="replace") as fh:
            locks = fh.read(1 << 20).splitlines()
    except OSError:
        return None
    for line in locks:
        fields = line.split()
        if "->" in fields or len(fields) < 6:
            continue
        try:
            major, minor, inode = fields[5].split(":")
            if (int(major, 16), int(minor, 16), int(inode)) == \
                    (os.major(st.st_dev), os.minor(st.st_dev), st.st_ino):
                return f"the lock file of this prefix's Wine server is held ({sdir / 'lock'})"
        except ValueError:
            continue
    return None


# ---- Wine saves a prefix's settings when its server exits -------------------------------------
#
# A prefix's registry (system.reg, user.reg) is kept in its wineserver's memory and written to
# disk when that server exits, a few seconds after the last Wine program of the prefix ends.
# If gitfurl returned at once, anything that ends the session (a sandbox, a logout) could end
# the server before it wrote them, and gitfurl's own checks after the run would read the old
# files. So after Setup (and after wineboot) gitfurl runs this prefix's `wineserver -w`, which
# waits for that server to exit. It never stops or kills anything to make that happen.

SAVE_WAIT_S = 60.0
_LEFT_WAITING: list = []  # waiters still running after a timeout (they end with the server)


class ServerWait:
    """What became of the wait for this prefix's Wine server: a timeline row (what, why)."""

    def __init__(self, what: str, why: str, saved: bool = False):
        self.what, self.why, self.saved = what, why, saved

    def line(self) -> str:
        return f"{self.what}: {self.why}"


def wait_for_server(wine: str, env: dict[str, str], *, after: str = "Setup ended",
                    runtime: str = "wine", portable: bool = False, server: str | None = None,
                    timeout: float = SAVE_WAIT_S) -> ServerWait:
    """Run this prefix's `wineserver -w` (`env` carries WINEPREFIX) as an argument list in a
    process group of its own and wait up to `timeout` seconds for it. Nothing is killed: on a
    timeout the waiter is left to end by itself when the server exits. `server` replaces
    wineserver_for(wine) (tests). A Ctrl-C ends the wait only. Never raises."""
    import subprocess
    import time

    if portable:
        return ServerWait(
            "Wine's settings were not waited for (portable run)",
            "bwrap owns the run's processes: this prefix's Wine server ran inside the sandbox "
            "and ended with it, so gitfurl could not wait for it; settings Setup wrote in its "
            "last seconds may not have been saved")
    if runtime == "proton" or os.path.basename(wine) == "umu-run":
        return ServerWait(
            "Wine's settings were not waited for (Proton)",
            "Proton's Wine server runs inside the runtime's container; it saves the prefix's "
            "settings when it exits, a few seconds after the last program")
    server = server or wineserver_for(wine)
    if not server:
        return ServerWait(
            "Wine's settings were not waited for",
            "wineserver was not found; Wine saves the prefix's settings when this prefix's "
            "server exits, a few seconds after the last Wine program")
    t0 = time.monotonic()
    try:
        proc = subprocess.Popen([server, "-w"], env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
    except OSError as exc:
        return ServerWait("Could not wait for this prefix's Wine server",
                          f"wineserver -w did not start ({exc.strerror or exc}); its settings "
                          "are saved when it exits")
    try:
        status = proc.wait(timeout)
    except subprocess.TimeoutExpired:
        _LEFT_WAITING.append(proc)
        return ServerWait(f"Wine's server for this prefix is still running ({timeout:g} s)",
                          "its settings are saved when it exits; nothing was stopped")
    except KeyboardInterrupt:
        _LEFT_WAITING.append(proc)
        return ServerWait("The wait for this prefix's Wine server was stopped (Ctrl-C)",
                          "its settings are saved when it exits; nothing was stopped")
    took = time.monotonic() - t0
    if status != 0:
        return ServerWait("Could not confirm that Wine saved the prefix's settings",
                          f"wineserver -w exited with status {status}")
    return ServerWait("Wine saved the prefix's settings",
                      f"this prefix's Wine server exited {took:.0f} s after {after} "
                      "(wineserver -w); it writes the registry when it exits", saved=True)
