"""Prefix naming and location. Nothing here creates or modifies a prefix."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def validate_prefix_name(name: str) -> str:
    if not _NAME_RE.fullmatch(name):
        raise ValueError(
            "invalid prefix name: use 1-64 letters, digits, '-' or '_', starting with a "
            "letter or digit"
        )
    return name


def default_prefixes_root(env: dict[str, str] | None = None) -> Path:
    """$XDG_DATA_HOME/gitfurl/prefixes (or ~/.local/share/gitfurl/prefixes); in portable mode
    prefixes/ in the portable folder (gitfurl.paths)."""
    from gitfurl import paths

    env = os.environ if env is None else env
    portable = paths.prefixes_dir(env)
    if portable is not None:
        return portable
    return home_prefixes_root(env)


def home_prefixes_root(env: dict[str, str] | None = None) -> Path:
    """The home folder's default games folder, also in portable mode (it may hold prefixes
    made before, so cleanups protect it)."""
    env = os.environ if env is None else env
    base = env.get("XDG_DATA_HOME") or str(Path(env.get("HOME", "~")).expanduser() / ".local/share")
    return Path(base) / "gitfurl" / "prefixes"


def prefixes_root(env: dict[str, str] | None = None) -> Path:
    """The games folder: the one chosen for this run or saved in Settings when it passes
    gamesfolder.check(), else default_prefixes_root()."""
    from gitfurl.gamesfolder import current

    return current(env).root


def prefix_path(name: str, env: dict[str, str] | None = None) -> Path:
    return prefixes_root(env) / validate_prefix_name(name)


WINEBOOT_TIMEOUT_S = 300

# Written into a prefix gitfurl creates before wineboot starts, and removed only when
# wineboot exits with status 0. While it is there the prefix is incomplete (creating it
# stopped, timed out or failed), and the native route does not unpack into it.
INCOMPLETE_MARKER = "gitfurl-incomplete"


def incomplete_marker(prefix: Path) -> Path | None:
    """The prefix's incomplete marker if it is there, else None. Reads one name only."""
    marker = Path(prefix) / INCOMPLETE_MARKER
    return marker if os.path.lexists(marker) else None


def child_env(base: dict[str, str], overrides: dict[str, str]) -> dict[str, str]:
    """The environment for a Wine child: yours, minus inherited WINE* settings, plus overrides.

    Variables such as WINEARCH or WINEDLLOVERRIDES from your shell could change how the
    installer runs without the plan showing it, so they are not passed on. Set them through
    gitfurl's options (for example --wine-debug), which the plan and the event log show.
    """
    kept = {k: v for k, v in base.items() if not k.startswith("WINE")}
    return {**kept, **overrides}


def list_prefixes(env: dict[str, str] | None = None) -> list[str]:
    root = prefixes_root(env)
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir())


# For wineboot only: Wine's Mono and Gecko install dialogs stay off, so creating a prefix
# needs no answer and Wine downloads nothing. The prefix then has no Mono (.NET) or Gecko
# (Internet Explorer parts); most installers need neither.
QUIET_WINEBOOT_ENV = {"WINEDLLOVERRIDES": "mscoree,mshtml="}

# For every Wine process gitfurl starts in its prefixes (wineboot and the installer, with
# Wine or Proton): Wine's menu builder stays off, so Wine writes no .desktop entries, MIME
# types, icons or menu folders into your XDG data folder (they would still point at the
# prefix after it is deleted). A setup's own shortcuts come only from the opt-in
# setup-entries step (setup_entries.py).
MENU_BUILDER_OFF = "winemenubuilder.exe=d"
MENU_OVERRIDE = {"WINEDLLOVERRIDES": MENU_BUILDER_OFF}
MENU_LINE = (f"Wine's menu builder is off (WINEDLLOVERRIDES={MENU_BUILDER_OFF}), so Wine adds "
             "no menu entries or file types to your desktop")

# For a Setup run only, unless the user allows its sound (the window's "Mute Setup's sound",
# on by default; the command line's --setup-sound): Wine's audio drivers are off, so music a
# setup script plays is not heard. Wine's Unix audio drivers by their DLL names (Wine 9 to
# 11: ALSA, PulseAudio, OSS, and Core Audio on macOS); a name a build does not have is
# ignored. Never for wineboot, a shortcut or the prefix's registry: the program keeps its
# sound.
AUDIO_DRIVERS_OFF = "winealsa.drv,winepulse.drv,wineoss.drv,winecoreaudio.drv=d"
SOUND_LINE = "Setup's sound is muted (Wine's audio drivers are off for this run only)"

WINE_ADDONS_OPTION = "--wine-addons"


def _dll_key(name: str) -> str:
    name = name.strip().lower()
    return name[:-4] if name.endswith(".exe") else name


def merge_dll_overrides(current: str | None, *entries: str) -> str:
    """The WINEDLLOVERRIDES value `current` with each of `entries` ("dll[,dll...]=mode")
    added once, joined with Wine's ';' separator.

    What is already there is kept, in its order. A DLL that already has the entry's mode is
    not added again; a DLL that an earlier entry gives another mode is taken out of that
    entry, so the value holds one rule per DLL and the added one decides. Pure.
    """
    parts = [p.strip() for p in (current or "").split(";") if p.strip()]
    for entry in entries:
        dlls, _, mode = entry.partition("=")
        names = [d.strip() for d in dlls.split(",") if d.strip()]
        want = {_dll_key(d) for d in names}
        have: set[str] = set()
        kept: list[str] = []
        for part in parts:
            pdlls, eq, pmode = part.partition("=")
            pnames = [d.strip() for d in pdlls.split(",") if d.strip()]
            if not eq or not want & {_dll_key(d) for d in pnames}:
                kept.append(part)
            elif pmode.strip() == mode.strip():
                have.update(_dll_key(d) for d in pnames)
                kept.append(part)
            else:
                rest = [d for d in pnames if _dll_key(d) not in want]
                if rest:
                    kept.append(f"{','.join(rest)}={pmode}")
        missing = [d for d in names if _dll_key(d) not in have]
        if missing:
            kept.append(f"{','.join(missing)}={mode}")
        parts = kept
    return ";".join(parts)


def without_wine_menus(env: dict[str, str]) -> dict[str, str]:
    """A copy of `env` (the overrides for a Wine child) with MENU_BUILDER_OFF merged into
    its WINEDLLOVERRIDES (merge_dll_overrides); a value already there is kept."""
    out = dict(env)
    out["WINEDLLOVERRIDES"] = merge_dll_overrides(out.get("WINEDLLOVERRIDES"), MENU_BUILDER_OFF)
    return out


def setup_env(env: dict[str, str], mute: bool) -> dict[str, str]:
    """The overrides for a Setup run: `env` with the menu builder off (without_wine_menus)
    and, when `mute`, AUDIO_DRIVERS_OFF merged into WINEDLLOVERRIDES as well."""
    out = without_wine_menus(env)
    if mute:
        out["WINEDLLOVERRIDES"] = merge_dll_overrides(out["WINEDLLOVERRIDES"],
                                                      AUDIO_DRIVERS_OFF)
    return out


def wineboot_env(runtime: str = "wine", addon_prompts: bool = False) -> dict[str, str]:
    """The environment wineboot gets besides the runtime's own: QUIET_WINEBOOT_ENV for the
    wine runtime unless the user wants Wine's Mono and Gecko prompts (Proton (umu-run) sets
    up its own prefix and ships these parts itself), and the menu-builder override always."""
    quiet = runtime == "wine" and not addon_prompts
    return without_wine_menus(dict(QUIET_WINEBOOT_ENV) if quiet else {})


def with_wineboot_env(base: dict[str, str], runtime: str = "wine",
                      addon_prompts: bool = False) -> dict[str, str]:
    """`base` plus wineboot_env(...), with WINEDLLOVERRIDES merged (merge_dll_overrides)
    rather than replaced, so an override already in the plan is kept for wineboot too."""
    out = dict(base)
    for key, value in wineboot_env(runtime, addon_prompts).items():
        out[key] = (merge_dll_overrides(out.get(key), *value.split(";"))
                    if key == "WINEDLLOVERRIDES" else value)
    return out


def wineboot_line(runtime: str = "wine", addon_prompts: bool = False,
                  option: str = WINE_ADDONS_OPTION) -> str | None:
    """One plan line saying how wineboot treats Wine's Mono and Gecko prompts, or None."""
    if runtime != "wine":
        return None
    if addon_prompts:
        return ("wineboot: Wine may show its Mono and Gecko install dialogs; answering Install "
                "makes Wine download them (a network download that gitfurl does not make)")
    env = " ".join(f"{k}={v}" for k, v in QUIET_WINEBOOT_ENV.items())
    return (f"wineboot: {env} for that command only, so Wine's Mono and Gecko install dialogs "
            "do not appear and Wine downloads nothing; the prefix then has no Mono (.NET) or "
            "Gecko (Internet Explorer parts), which most installers do not need. To have "
            f"Wine offer them, use {option}")


def plan_create(name: str, wine: str, env: dict[str, str] | None = None,
                extra_env: dict[str, str] | None = None) -> dict:
    """Describe what creating a prefix would do. Has no side effects. Wine's menu builder is
    always off for wineboot (MENU_BUILDER_OFF merged into `extra_env`)."""
    path = prefix_path(name, env)
    return {
        "path": path,
        "argv": [wine, "wineboot", "--init"],
        "env_overrides": without_wine_menus({**(extra_env or {}), "WINEPREFIX": str(path)}),
    }


def _cleanup_group(proc, env: dict[str, str], wine: str, grace_s: float, guard,
                   server_was_running: bool | None) -> list[str]:
    """End the group `proc` leads, then apply the Wine server stop rule. Returns notes.

    The leader is never reaped here until the end (liveness is read from /proc), so its
    group id stays ours. KILL goes to the group whenever any member is left after the grace
    period, even if the leader itself already exited on TERM. A Ctrl-C held by `guard` ends
    the grace wait early. Every step runs even if an earlier one fails.
    """
    import signal
    import subprocess
    import time

    from gitfurl.procgroup import group_alive, wine_server_stop_note, wineserver_for

    notes: list[str] = []
    pgid = proc.pid

    def wait_gone(seconds: float, interruptible: bool) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end and not (interruptible and guard.hits) and group_alive(pgid):
            time.sleep(0.05)
        return not group_alive(pgid)

    try:
        if group_alive(pgid):
            for sig, seconds in ((signal.SIGTERM, grace_s), (signal.SIGKILL, 3.0)):
                try:
                    os.killpg(pgid, sig)
                except (ProcessLookupError, PermissionError):
                    pass
                if wait_gone(seconds, sig == signal.SIGTERM):
                    break
                if sig == signal.SIGTERM:
                    notes.append("a second Ctrl-C ended the wait: remaining processes were "
                                 "force-killed" if guard.hits else
                                 f"some processes did not stop within {grace_s:g} s and were "
                                 "force-killed")
            if group_alive(pgid):
                notes.append("could not confirm that every process it started had ended")
            else:
                notes.append("the processes it started were stopped")
        else:
            notes.append("no process it started was still running")
    except Exception as exc:  # noqa: BLE001 - cleanup must go on to the next step
        notes.append(f"stopping the processes failed: {exc}")
    server = None
    if os.path.basename(wine) == "umu-run":
        # Proton's Wine server runs inside the runtime's container, from Proton's own build; a
        # host wineserver of another version is not a safe way to reach it (the install's
        # Stop skips it for Proton too).
        notes.append("with Proton, its own Wine server was not asked to exit (it runs inside "
                     "the runtime's container); it may keep running")
    else:
        notes.append(wine_server_stop_note(server_was_running))
        if server_was_running is not True:
            server = wineserver_for(wine)
            if not server:
                notes.append("wineserver was not found, so this prefix's Wine server was not "
                             "asked to exit")
    if server:
        try:
            done = subprocess.run([server, "-k"], env=env, timeout=30, check=False,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            notes.append("asked this prefix's Wine server to exit (wineserver -k)"
                         if done.returncode == 0 else
                         f"wineserver -k for this prefix exited with status {done.returncode}")
        except (OSError, subprocess.TimeoutExpired) as exc:
            notes.append(f"could not ask this prefix's Wine server to exit: {exc}")
    try:
        proc.wait(timeout=10)  # reap last
    except subprocess.TimeoutExpired:
        notes.append("the first process did not end within 10 s of the stop (it may be stuck "
                     "in the kernel); it was not waited for further")
    return notes


class PrefixStopped(Exception):
    """Stop was asked for (a Stop button) while wineboot ran. `notes` says what was done."""


STOP_POLL_S = 0.2


def _own(done):
    """Mark a result of run_in_group's own process group (a stand-in in tests has no mark)."""
    done.own_group = True
    return done


def run_in_group(argv: list[str], env: dict[str, str], timeout: float, wine: str,
                 grace_s: float = 5.0, should_stop=None):
    """Run argv in its own process group and wait up to `timeout` seconds.

    On a timeout or Ctrl-C, send TERM and then KILL to that group. Ask this prefix's Wine
    server to exit if the check before launch found a free lock or was unavailable. A second
    Ctrl-C during cleanup shortens the grace wait. The exception that ends the wait
    (subprocess.TimeoutExpired or KeyboardInterrupt) is re-raised with a `notes` list saying
    what was done.

    `should_stop` (a callable, for a Stop button on another thread) is asked every
    STOP_POLL_S seconds; when it returns true the group is ended the same way and
    PrefixStopped is raised.
    """
    import subprocess

    from gitfurl.procgroup import SigintGuard, wine_server_locked

    guard = SigintGuard()
    guard.__enter__()  # a Ctrl-C from here to the wait is held, then replayed
    try:
        server_was_running = (wine_server_locked(env) if os.path.basename(wine) != "umu-run"
                              else None)
        proc = subprocess.Popen(argv, env=env, start_new_session=True)
        try:
            guard.release()
            if guard.hits:
                raise KeyboardInterrupt
            if should_stop is None:
                return _own(subprocess.CompletedProcess(argv, proc.wait(timeout)))
            deadline = time.monotonic() + timeout
            while True:
                if should_stop():
                    raise PrefixStopped("stopped while the prefix was being created")
                left = deadline - time.monotonic()
                if left <= 0:
                    raise subprocess.TimeoutExpired(argv, timeout)
                try:
                    return _own(subprocess.CompletedProcess(argv,
                                                            proc.wait(min(STOP_POLL_S, left))))
                except subprocess.TimeoutExpired:
                    continue
        except BaseException as exc:
            guard.hits = 0  # a Ctrl-C held before the start is this exception, not a second one
            guard.__enter__()
            exc.notes = _cleanup_group(proc, env, wine, grace_s, guard, server_was_running)
            raise
    finally:
        guard.release()


def create_prefix(name: str, wine: str, env: dict[str, str] | None = None, run=None,
                  extra_env: dict[str, str] | None = None, wrap=None, should_stop=None,
                  on_saved=None) -> int:
    """Create a dedicated prefix. Refuses to touch an existing path. Returns wine's exit status.

    An empty marker file (INCOMPLETE_MARKER) is written in the new folder before wineboot
    starts and removed when wineboot exits with status 0.

    Without an injected `run` (tests), wineboot runs in its own process group so a timeout
    or Ctrl-C can end it and its helpers (see run_in_group). `wrap`, if given, turns the
    wineboot argv into the argv to start (the memory limit's systemd-run scope).
    `should_stop` lets a Stop button end wineboot (see run_in_group); PrefixStopped is then
    raised and the folder is kept with its marker, so it is never used as a complete prefix.
    After wineboot exits with status 0, gitfurl waits for the prefix's Wine server to exit
    (procgroup.wait_for_server), so the new prefix's registry is on disk; `on_saved(wait)`
    gets the procgroup.ServerWait. The runtime used is then recorded (gitfurl.prefixrecord:
    a 0600 file beside gitfurl's logs).
    """
    import subprocess

    from gitfurl.gamesfolder import blocked

    stop = blocked(env)
    if stop:  # never make the prefix on another disk than the one chosen
        raise RuntimeError(f"{stop} Nothing was created")
    plan = plan_create(name, wine, env, extra_env)
    path: Path = plan["path"]
    if path.exists():
        raise FileExistsError(f"prefix path already exists, not touching it: {path}")
    marker = path / INCOMPLETE_MARKER
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.mkdir(mode=0o700)
        os.close(os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600))
    except KeyboardInterrupt as exc:
        exc.notes = ["wineboot had not been started yet; nothing was run"]
        raise
    child = child_env(os.environ if env is None else env, plan["env_overrides"])
    argv = wrap(plan["argv"]) if wrap else plan["argv"]
    try:
        if run is None:
            proc = run_in_group(argv, env=child, timeout=WINEBOOT_TIMEOUT_S, wine=wine,
                                should_stop=should_stop)
        else:
            proc = run(argv, env=child, timeout=WINEBOOT_TIMEOUT_S, check=False)
    except PrefixStopped as exc:
        done = "; ".join(getattr(exc, "notes", [])) or "no cleanup details"
        raise PrefixStopped(
            f"creating the prefix was stopped ({path}). What gitfurl did: {done}. The prefix "
            "folder was kept and is marked incomplete, so gitfurl will not use it; delete the "
            "folder yourself before using that name again.") from exc
    except subprocess.TimeoutExpired as exc:
        done = "; ".join(getattr(exc, "notes", [])) or "no cleanup details"
        raise RuntimeError(
            f"creating the prefix timed out after {WINEBOOT_TIMEOUT_S} s ({path}). What "
            f"gitfurl did: {done}. The prefix folder was kept; it may be incomplete.") from exc
    if proc.returncode == 0:
        if getattr(proc, "own_group", False):  # wineboot really ran here
            from gitfurl.procgroup import wait_for_server

            done = wait_for_server(wine, child, after="wineboot ended")
            if on_saved is not None:
                on_saved(done)
        try:  # only the marker this call wrote; the prefix is complete now
            marker.unlink()
        except FileNotFoundError:
            pass
        from gitfurl.prefixrecord import record_runtime

        record_runtime(name, wine, "prefix creation", prefix=path,
                       proton_path=(extra_env or {}).get("PROTONPATH"), env=env)
    return proc.returncode
