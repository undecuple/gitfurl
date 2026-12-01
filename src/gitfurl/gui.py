"""Graphical interface (tkinter). A thin layer over the shared core.

The window never runs anything by itself: creating a prefix or running an installer
each needs a confirmation dialog that shows what will happen.
"""

from __future__ import annotations

import os
import queue
import shutil
import stat
import threading
from dataclasses import replace
from pathlib import Path

from gitfurl import __version__
from gitfurl import activity
from gitfurl import approval
from gitfurl import summary as whatmod
from gitfurl import scan as scanmod
from gitfurl.cleanup import MODES, perform_cleanup, plan_cleanup
from gitfurl.detect import clean as describe_clean
from gitfurl.detect import describe as describe_detection
from gitfurl.detect import detect
from gitfurl.doctor import dependency_previews, run_doctor
from gitfurl.memlimit import availability as memory_availability
from gitfurl.memlimit import describe as describe_memory
from gitfurl.namelinks import plan_staging, propose_for, run_staged, staged_plan
from gitfurl.prefixes import (
    MENU_LINE,
    PrefixStopped,
    create_prefix,
    incomplete_marker,
    list_prefixes,
    plan_create,
    prefixes_root,
    validate_prefix_name,
    wineboot_env,
    wineboot_line,
)
from gitfurl.preflight import measure
from gitfurl.safety import ROOT_MESSAGE, running_as_root
from gitfurl.runner import (
    CANCEL_REMAINS,
    RUNTIMES,
    RunControl,
    RunOptions,
    build_plan,
    describe_result,
    logs_root,
    run_tracked,
    runtime_env,
    validate_installer,
)
from gitfurl import gamesfolder, installprefs, viewprefs
from gitfurl.gamesfolder import plan_lines, protected_roots
from gitfurl.theme import FG, MUTED, RADIUS, SIDE, SPACE, TYPE  # noqa: F401

APP_CLASS = "gitfurl"  # the window class; desktop entries use StartupWMClass=Gitfurl
LOG_VIEW_BYTES = 512 << 10

WARNING = (
    "A Wine prefix is not a sandbox: the installer can reach files your user can reach.\n"
    "Only run installers you are authorised to use and have chosen to trust."
)


PORTABLE_NOTE = (
    "Runs Setup in bwrap with the network off and reduced access to your files. "
    "Downloads may fail rather than be skipped. Prefix creation runs outside bwrap. "
    "Not a security boundary.")


def short_path(path: Path) -> str:
    """Show a path with ~ for the home folder."""
    home = str(Path.home())
    text = str(path)
    return "~" + text[len(home):] if text.startswith(home + "/") else text


def read_log_tail(path: Path) -> str:
    """Read a bounded window of a private run log and clean it for display."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            raise OSError("expected a private regular file")
        start = max(0, info.st_size - LOG_VIEW_BYTES)
        data = os.pread(fd, LOG_VIEW_BYTES, start)
    finally:
        os.close(fd)
    text = data.decode("utf-8", errors="replace").rstrip("\n")
    body = "\n".join(describe_clean(line.removesuffix("\r"), 2000) for line in text.split("\n"))
    return f"(the first {start} bytes are not shown)\n{body}" if start else body


def describe_environment(report: dict) -> str:
    lines = [f"platform: {report['platform']}"]
    for key in ("wine", "bwrap"):
        t = report[key]
        lines.append(f"{t.name}: " + (f"unavailable ({t.problem})" if t.problem else t.version))
    return "\n".join(lines)


def portable_option_state(runtime: str, bwrap_path: str | None) -> tuple[bool, str]:
    """(available, reason) for the portable toggle. The reason is shown next to it."""
    if runtime != "wine":
        return False, "Not available with the proton runtime (untested under bwrap)."
    if not bwrap_path:
        return False, "Not available: bwrap (bubblewrap) was not found on PATH."
    return True, PORTABLE_NOTE


SCAN_NOTE = "Scans the installer and its folder first; a match or scan error stops the run."


def scan_option_state(clamscan_path: str | None) -> tuple[bool, str]:
    """(available, reason) for the ClamAV scan toggle. The reason is shown next to it."""
    if not clamscan_path:
        return False, ("Not available: clamscan was not found on PATH. gitfurl does not "
                       "install ClamAV.")
    return True, SCAN_NOTE


MEMORY_TITLE = "Limit memory (reduces the chance of running out)"
MEMORY_NOTE = ("On by default. Slows, then stops, a run that uses too much memory; the plan "
               "shows the limits.")


UNATTENDED_TITLE = "Install without the installer's windows (Inno Setup only)"
UNATTENDED_NOTE = "Inno Setup only: Setup runs without its windows and takes the answers chosen here."


def unattended_for(installer, prefix: str, enabled: bool, now=None, choices=None):
    """The UnattendedPlan for the window, or None when off. Reads the installer's headers
    only. Raises ValueError when the installer is not Inno Setup. `choices` (a
    setup_choices.Picked) adds Inno's switches for the answers in the Setup's choices card."""
    return setup_plans_for(installer, prefix, enabled, now, choices)[0]


def setup_plans_for(installer, prefix: str, unattended: bool, now=None, choices=None,
                    dest: str = ""):
    """(UnattendedPlan or None, WizardFolder or None, `choices` with the chosen folder) for a
    Setup run from the window: the unattended switch, the Install folder row's text `dest`
    (empty or C:\\Games\\<prefix>: the route's default) and the Setup's choices card, as
    unattended.setup_folder_plans builds them for the command line. Reads the installer's
    headers only. Raises ValueError."""
    from gitfurl.unattended import dest_from_window, folder_of, setup_folder_plans

    plans = setup_folder_plans(prefix, detect(installer), unattended=unattended,
                               dest=dest_from_window(dest, prefix), now=now, choices=choices)
    target, chosen = folder_of(*plans)
    if choices is not None and chosen:
        choices = replace(choices, folder=target)
    return (*plans, choices)


def memory_limit_problem(enabled: bool, avail=None, meminfo: str = "/proc/meminfo") -> str | None:
    """Why Run must stay off for the memory limit, or None. Reads files only."""
    if not enabled:
        return None
    _lines, problem = describe_memory(True, avail if avail is not None else memory_availability(),
                                      meminfo)
    if problem is None:
        return None
    return f"{problem}. Turn off '{MEMORY_TITLE}' to run without it."


LINK_NAMES_TITLE = "Link the archives under the names the setup expects"
LINK_NAMES_NOTE = ("Off by default. When the setup expects archives that are missing and the "
                   "folder holds one matching numbered series under another name, Setup runs "
                   "from a folder of links that gitfurl makes and deletes; your files are not "
                   "renamed.")


def window_links(installer, prefix: str, enabled: bool, portable: bool = False, now=None):
    """(namelinks.Staging or None, plan lines, LinkProposal or None) for the window's link
    switch. Reads the setup data and the folder's names only. Raises ValueError when the
    links cannot be used."""
    if not enabled:
        return None, [], None
    links = propose_for(Path(installer))
    if not links.ok:
        return None, [*links.lines(), "  Setup runs from the installer's own folder"], links
    if portable:
        raise ValueError(f"'{LINK_NAMES_TITLE}' cannot be combined with the portable install: "
                         "the sandbox does not see the staging folder. Turn one of them off")
    staging = plan_staging(Path(installer), links, prefix, now=now)
    return staging, staging.describe(), links


def describe_plan(installer: str, prefix: str, runtime: str = "wine",
                  proton_path: str | None = None, portable: bool = False,
                  scan: bool = False, memory_limit: bool = False, unattended: bool = False,
                  now=None, wine_addons: bool = False,
                  link_names: bool = False, choices=None,
                  dest: str = "") -> tuple[str, str | None]:
    """Return (preview text, error). No side effects: the scan is described, never run; the
    memory limit lines read files only; with link_names the staging folder and its links are
    described, never made. `choices`: the Setup's choices card (a setup_choices.Picked).
    `dest`: the Install folder row (passed to Setup with /DIR=; see setup_plans_for); a
    chosen folder that exists already is the error."""
    if not installer.strip():
        return "", "Choose an installer file."
    if not prefix.strip():
        return "", "Choose or create a prefix."
    try:
        scan_plan = scanmod.build_scan_plan(validate_installer(installer.strip()),
                                            scanmod.find_clamscan()) if scan else None
        unattended_plan, wizard, choices = setup_plans_for(
            validate_installer(installer.strip()), prefix.strip(), unattended, now, choices,
            dest)
        plan = build_plan(validate_installer(installer.strip()), prefix.strip(),
                          runtime=runtime, proton_path=proton_path, portable=portable,
                          scan=scan_plan, memory_limit=memory_limit,
                          unattended=unattended_plan, wizard_folder=wizard,
                          wine_addons=wine_addons)
        portable_lines = []
        if portable:
            from gitfurl.portable import check_portable_supported, describe_portable, find_bwrap

            bwrap, penv = find_bwrap(), dict(os.environ)
            installer_path = validate_installer(installer.strip())
            wine = shutil.which("wine") or "wine"
            wrapped = replace(plan, argv=[wine, *plan.argv[1:]])
            check_portable_supported(wrapped, bwrap, penv, installer_path)
            portable_lines = describe_portable(wrapped, bwrap, installer_path, penv,
                                               full_argv=True)
        staging, link_lines, _links = window_links(validate_installer(installer.strip()),
                                                   prefix.strip(), link_names, portable, now)
        if staging is not None:
            plan = staged_plan(plan, staging)
    except ValueError as exc:
        return "", str(exc)
    folder_stop = setup_folder_stop(plan)
    if folder_stop:
        return "", folder_stop
    text = (
        f"command:     {plan.preview()}\n"
        f"prefix:      {plan.prefix}\n"
        + "".join(f"             {ln}\n" for ln in plan_lines(plan.prefix))
        + f"working dir: {plan.cwd}\n"
        + "".join(f"env:         {k}={v}\n" for k, v in plan.env_overrides.items())
        + f"desktop:     {MENU_LINE} (wineboot and Setup)\n"
    )
    boot = boot_line(plan.runtime, wine_addons) if not plan.prefix.is_dir() else None
    if boot:
        text += f"if created:  {boot}\n"
    if portable_lines:
        text += "\n".join(portable_lines) + "\n"
    if link_lines:
        text += "\n".join(link_lines) + "\n"
    if plan.unattended is not None:
        text += "\n".join(plan.unattended.describe(plan.prefix)) + "\n"
    if plan.wizard_folder is not None:
        text += "\n".join(plan.wizard_folder.describe(plan.prefix)) + "\n"
    if choices is not None:
        text += "\n".join(choices.lines()) + "\n"
    if scan_plan is not None:
        text += "\n".join(scanmod.describe_scan_plan(scan_plan)) + "\n"
    text += "\n".join(describe_memory(memory_limit, memory_availability() if memory_limit
                                      else None)[0])
    return text.rstrip(), None


def setup_folder_stop(plan) -> str | None:
    """Why the chosen install folder cannot be passed to Setup now (it exists already), in the
    window's words, or None. Reads lstat and folder listings only."""
    from gitfurl.unattended import folder_of, setup_folder_problem

    target, chosen = folder_of(plan.unattended, plan.wizard_folder)
    problem = setup_folder_problem(plan.prefix, target, chosen) if target else None
    return f"{problem[0].upper()}{problem[1:]}." if problem else None


WINE_ADDONS_TITLE = "Let Wine offer Mono and Gecko when it creates a prefix"
WINE_ADDONS_NOTE = ("Off by default: a prefix gitfurl creates with Wine gets no Mono (.NET) or "
                    "Gecko (Internet Explorer parts), so creating it needs no answer and Wine "
                    "downloads nothing. Most installers need neither. Turn this on to have Wine "
                    "show its install dialogs (answering Install downloads them). Not used for "
                    "Proton or the native route.")


def boot_line(runtime: str, addons: bool) -> str | None:
    """The window's line on how a new prefix is booted (wineboot_line in its words)."""
    return wineboot_line(runtime, addons, option=f"'{WINE_ADDONS_TITLE}'")


BAD_INDEX_CRC_TITLE = "Read archives with a bad index or footer CRC (native route)"
BAD_INDEX_CRC_NOTE = ("Off by default, for this installer only. Warns before reading; each file's "
                      "own CRC is still checked, and a file that fails is not kept unless the "
                      "next switch is on.")
KEEP_BAD_CRC_TITLE = "Keep files whose CRC-32 does not match (native route)"
KEEP_BAD_CRC_NOTE = ("Off by default, for this installer only. A file whose CRC-32 does not match "
                     "the archive is kept and listed instead of removed. gitfurl cannot tell a "
                     "damaged file from an archive with wrong checksums: only for an installer "
                     "you trust. Sizes must still match; nothing is overwritten.")


ask_approval = approval.ask  # module level, so a test driver can answer it


def crc_switches_reset(previous, current) -> bool:
    """True when the CRC switches must go back to off: another installer was chosen. They
    apply to one installer's run only and are never remembered."""
    return previous is not None and str(previous).strip() != str(current).strip()


SETUP_INSTEAD_TITLE = "Run Setup instead (Wine/Proton route)"
SETUP_INSTEAD_NOTE = ("Off by default: when the installer's payload is FreeArc archives gitfurl "
                      "can read, gitfurl unpacks them itself and Setup is not run (the plan says "
                      "what is skipped). Turn this on to have Setup run and do all of its own "
                      "steps.")

SETUP_ENTRIES_TITLE = "Add the setup's registry entries and shortcuts (native route)"
SETUP_ENTRIES_NOTE = ("Off by default. After a complete unpack, gitfurl also writes the "
                      "registry values and menu entries the setup itself declares, where it "
                      "can do so exactly, without running Wine. The plan lists each one and "
                      "each skipped entry. On the Wine/Proton route Setup writes its own.")

DEST_TITLE = "Install folder"
DEST_NOTE = "A new folder on drive C: for either route; default C:\\Games\\<prefix>, must not exist yet."
DEST_NO_BROWSE = ("Browse is off: the prefix does not exist yet (it is created first). Type "
                  "the Windows path instead (default C:\\Games\\<prefix>); it is checked again "
                  "once the prefix exists.")
DEST_WINE = ("Setup route, Inno Setup only: passed to Setup (its wizard shows it as the "
             "default); left at C:\\Games\\<prefix>, the wizard keeps its own.")


def destination_browse_state(prefix_path: Path) -> tuple[bool, str]:
    """(Browse enabled, the row's note): Browse needs the prefix's own drive_c folder (a real
    folder, not a link)."""
    drive_c = Path(prefix_path) / "drive_c"
    ok = (Path(prefix_path).is_dir() and not Path(prefix_path).is_symlink()
          and drive_c.is_dir() and not drive_c.is_symlink())
    return (True, DEST_NOTE) if ok else (False, DEST_NO_BROWSE)


def destination_last_part(text: str, prefix_name: str) -> str:
    """The last part of the destination text (kept when Browse picks a new folder above it),
    or the prefix name when the text is not a destination gitfurl accepts."""
    from gitfurl.extract import parse_destination

    try:
        return parse_destination(text)[-1]
    except ValueError:
        return prefix_name


def destination_from_pick(drive_c: Path, picked: str, name: str) -> str:
    """The Windows path for the folder `name` inside `picked`, a Linux folder the folder
    dialog returned, which must be the prefix's drive_c or a folder below it (compared as
    written: a link is refused later, when the plan checks the prefix). Raises
    extract.DestinationRefused, also for a folder outside drive_c."""
    from gitfurl.extract import DestinationRefused, parse_destination, windows_path

    drive = Path(os.path.normpath(os.path.abspath(drive_c)))
    got = Path(os.path.normpath(os.path.abspath(picked)))
    try:
        rel = got.relative_to(drive)
    except ValueError:
        raise DestinationRefused(f"the folder you chose ({short_path(got)}) is not inside this "
                                 f"prefix's drive C: ({short_path(drive)}); gitfurl only "
                                 "unpacks into a folder there") from None
    text = windows_path((*rel.parts, name))
    parse_destination(text)
    return text


def pick_destination(prefix_path: Path, current: str, prefix_name: str, ask):
    """Browse for the destination: `ask` is the folder dialog (tkinter's askdirectory), opened
    at the prefix's drive_c. The folder picked is the one the destination goes in; its last
    part stays (destination_last_part). Returns (new Windows path, None), (None, None) when
    the dialog was cancelled, or (None, why) when Browse cannot be used or the folder is
    refused. Changes nothing."""
    ok, why = destination_browse_state(prefix_path)
    if not ok:
        return None, why
    drive_c = Path(prefix_path) / "drive_c"
    picked = ask(title="Choose the folder to install into (inside the prefix's drive C:)",
                 initialdir=str(drive_c), mustexist=True)
    if not picked:
        return None, None
    try:
        return destination_from_pick(drive_c, picked,
                                     destination_last_part(current, prefix_name)), None
    except ValueError as exc:
        return None, f"{exc}.\n\nThe destination was not changed."


# The native plan's text names command-line options; the window names its own switches.
WINDOW_WORDS = (
    ("run it with: gitfurl cli install <file> --prefix ",
     "choose that file as the installer here, with the prefix "),
    ("to unpack them anyway, use --route native",
     "to unpack them anyway, run 'gitfurl cli install --route native' (the window does not "
     "offer this)"),
    ("--route wine", f"the '{SETUP_INSTEAD_TITLE}' switch"),
    ("--no-memory-limit", f"turning off '{MEMORY_TITLE}'"),
    ("use --accept-bad-index-crc to read it anyway",
     f"turn on '{BAD_INDEX_CRC_TITLE}' in Options to read it anyway"),
    ("run it again with --keep-bad-file-crc",
     f"run it again with '{KEEP_BAD_CRC_TITLE}' turned on in Options"),
    ("--keep-bad-file-crc", f"the '{KEEP_BAD_CRC_TITLE}' switch"),
    ("Create it first with 'gitfurl cli prefix create ", "Create it first (Create now) for '"),
    ("to have gitfurl unpack the archives itself instead, use --route native (these options "
     "then do not apply)", "to have gitfurl unpack the archives itself instead, turn those "
     "options off"),
)


def window_words(text: str) -> str:
    for cli_text, window_text in WINDOW_WORDS:
        text = text.replace(cli_text, window_text)
    return text


def window_setup_options(portable: bool, unattended: bool, runtime: str,
                         show_changes: bool) -> list[str]:
    """The window's options that only a Setup run uses (as the command line's --portable,
    --unattended, --runtime proton and --show-changes): any of them makes the route Wine."""
    return [label for on, label in (
        (portable, "portable install"), (unattended, UNATTENDED_TITLE.lower()),
        (runtime == "proton", "the Proton runtime"),
        (show_changes, "showing what the installer changed")) if on]


def window_route(installer, prefix: str, *, setup_instead: bool = False,
                 setup_options=(), env=None, link_names: bool = False,
                 accept_bad_index_crc: bool = False, keep_bad_file_crc: bool = False):
    """(detection, RouteChoice or None, error text or None). Reads headers and archive
    indexes only. The route is chosen as the command line's automatic choice; the 'Run Setup
    instead' switch asks for the Wine/Proton route; link_names is the link switch (as
    --link-names)."""
    from gitfurl.route import choose_route

    det = detect(installer)
    links = propose_for(Path(installer)) if link_names else None
    try:
        choice = choose_route(installer, prefix, det, "wine" if setup_instead else "auto", env,
                              setup_options=list(setup_options), links=links,
                              accept_bad_index_crc=accept_bad_index_crc,
                              keep_bad_file_crc=keep_bad_file_crc)
    except ValueError as exc:
        return det, None, str(exc)
    return det, choice, None


def window_route_text(installer, prefix: str, env=None, *, setup_instead: bool = False,
                      setup_options=(), link_names: bool = False,
                      accept_bad_index_crc: bool = False,
                      keep_bad_file_crc: bool = False) -> str:
    """The detection text with the route line the window will take."""
    det, choice, error = window_route(installer, prefix, setup_instead=setup_instead,
                                      setup_options=setup_options, env=env,
                                      link_names=link_names,
                                      accept_bad_index_crc=accept_bad_index_crc,
                                      keep_bad_file_crc=keep_bad_file_crc)
    if choice is None:
        return describe_detection(det) + f"\nroute: not chosen ({error})."
    return window_words(describe_detection(det, choice))


PREFIX_STOP_TEXT = ("Stop ends the prefix creation: its own process group (a polite stop, then a "
                    "forced one after 5 seconds), then gitfurl asks this prefix's own Wine "
                    "server to exit. The new "
                    "folder is kept and marked incomplete, so gitfurl will not use it; delete "
                    "it yourself before using that name again. Nothing else is deleted.")

PREFIX_STOP_TEXT_PROTON = ("Stop ends the prefix creation: its own process group (a polite stop, "
                           "then a forced one after 5 seconds). With Proton, Proton's own Wine "
                           "server and the runtime's container may keep running; this is not "
                           "guaranteed to end everything. The new folder is kept and marked "
                           "incomplete, so gitfurl will not use it; delete it yourself before "
                           "using that name again. Nothing else is deleted.")

NATIVE_STOP_LINE = ("Stop ends the ClamAV scan, the prefix creation (its own process group, then "
                    "this prefix's wineserver -k) or the unpack between files or 1 MiB chunks. "
                    "Files already written are kept and nothing is deleted.")


def native_stop_text(stop) -> str:
    """One route.NativeStop in the window's words."""
    return {
        "no_prefix": lambda d: (f"The prefix does not exist: {d}. Create it first, or turn on "
                                "'Create the prefix if it does not exist'."),
        "no_wine": lambda d: "Wine is not on PATH; it is needed to create the prefix.",
        "scope": lambda d: (f"The memory limit cannot be used to create the prefix: {d}. Turn "
                            f"off '{MEMORY_TITLE}' to create it without the limit."),
        "space": lambda d: window_words(d) + ".",
        "memory": lambda d: (f"{d}. Turn off '{MEMORY_TITLE}' to unpack without this check "
                             "(the unpack can then use all free memory)."),
    }[stop.kind](stop.detail)


NATIVE_ADDONS_LINE = ("The Mono and Gecko dialogs switch is not used here: the native route's "
                      "wineboot always runs without those dialogs (the unpack needs neither).")


def native_plan_text(plan, det, *, memory_lines=(), preflight: str = "",
                     scan_db_lines=(), wine_addons: bool = False) -> str:
    """The approval text for a native run: every step, what is skipped, then the checks.
    wine_addons: the window's Mono and Gecko switch is on; the plan says it is not used."""
    lines = [window_words(ln) for ln in plan.describe()]
    if wine_addons:
        lines.append(NATIVE_ADDONS_LINE)
    lines += list(memory_lines)
    lines += ["", window_words(describe_detection(det, plan.choice))]
    if preflight:
        lines += ["", "Checks before the run (read-only, advisory):", preflight]
    if scan_db_lines:
        lines += ["", *scan_db_lines]
    lines += ["", NATIVE_STOP_LINE, "", "Only unpack installers you are authorised to use."]
    return "\n".join(lines)


def native_plan_for(installer, choice, *, create_ok: bool, memory_on: bool, wine=None,
                    scan_plan=None, db_info=None, cleanup_text=None, avail=None,
                    meminfo: str = "/proc/meminfo", setup_entries: bool = False, env=None,
                    choices=None):
    """(route.NativeInstallPlan, its stops, memory lines) for the window, built the way the
    command line builds them. Reads files and free space only; starts nothing.
    setup_entries: the setup's registry entries and shortcuts switch is on. choices: the
    Setup's choices card (a setup_choices.Picked)."""
    from gitfurl.route import NativeInstallPlan, native_stops

    xplan = choice.extract
    missing = not xplan.prefix.is_dir()
    create = missing and create_ok
    memory_lines, scope_problem = [], None
    if create:
        memory_lines, scope_problem = describe_memory(
            memory_on, (avail if avail is not None else memory_availability()) if memory_on
            else None, meminfo)
        memory_lines = [f"for the prefix creation: {ln}" if i == 0 else ln
                        for i, ln in enumerate(memory_lines)]
    stops = native_stops(xplan, missing=missing, create_ok=create_ok,
                         wine=wine if create else None, scope_problem=scope_problem,
                         memory_check=memory_on, meminfo=meminfo)
    scan_lines = scanmod.describe_scan_plan(scan_plan, db_info) if scan_plan is not None else []
    if choices is not None and xplan.dest_chosen:
        choices = replace(choices, folder=xplan.target)
    entries = None
    if setup_entries:
        from gitfurl.setup_entries import plan_setup_entries

        entries = plan_setup_entries(installer, xplan, env,
                                     choice=choices.entry_choice() if choices else None)
    plan = NativeInstallPlan(installer, xplan.prefix_name, xplan.prefix, choice, create,
                             wine if create else None, scan_lines, cleanup_text, [],
                             memory_check=memory_on, setup_entries=entries, choices=choices)
    return plan, stops, memory_lines


class NativeSample:
    """A native unpack's progress for the window's bar and line (route.run_native numbers)."""

    def __init__(self, done: int, total: int, elapsed: float):
        self.done, self.total, self.elapsed = done, total, elapsed

    @property
    def percent(self) -> float:
        return 100.0 * self.done / self.total if self.total else 100.0

    def line(self) -> str:
        from gitfurl.route import _rate_text

        return _rate_text(self.done, self.total, self.elapsed)


def native_cleanup_allowed(outcome, stopped: bool) -> bool:
    """Cleanup only after a complete unpack (status 0) that nobody asked to stop. A Stop that
    lands after the unpack has returned (during the listings) still skips the cleanup, since
    the Stop dialog says nothing is deleted."""
    return not stopped and outcome.result is not None and outcome.result.status == 0 \
        and not kept_bad_crc(outcome)


def kept_bad_crc(outcome) -> int:
    """Files a native run kept although their CRC-32 does not match (the opt-in)."""
    kept = getattr(getattr(outcome.result, "result", None), "crc_kept", None)
    return len(kept) if isinstance(kept, list) else 0


def native_end_text(outcome, cleanup_line: str | None, notes) -> tuple[str, str]:
    """(end text, colour: "ok", "warn" or "error") for a route.NativeOutcome."""
    notes = list(notes)
    if len(notes) > 5:  # the first (the scan result, if any) and the latest four
        notes = [notes[0], "...", *notes[-4:]]
    tail = "".join(f"\n{n}" for n in notes)
    res = outcome.result
    if res is None:
        head = "Stopped. " if outcome.status == 130 else "Not unpacked. "
        return (head + window_words(outcome.message or "") + tail,
                "warn" if outcome.status == 130 else "error")
    if res.status == 0 and kept_bad_crc(outcome):
        head, colour = ("Unpacked (Setup was not run), with files kept whose CRC-32 does not "
                        "match."), "warn"
        clean = ("\nCleanup skipped: files whose CRC-32 does not match were kept."
                 if cleanup_line else "")
    elif res.status == 0:
        head, colour = "Unpacked (Setup was not run).", "ok"
        clean = f"\n{cleanup_line}" if cleanup_line and cleanup_line != "skipped" else ""
    elif res.status == 130:
        head, colour = "Stopped. Files already written are kept; nothing was deleted.", "warn"
        clean = "\nCleanup skipped." if cleanup_line else ""
    else:
        head, colour = "The unpack ended with an error.", "warn"
        clean = "\nCleanup skipped: the unpack did not complete." if cleanup_line else ""
    body = "\n".join(window_words(ln) for ln in res.lines)
    logs = (f"\nEvent log: {res.events_path}" if res.events_path else "") + \
        f"\nLocal log: {res.log_path} (may contain your user name and paths)"
    return f"{head}\n{body}{clean}{tail}{logs}", colour


def open_folder(path) -> str | None:
    """Show a folder in the desktop's file manager: xdg-open with an argument list (no shell),
    in its own session, never waited for or stopped. Returns why it was not opened, or None."""
    import subprocess

    folder = Path(path)
    if folder.is_symlink() or not folder.is_dir():
        return f"The folder is not there (any more): {folder}"
    # Always absolute, so a folder name starting with '-' is never read as an option.
    folder = Path(os.path.abspath(folder))
    tool = shutil.which("xdg-open")
    if tool is None:
        return f"xdg-open was not found. The folder is: {folder}"
    try:
        subprocess.Popen([tool, str(folder)], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError as exc:
        return f"The folder could not be opened ({exc.strerror or exc}): {folder}"
    return None


def split_result(text: str) -> tuple[str, str]:
    """A result or status text as (headline, details): the first line, then the rest."""
    head, _sep, rest = text.strip().partition("\n")
    return head.strip(), rest.strip()


REPORT_NONE = ("There is no saved run to report yet: a run's files are written once you "
               "approve its plan and it starts.")


def support_report_view(source, names=(), wine_version=None, umu=None, **kw):
    """The window's support report as (notice, text, shareable): the same text
    `gitfurl cli report` prints for the same run (gitfurl.report.build_report). When no report
    can be made, the reason, and shareable is False (no Copy or Save is offered then)."""
    from gitfurl import report

    if source is None:
        return "No support report was made.", REPORT_NONE, False
    try:
        rep = report.build_report(source, names=names, wine_version=wine_version, umu=umu, **kw)
    except (report.ReportRefused, ValueError, OSError) as exc:
        return "No support report was made.", f"{exc}", False
    return report.WINDOW_NOTICE, rep.text, True


RUN_ENDED = "The last run has ended; its result is above."
ACTIVITY_MS = 1000  # the Activity panel is read from its record this often
DONE_REASON = ("Done: this installer was unpacked into this prefix. To unpack it again, choose "
               "another prefix (New prefix in the library or the File menu).")


def done_rows(rows: list[tuple[str, bool, str]], dest) -> list[tuple[str, bool, str]]:
    """After an unpack into this prefix, its destination exists because of that run: that is
    the run's result, not a problem. The plan row then says so as done (Run stays off)."""
    return [r for r in rows if r[0] != "plan"] + [("plan", True, f"Done: the files are in {dest}")]


def key_help_text(desktop: str = "") -> str:
    """The Help > Keys text. On niri the window has no maximize or minimize of its own (niri
    does not act on those requests from X11 programs), so niri's own keys are listed."""
    lines = [
        "In gitfurl",
        "  Tab / Shift+Tab   move between controls",
        "  Enter or Space    press the focused button or switch",
        "  Up / Down         move in the library",
        "  Esc               back to the library",
        "  Ctrl+O            choose an installer",
        "  Ctrl+N            new prefix",
        "  Ctrl+,            settings",
        "  Ctrl+= / Ctrl+-   larger / smaller text; Ctrl+0 normal text",
        "  Ctrl+Q            quit (asks first while something runs)",
        "",
    ]
    if "niri" in desktop.lower():
        lines += [
            "The window itself (niri; these are niri's default keys, yours may differ)",
            "  Mod+F             maximize the column",
            "  Mod+Shift+F       full screen",
            "  Mod+Q             close the window",
            "  niri has no minimize: move the window to another workspace instead",
        ]
    else:
        lines += ["The window itself: use your desktop's title bar or its keys."]
    return "\n".join(lines)


def about_text(version: str) -> str:
    return (f"gitfurl {version}\n\nRuns a Windows installer you already have, in a dedicated "
            "Wine or Proton prefix, after showing you the plan.\n\nLicence: GPL-3.0-or-later. "
            "Not affiliated with Wine or any publisher.\n"
            "Source: https://github.com/undecuple/gitfurl")


def installer_problem(installer: str) -> str | None:
    """Why this installer text cannot be used, or None. Reads nothing but file metadata."""
    if not installer.strip():
        return "Choose an installer file."
    try:
        validate_installer(installer.strip())
    except ValueError as exc:
        return str(exc)
    return None


def plan_checklist(installer_error: str | None, prefix_error: str | None, prefix_exists: bool,
                   will_create: bool, runtime: str, runtime_found: bool,
                   plan_error: str | None = None, memory_error: str | None = None,
                   runtime_needed: bool = True, as_root: bool = False
                   ) -> list[tuple[str, bool, str]]:
    """What Run needs, as (key, ok, text) rows in screen order. No side effects.

    Run is allowed only when every row is ok. A row that is not ok says what is missing in
    words, so the state never depends on colour alone. `plan_error` is a problem the plan
    itself reports after the other rows pass (for example a missing Proton folder).
    `memory_error` is why the memory limit cannot be used (see memory_limit_problem); it is always
    shown, since only the user can decide to run without the limit.
    """
    tool = "umu-run" if runtime == "proton" else "Wine"
    rows = [("root", False, ROOT_MESSAGE)] if as_root else []
    rows += [
        ("installer", installer_error is None,
         "Installer file chosen" if installer_error is None else installer_error),
        ("runtime", runtime_found or not runtime_needed,
         f"{tool} not needed: gitfurl unpacks the archives itself" if not runtime_needed else
         f"{tool} found" if runtime_found else f"{tool} not found on PATH"),
    ]
    if prefix_error is not None:
        rows.append(("prefix", False, prefix_error))
    elif prefix_exists:
        rows.append(("prefix", True, "Prefix exists"))
    elif will_create:
        rows.append(("prefix", True, "Prefix does not exist yet and will be created first"))
    else:
        rows.append(("prefix", False, ("Prefix does not exist: press Create now, or turn on "
                                       "'Create the prefix if it does not exist'")))
    if plan_error is not None and all(ok for _k, ok, _t in rows):
        rows.append(("plan", False, plan_error))
    if memory_error is not None:
        rows.append(("memory", False, memory_error))
    return rows


def run_reason(rows: list[tuple[str, bool, str]], busy: bool) -> str:
    """Text for a disabled Run button, or "" when Run is allowed."""
    if busy:
        return "Run is off: something is already running."
    missing = [text for _k, ok, text in rows if not ok]
    if not missing:
        return ""
    more = f" (and {len(missing) - 1} more, see the checklist)" if len(missing) > 1 else ""
    return f"Run is off: {missing[0]}{more}"


def create_reason(prefix_error: str | None, prefix_exists: bool, busy: bool,
                  as_root: bool = False) -> str:
    """Text for a disabled Create now button, or "" when it is allowed."""
    if busy:
        return "Create is off: something is already running."
    if as_root:
        return f"Create is off: {ROOT_MESSAGE}"
    if prefix_error is not None:
        return f"Create is off: {prefix_error}"
    if prefix_exists:
        return "Create is off: the prefix already exists."
    return ""


def env_summary(wine_ok: bool, umu_ok: bool) -> str:
    return f"Wine: {'ok' if wine_ok else 'missing'}    umu-run: {'ok' if umu_ok else 'missing'}"


def key_hints(page: str) -> str:
    if page == "library":
        return "Tab: move    Up/Down: choose a prefix    Enter/Space: open"
    if page == "details":
        return "Tab: move    Enter/Space: activate    Esc: back to Library"
    return "Tab: move    Enter/Space: activate"


def run_state_text(kind: str | None, stopping: bool) -> str:
    """The footer's run state. kind is None, "prefix", "install", "native" or "delete"."""
    if kind is None:
        return "Idle"
    if stopping:
        return "Stopping..."
    return {"prefix": "Creating prefix", "native": "Unpacking",
            "delete": "Deleting prefix"}.get(kind, "Installer running")


def delete_result_text(plan, res) -> str:
    """The status after a prefix was deleted: the headline, then what was removed and left."""
    lines = res.lines(plan)
    if res.log_path is not None:
        lines.append(f"Local log: {res.log_path}")
    return "\n".join([res.headline(plan), *lines])


def run_in_thread(fn, results: queue.Queue) -> None:
    def work():
        try:
            results.put(("ok", fn()))
        except BaseException as exc:  # noqa: BLE001 - shown to the user, not swallowed
            results.put(("error", exc))

    threading.Thread(target=work, daemon=True).start()


WINE_MISSING = ("Wine was not found. Install it with your package manager (for example the "
                "'wine' package), then press Check again.")

RUNTIME_DOWNLOAD_NOTE = ("\n\nProton runs through umu-run. If its runtime is not already on this "
                         "machine, umu-run downloads it on first use (a network download).")


# Setup runs in the window get stall advice: a note when nothing has moved for this long.
WINDOW_STALL_S = 120.0
STALL_PLAN_LINE = ("If nothing moves for 2 minutes (no installer data read, almost no CPU use, "
                   "no log growth), a note says so and, when the run's windows can be read "
                   "(not in a portable run), lists them and names the one that opened most "
                   "recently; it is advice only, nothing is stopped or answered on its own.")
PROMPT_PLAN_LINE = ("If Setup shows one of its own message boxes (read from its log), gitfurl "
                    "asks you in a small dialog and sends your answer to Setup's window "
                    "(needs xdotool); nothing is answered without you.")


def keeps_note(note: str) -> bool:
    """Notes that stay on screen until the run ends (the progress line is overwritten every
    few seconds): a crash or a stall, which may need the user to look at a window."""
    return note.startswith(("crash:", "possibly stalled:", "Setup is waiting for an answer:"))


class PromptRequest:
    """A message box of Setup's for the window's thread: the box and where its answer goes."""

    def __init__(self, prompt):
        self.prompt = prompt
        self.reply: queue.Queue = queue.Queue()


class TkPromptBridge:
    """The window's on_prompt hook (gitfurl.setupprompt). Called on the watcher's helper
    thread: it hands the box to the window's thread through `put` (the window's update
    queue, which poll() reads) and waits for the answer from the dialog, or until the box
    goes away (answered in Setup's own window, or the run ended). Never touches Tk itself."""

    def __init__(self, put, wait_s: float = 0.3):
        self.put, self.wait_s = put, wait_s

    def __call__(self, prompt):
        req = PromptRequest(prompt)
        self.put(req)
        while True:
            try:
                return req.reply.get(timeout=self.wait_s)
            except queue.Empty:
                if prompt.gone.is_set():
                    return None


PROMPT_SENT_NOTE = ("Your answer is sent to Setup's own window; gitfurl then reads Setup's "
                    "log to see what it recorded. Closing this dialog sends nothing.")


def prompt_dialog(parent, prompt, on_answer, font=None, check_ms: int = 300):
    """A small fixed-size dialog: "Setup asks:", the box's text and one button per answer.
    `on_answer(answer)` is called once: with the button pressed, or None when the dialog is
    closed or the box went away. Returns the Toplevel (its `buttons` attribute maps each
    answer to its button, for tests)."""
    import tkinter as tk
    from tkinter import font as tkfont

    from gitfurl import widgets as w

    win = tk.Toplevel(parent)
    win.title("Setup asks")
    win.configure(bg=w.BG)
    win.resizable(False, False)
    done = {"v": False}

    def finish(answer):
        if done["v"]:
            return
        done["v"] = True
        on_answer(answer)
        win.destroy()

    body = font if isinstance(font, tkfont.Font) else tkfont.Font(win, font=font or "TkDefaultFont")
    bold = body.copy()
    bold.configure(weight="bold")
    win.fonts = (body, bold)  # kept with the dialog (a Font is gone once unreferenced)
    tk.Label(win, text="Setup asks:", bg=w.BG, fg=w.FG, anchor="w",
             font=bold).pack(fill="x", padx=16, pady=(16, 4))
    tk.Label(win, text=prompt.text or "(Setup's log gives no text)", bg=w.BG, fg=w.FG,
             justify="left", anchor="w", wraplength=420, font=body).pack(fill="x", padx=16)
    tk.Label(win, text=PROMPT_SENT_NOTE, bg=w.BG, fg=w.MUTED, justify="left", anchor="w",
             wraplength=420, font=body).pack(fill="x", padx=16, pady=(8, 0))
    row = tk.Frame(win, bg=w.BG)
    row.pack(fill="x", padx=16, pady=16)
    win.buttons = {}
    for i, answer in enumerate(prompt.buttons):
        b = w.PillButton(row, answer, lambda a=answer: finish(a),
                         "primary" if i == 0 else "plain", body, pad=(14, 4))
        b.pack(side="left", padx=(0, 8))
        win.buttons[answer] = b
    if not prompt.buttons:
        tk.Label(row, text=f"gitfurl cannot press this box's buttons ({prompt.kind}); "
                 "answer it in Setup's own window.", bg=w.BG, fg=w.AMBER, wraplength=420,
                 justify="left", font=body).pack(side="left")
    win.protocol("WM_DELETE_WINDOW", lambda: finish(None))

    def check():
        if done["v"]:
            return
        if prompt.gone.is_set():
            finish(None)
            return
        win.after(check_ms, check)

    win.after(check_ms, check)
    win.update_idletasks()
    win.geometry(f"{max(380, win.winfo_reqwidth())}x{win.winfo_reqheight()}")
    try:
        win.transient(parent)
        win.lift()
    except tk.TclError:
        pass
    return win


def stop_applies(pending: dict, control) -> bool:
    """True while `control` belongs to the run in progress and has not been stopped yet.

    The Stop dialog is modal and the run can end while it is open, so this is checked again
    after the answer, before anything on screen is changed.
    """
    return control is not None and pending.get("control") is control and not control.cancelled


def main(start: str = "library", prefix: str | None = None, driver=None) -> int:
    """Open the window. `driver` is for tests: called once as driver(root, ui) when the window
    is up (ui is a dict of the window's parts) and expected to end by calling root.destroy()."""
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, simpledialog
    except ImportError as exc:
        print(
            f"The graphical interface could not load tkinter ({exc}).\n"
            "Install your distribution's tkinter package (python3-tk), or use the "
            "command line: gitfurl cli --help"
        )
        return 1
    from gitfurl import theme
    from gitfurl import widgets as w
    from gitfurl.fonts_local import register_fonts

    register_fonts()
    try:
        # The class names the window to the desktop: WM_CLASS becomes "gitfurl", "Gitfurl"
        # (Tk's default is "Tk"), which docks and task bars match to gitfurl.desktop and its icon.
        root = tk.Tk(className=APP_CLASS)
        w.pick_font(root)  # also fails early when no usable font is installed
    except tk.TclError as exc:
        print(
            f"The graphical interface could not open a window ({exc}).\n"
            "It needs a running graphical session (a DISPLAY) and at least one installed font. "
            "You can still use the command line: gitfurl cli --help"
        )
        return 1
    root.title("gitfurl")
    root.configure(bg=w.BG)
    root.minsize(900, 620)
    view = {"prefs": viewprefs.load()}
    root.geometry(view["prefs"].size if view["prefs"].remember_size and view["prefs"].size
                  else "1360x850")
    try:
        icon = Path(__file__).resolve().parent / "icon.png"
        if icon.is_file():
            root.iconphoto(True, tk.PhotoImage(file=str(icon)))
    except tk.TclError:
        pass
    from tkinter import font as tkfont

    fonts: dict = {}  # named fonts update the widgets that already use them

    def F(size=10, bold=False, *, mono=False, step=False):
        key = (size, bold, mono, step)
        if key not in fonts:
            family, _s, weight = w.pick_font(root, size, bold)
            if mono:
                family = "monospace"
            elif step and "Press Start 2P" in tkfont.families(root):
                family, weight = "Press Start 2P", "normal"
            fonts[key] = tkfont.Font(root, family=family, weight=weight,
                                     size=round(size * view["prefs"].scale))
        return fonts[key]

    SP, T = SPACE, TYPE

    results: queue.Queue = queue.Queue()
    ui_updates: queue.Queue = queue.Queue()
    installer_var, status_var = tk.StringVar(), tk.StringVar()
    prefix_var = tk.StringVar(value=prefix or "default")
    defaults = installprefs.load()
    create_var = tk.BooleanVar(value=True)
    changes_var = tk.BooleanVar(value=defaults.show_changes)
    detail_var = tk.BooleanVar(value=defaults.detailed_log)
    cleanup_var = tk.StringVar(value="none")
    runtime_var = tk.StringVar(value="wine")
    find_var = tk.BooleanVar(value=defaults.find_program)
    portable_var = tk.BooleanVar(value=False)
    scan_var = tk.BooleanVar(value=defaults.scan)
    memory_var = tk.BooleanVar(value=True)  # the memory limit: on by default
    unattended_var = tk.BooleanVar(value=False)
    addons_var = tk.BooleanVar(value=False)  # Wine's Mono and Gecko dialogs: off
    setup_var = tk.BooleanVar(value=False)  # "Run Setup instead": off, so the route is automatic
    setup_for = {"installer": None}  # the installer the Setup choices buttons turned it on for
    link_var = tk.BooleanVar(value=False)  # link the archives under the expected names: off
    bad_index_crc_var = tk.BooleanVar(value=False)  # this installer only; never remembered
    keep_bad_crc_var = tk.BooleanVar(value=False)  # this installer only; never remembered
    crc_for = {"installer": None}  # the installer the CRC switches were last seen with
    # the native route's destination (a Windows path); reset to C:\Games\<prefix> when another
    # installer or prefix is chosen, never remembered
    from gitfurl.extract import default_destination

    dest_var = tk.StringVar(value="")
    dest_for: dict = {"key": None, "quiet": False}
    entries_var = tk.BooleanVar(value=False)  # the setup's registry entries and shortcuts: off
    route_cache: dict = {}
    progress_var = tk.StringVar(value="Shown while an installer runs: payload read, rate, rough ETA.")
    pending = {"cleanup": None, "control": None, "proton": False}
    proton_var = tk.StringVar(value=os.environ.get("PROTONPATH", ""))
    busy = {"on": False}
    done = {"dest": None}  # the destination of the last unpack that finished (status 0)
    run = {"kind": None, "stopping": False}  # kind: None, "prefix" or "install"
    banners: list = []
    nav_state = {"page": start}
    wine_path = {"value": None, "umu": None}
    extra_names: list[str] = ["default"]
    report_cache = {"text": "", "tools": {}}
    pages: dict[str, tk.Frame] = {}
    nav_items: dict[str, tk.Canvas] = {}

    def label(parent, text="", size=10, bold=False, fg=FG, bg=w.BG, **kw):
        if parent.cget("bg") in theme.PAPER_SURFACES:
            bg = parent.cget("bg")
            fg = theme.paper_ink(fg)
        return tk.Label(parent, text=text, bg=bg, fg=fg, font=F(size, bold), **kw)

    def text_box(parent, height, size=None):
        return tk.Text(parent, height=height, bg=w.BG, fg=FG, relief="sunken", bd=2, wrap="word",
                       highlightthickness=1, highlightbackground=w.LINE, state="disabled",
                       font=F(T["body"] if size is None else size, mono=True),
                       padx=10, pady=SP["sm"])

    def set_text(box, value):
        box.configure(state="normal")
        box.delete("1.0", "end")
        box.insert("end", value)
        box.configure(state="disabled")

    def entry(parent, var):
        paper = parent.cget("bg") in theme.PAPER_SURFACES
        bg, fg = (theme.PAPER_INPUT, theme.PAPER_TEXT) if paper else (w.BG, FG)
        return tk.Entry(parent, textvariable=var, bg=bg, fg=fg, insertbackground=fg,
                        relief="flat" if paper else "sunken", bd=2, highlightthickness=1,
                        highlightbackground=theme.PAPER_BORDER if paper else w.LINE,
                        highlightcolor=theme.PAPER_FOCUS_RING if paper else w.ORANGE,
                        font=F(T["body"]))

    def heading(parent, text):
        label(parent, text.upper(), T["caption"], True, w.MUTED
              ).pack(anchor="w", pady=(SP["lg"], SP["sm"] - 2), padx=SP["xs"])

    def row(card, title, subtitle=None, widget=None, first=False, stacked=False):
        """One row of a boxed list: title and subtitle left, a control right."""
        surface = card.fill
        paper = surface in theme.PAPER_SURFACES
        if not first:
            tk.Frame(card.body, bg=theme.PAPER_BORDER if paper else w.LINE, height=1
                     ).pack(fill="x", pady=SP["sm"] - 2)
        r = tk.Frame(card.body, bg=surface)
        r.pack(fill="x")
        control = widget(r) if widget else None
        if control and not stacked:
            control.pack(side="right", padx=(SP["md"], 0))
        left = tk.Frame(r, bg=surface)
        left.pack(side="top" if stacked else "left", fill="x", expand=True)
        if control and stacked:
            control.pack(anchor="w", pady=(SP["sm"], 0))
        row_title = label(left, title, T["body"], False, FG, surface, justify="left")
        row_title.pack(anchor="w")
        autowrap(row_title, left, minimum=80)
        if subtitle:
            sub = label(left, subtitle, T["caption"], False, w.MUTED, w.PANEL, justify="left")
            sub.pack(anchor="w")
            autowrap(sub, left, minimum=80)
        return r

    # ---- footer: environment, key hints and run state, like the launcher's bottom bar ----
    footer = tk.Frame(root, bg=SIDE)
    footer.pack(side="bottom", fill="x")  # packed first so it always keeps its row
    tk.Frame(footer, bg=w.LINE, height=1).pack(fill="x")
    foot = tk.Frame(footer, bg=SIDE)
    foot.pack(fill="x", padx=SP["lg"], pady=SP["sm"])
    foot_env = label(foot, "", T["caption"], True, w.MUTED, SIDE)
    foot_env.pack(side="left")
    foot_state = label(foot, "", T["caption"], True, w.MUTED, SIDE)
    foot_state.pack(side="right")
    foot_hints = label(foot, "", T["caption"], False, w.MUTED, SIDE)
    foot_hints.pack(side="left", expand=True)

    def refresh_footer():
        found = bool(wine_path["value"])
        foot_env.configure(text=env_summary(found, bool(wine_path["umu"])),
                           fg=w.CYAN if found else w.RED)
        foot_hints.configure(text=key_hints(nav_state["page"]))
        colour = w.AMBER if run["stopping"] else (w.CYAN if run["kind"] else w.MUTED)
        foot_state.configure(text=run_state_text(run["kind"], run["stopping"]), fg=colour)

    def autowrap(lbl, parent, margin=0, minimum=200):
        """Re-wrap a label to the width of `parent`, so text follows the window size."""
        def fit(_e=None):
            width = parent.winfo_width() - margin
            if width > 1:
                lbl.configure(wraplength=max(minimum, width))
        parent.bind("<Configure>", fit, add="+")

    # ---- sidebar: pages, like rc's navigation split view ----
    side = tk.Frame(root, bg=SIDE, width=230)
    side.pack(side="left", fill="y")
    side.pack_propagate(False)
    label(side, "gitfurl", T["title"], True, FG, SIDE).pack(
        anchor="w", padx=18, pady=(20, 2))
    label(side, f"v{__version__}", T["caption"], False, w.MUTED, SIDE
          ).pack(anchor="w", padx=20)
    nav = tk.Frame(side, bg=SIDE)
    nav.pack(fill="x", pady=(SP["xl"], 0), padx=10)

    def nav_item(key, text):
        top = w.PEG_H  # room for the selected item's pegs
        c = tk.Canvas(nav, height=38 + top, bg=SIDE, highlightthickness=0, bd=0, cursor="hand2")
        c.pack(fill="x", pady=2)

        def go():
            if not busy["on"]:
                show(key)

        def draw(_e=None):
            c.delete("all")
            width = c.winfo_width()
            on = nav_state["page"] == key or (key == "library" and nav_state["page"] == "details")
            if on:
                w.block(c, 0, top, width, 38 + top, w.LINE)
            w.top_block(c, 12, top + 12, 14, theme.WORKSHOP_BLUE if on else w.LINE)
            c.create_text(36, top + 18, text=text, anchor="w", fill=FG if on else w.MUTED,
                          font=F(T["body"], on))
            w.focus_ring(c, width, 38 + top, RADIUS, top=top)

        c.bind("<Configure>", draw)
        c.bind("<Button-1>", lambda _e: go())
        w.make_focusable(c, go, draw)
        c.redraw = draw
        nav_items[key] = c

    nav_item("library", "Library")
    nav_item("settings", "Settings")

    content = tk.Frame(root, bg=w.BG)
    content.pack(side="left", fill="both", expand=True)

    canvases: dict[str, tk.Canvas] = {}
    inners: dict[str, tk.Frame] = {}

    # The wheel glides the page: each notch adds WHEEL_STEP pixels to a distance still to
    # travel, and every GLIDE_MS the page moves part of what is left, so the motion eases
    # out instead of jumping a third of the page at a time.
    WHEEL_STEP, GLIDE_MS, GLIDE_PART, GLIDE_MAX = 80, 8, 0.3, 1600
    glide: dict = {"cv": None, "left": 0.0, "job": None}

    def glide_stop():
        glide["left"] = 0.0
        if glide["job"] is not None:
            root.after_cancel(glide["job"])
            glide["job"] = None

    def glide_step():
        glide["job"] = None
        cv, left = glide["cv"], glide["left"]
        if cv is None or not cv.winfo_exists() or abs(left) < 1:
            glide["left"] = 0.0
            return
        move = int(left * GLIDE_PART) or (1 if left > 0 else -1)
        before = cv.yview()
        cv.yview_scroll(move, "units")  # one unit is one pixel (yscrollincrement=1)
        if cv.yview() == before:
            glide["left"] = 0.0  # at the top or bottom: nothing more to travel
            return
        glide["left"] = left - move
        glide["job"] = root.after(GLIDE_MS, glide_step)

    def glide_by(cv, pixels):
        if view["prefs"].reduced_motion:  # View > Reduce motion: move at once, no glide
            glide_stop()
            cv.yview_scroll(int(pixels), "units")
            return
        if glide["cv"] is not cv:
            glide_stop()
            glide["cv"] = cv
        if glide["left"] and (glide["left"] > 0) != (pixels > 0):
            glide["left"] = 0.0  # a turn of the wheel the other way stops the glide first
        glide["left"] = max(-GLIDE_MAX, min(GLIDE_MAX, glide["left"] + pixels))
        if glide["job"] is None:
            glide_step()

    def wheel(notches):
        def handler(e):
            if not isinstance(e.widget, tk.Misc) or e.widget.winfo_toplevel() is not root:
                return
            if isinstance(e.widget, tk.Text) and e.widget.yview() != (0.0, 1.0):
                return  # a text box with its own scroll keeps the wheel
            cv = canvases.get(nav_state["page"])
            if cv is not None:
                glide_by(cv, notches(e) * WHEEL_STEP)
        return handler

    root.bind_all("<Button-4>", wheel(lambda _e: -1))  # X11 wheel up
    root.bind_all("<Button-5>", wheel(lambda _e: 1))
    # Windows and macOS: delta is 120 a notch on Windows, smaller steps on macOS
    root.bind_all("<MouseWheel>", wheel(lambda e: -e.delta / 120 if abs(e.delta) >= 120
                                        else (-1 if e.delta > 0 else 1) * 0.25))

    def reveal(e):
        """Keyboard focus moved: scroll the page so the focused widget is on screen."""
        page = nav_state["page"]
        cv, inner = canvases.get(page), inners.get(page)
        wd = e.widget
        if cv is None or not isinstance(wd, tk.Misc) or not str(wd).startswith(str(cv) + "."):
            return
        margin = SP["lg"]
        top = wd.winfo_rooty() - inner.winfo_rooty()
        bottom = top + wd.winfo_height()
        view_top, view_h = cv.canvasy(0), cv.winfo_height()
        total = max(1, inner.winfo_height())
        if top < view_top + margin or bottom > view_top + view_h - margin:
            glide_stop()  # the keyboard decides where the page goes
        if top < view_top + margin:
            cv.yview_moveto(max(0, top - margin) / total)
        elif bottom > view_top + view_h - margin:
            cv.yview_moveto((bottom + margin - view_h) / total)

    root.bind_all("<FocusIn>", reveal, add="+")

    def scroll_page(name):
        """A scrolling page. The details page keeps its action bar below the scrolling part."""
        outer = tk.Frame(content, bg=w.BG)
        content_row = 1 if name == "details" else 0
        outer.grid_rowconfigure(content_row, weight=1)
        outer.grid_columnconfigure(0, weight=1)
        surface = theme.PAPER if name == "details" else w.BG
        cv = tk.Canvas(outer, bg=surface, highlightthickness=0, bd=0, yscrollincrement=1)
        cv.grid(row=content_row, column=0, sticky="nsew")
        inner = tk.Frame(cv, bg=surface)
        win = cv.create_window(0, 0, window=inner, anchor="nw")
        cv.bind("<Configure>", lambda e: cv.itemconfigure(win, width=e.width))
        inner.bind("<Configure>", lambda _e: cv.configure(scrollregion=cv.bbox("all")))
        canvases[name], inners[name] = cv, inner
        pad = tk.Frame(inner, bg=surface)
        pad.pack(fill="both", expand=True, padx=SP["xl"], pady=SP["xl"])
        pages[name] = outer
        return pad

    def show(name):
        if busy["on"] and nav_state["page"] == "details" and name != "details":
            return
        nav_state["page"] = name
        for page in pages.values():
            page.pack_forget()
        pages[name].pack(fill="both", expand=True)
        for item in nav_items.values():
            item.redraw()
        if name == "library":
            refresh_list()
        elif name == "details":
            refresh_plan()
        refresh_footer()

    def go_back(_e=None):
        if busy["on"]:  # during a run the page with the Stop button stays put, like the sidebar
            return
        if nav_state["page"] == "details":
            show("library")

    root.bind("<Escape>", go_back)

    # ---- a banner for a missing tool: amber card, message, Check again ----
    def make_banner(parent, pady):
        slot = tk.Frame(parent, bg=w.BG, height=1)
        slot.pack(fill="x")
        card = w.RoundCard(slot, outline=w.AMBER, pad=SP["md"])
        card.pady = pady
        msg = tk.Label(card.body, text=WINE_MISSING, bg=w.PANEL, fg=w.AMBER, font=F(T["body"]),
                       justify="left", anchor="w")
        btn = w.PillButton(card.body, "Check again", lambda: refresh_env(), "plain",
                           F(T["caption"]), outer=w.PANEL, pad=(SP["md"], 6))
        btn.pack(side="right", padx=(SP["md"], 0))
        msg.pack(side="left", fill="x", expand=True)
        autowrap(msg, card.body, margin=130)
        banners.append((slot, card))

    # ---- Library page ----
    lib = scroll_page("library")
    top = tk.Frame(lib, bg=w.BG)
    top.pack(fill="x")
    label(top, "Library", T["title"], True).pack(side="left")
    new_btn = w.PillButton(top, "+  New prefix", lambda: new_prefix(), "accent", F(T["body"], True))
    new_btn.pack(side="right")
    lib_note = label(lib, "Each prefix is a separate, dedicated Wine environment. Your own ~/.wine "
                     "is never used.", T["body"], False, w.MUTED, justify="left")
    lib_note.pack(anchor="w", pady=(2, SP["sm"]))
    autowrap(lib_note, lib)
    make_banner(lib, (0, SP["sm"]))
    lib_status_var = tk.StringVar()
    lib_status = tk.Label(lib, textvariable=lib_status_var, bg=w.BG, fg=w.CYAN,
                          font=F(T["body"]), justify="left")
    autowrap(lib_status, lib)

    def show_lib_status(*_):
        if lib_status_var.get():
            lib_status.pack(anchor="w", pady=(0, SP["sm"]), before=list_area)
        else:
            lib_status.pack_forget()

    lib_status_var.trace_add("write", show_lib_status)
    games_note_var = tk.StringVar()  # the games folder: old prefixes left behind, a lost drive
    games_note = tk.Label(lib, textvariable=games_note_var, bg=w.BG, fg=w.AMBER,
                          font=F(T["caption"]), justify="left")
    autowrap(games_note, lib)
    list_area = tk.Frame(lib, bg=w.BG)
    list_area.pack(fill="x")

    def library_games_note() -> str:
        where = gamesfolder.current()
        parts = []
        if where.problem:
            parts.append(f"The games folder saved in Settings ({short_path(where.saved)}) cannot "
                         f"be used now: {where.problem}. New prefixes go to the default folder "
                         f"{short_path(where.root)}.")
        elif where.chosen:
            parts.append(f"Games folder: {short_path(where.root)}.")
        old = gamesfolder.old_note()
        if old:
            parts.append(old)
        return " ".join(parts)
    names: list[str] = []
    cards: list = []
    delete_buttons: dict = {}

    def open_prefix(name):
        if busy["on"]:
            return
        prefix_var.set(name)
        show("details")

    def move_card(delta):
        if nav_state["page"] != "library" or not cards:
            return
        cur = root.focus_get()
        idx = cards.index(cur) + delta if cur in cards else 0
        cards[max(0, min(len(cards) - 1, idx))].focus_set()

    root.bind("<Down>", lambda _e: move_card(1))
    root.bind("<Up>", lambda _e: move_card(-1))

    def refresh_list(_select=None):
        for child in list_area.winfo_children():
            child.destroy()
        cards.clear()
        delete_buttons.clear()
        games_note_var.set(library_games_note())
        if games_note_var.get():
            games_note.pack(anchor="w", pady=(0, SP["sm"]), before=list_area)
        else:
            games_note.pack_forget()
        existing = list_prefixes()
        here = prefixes_root()
        if not existing:
            welcome = tk.Frame(list_area, bg=theme.PAPER)
            welcome.pack(fill="x", pady=(0, SP["md"]))
            baseplate = tk.Canvas(welcome, bg=theme.WORKSHOP_STAGE, height=110, highlightthickness=0)
            baseplate.pack(fill="x")
            baseplate.bind("<Configure>", lambda _e: draw_canvas(baseplate, APP_MILESTONES[0]))
            hint = tk.Label(welcome, text="Your first build starts here. Choose a prefix below.",
                            bg=theme.PAPER, fg=theme.PAPER_TEXT, font=F(T["body"]),
                            wraplength=320, justify="center")
            hint.pack(padx=SP["md"], pady=(0, SP["md"]))
        names[:] = sorted(set(existing) | set(extra_names))
        for i, n in enumerate(names):
            c = w.RoundCard(list_area, pad=SP["md"], activate=lambda n=n: open_prefix(n))
            c.pack(fill="x", pady=SP["xs"] + 1)
            cards.append(c)
            r = tk.Frame(c.body, bg=w.PANEL)
            r.pack(fill="x")
            w.Tile(r, n[:1] or "g", w.ACCENTS[i % 4]).pack(side="left")
            ready = n in existing
            broken = ready and incomplete_marker(here / n) is not None
            label(r, "incomplete" if broken else "ready" if ready else "not created yet",
                  T["caption"], True, w.CYAN if ready and not broken else w.AMBER,
                  w.PANEL).pack(side="right", padx=6)
            mid = tk.Frame(r, bg=w.PANEL)
            mid.pack(side="left", padx=SP["md"], fill="x", expand=True)
            label(mid, n, T["lead"], True, FG, w.PANEL).pack(anchor="w")
            label(mid, short_path(here / n), T["caption"], False, w.MUTED, w.PANEL,
                  wraplength=400, justify="left").pack(anchor="w")
            for widget in [c, c.body, r, mid, *mid.winfo_children(), *r.winfo_children()]:
                widget.bind("<Button-1>", lambda _e, n=n: open_prefix(n), add="+")
                widget.configure(cursor="hand2")
            if ready:
                db = w.PillButton(r, "Delete...", lambda n=n: delete_clicked(n), "plain",
                                  F(T["caption"]), outer=w.PANEL, pad=(SP["md"], 4))
                db.pack(side="right", padx=(SP["sm"], 0))
                delete_buttons[n] = db
            last_run_button(r, n)
        refresh_plan()

    # ---- Details page ----
    det = scroll_page("details")

    def paper_card(parent, **kw):
        return w.RoundCard(parent, fill=theme.PAPER_SURFACE, outline=theme.PAPER_BORDER,
                           outer=parent.cget("bg"), **kw)

    dtop = tk.Frame(det, bg=theme.PAPER)
    dtop.pack(fill="x")
    w.PillButton(dtop, "<  Library", lambda: show("library"), "ghost", F(T["body"])).pack(anchor="w")
    dhead = tk.Frame(det, bg=theme.PAPER)
    dhead.pack(fill="x", pady=(SP["sm"], 0))
    title_var, sub_var = tk.StringVar(), tk.StringVar()
    tk.Label(dhead, textvariable=title_var, bg=theme.PAPER, fg=theme.PAPER_TEXT, font=F(T["title"], True)
             ).pack(side="left", anchor="n")
    sub_label = tk.Label(det, textvariable=sub_var, bg=theme.PAPER, fg=theme.PAPER_MUTED, font=F(T["caption"]),
                         justify="left")
    sub_label.pack(anchor="w")
    autowrap(sub_label, det)
    make_banner(det, (SP["md"], 0))

    heading(det, "Checklist")
    c = paper_card(det)
    c.pack(fill="x")
    check_rows: dict[str, tuple[tk.Frame, tk.Label, tk.Label]] = {}
    for key in ("root", "installer", "runtime", "prefix", "plan", "memory"):
        rr = tk.Frame(c.body, bg=theme.PAPER_SURFACE)
        mark = tk.Label(rr, text="", bg=theme.PAPER_SURFACE, fg=theme.PAPER_TEXT, font=F(T["body"], True), width=2)
        mark.pack(side="left", anchor="n")
        msg = tk.Label(rr, text="", bg=theme.PAPER_SURFACE, fg=theme.PAPER_TEXT, font=F(T["body"]), justify="left",
                       anchor="w")
        msg.pack(side="left", fill="x", expand=True)
        autowrap(msg, rr, margin=30)
        check_rows[key] = (rr, mark, msg)
    status_slot = tk.Frame(det, bg=theme.PAPER)
    status_slot.pack(fill="x")
    # The result's first line is its headline (bold, in the state's colour); the details below
    # it are plain text, so a long result no longer reads as one coloured block.
    head_var, body_var = tk.StringVar(), tk.StringVar()
    status_label = tk.Label(status_slot, textvariable=head_var, bg=theme.PAPER, fg=theme.PAPER_OK,
                            font=F(T["lead"], True), justify="left")
    autowrap(status_label, status_slot)
    status_body = tk.Label(status_slot, textvariable=body_var, bg=theme.PAPER, fg=theme.PAPER_TEXT,
                           font=F(T["body"]), justify="left")
    autowrap(status_body, status_slot)

    # What happened: the end of a run in three plain lines, with Open folder and Details. The
    # result text above (head and body) then moves into Details.
    what = {"summary": None, "for": None}
    what_frame = tk.Frame(status_slot, bg=theme.PAPER)
    what_head = tk.Label(what_frame, bg=theme.PAPER, fg=theme.PAPER_OK, font=F(T["lead"], True),
                         justify="left", anchor="w")
    what_head.pack(anchor="w", pady=(SP["sm"], 0))
    autowrap(what_head, what_frame)
    what_body = tk.Label(what_frame, bg=theme.PAPER, fg=theme.PAPER_TEXT, font=F(T["body"]),
                         justify="left", anchor="w")
    what_body.pack(anchor="w", pady=(SP["xs"], 0))
    autowrap(what_body, what_frame)
    what_buttons = tk.Frame(what_frame, bg=theme.PAPER)
    what_buttons.pack(anchor="w", pady=(SP["sm"], 0))
    for text, command in (("Open folder", lambda: what_open_folder()),
                          ("Details", lambda: what_details())):
        w.PillButton(what_buttons, text, command, "plain", F(T["caption"]), outer=theme.PAPER,
                     pad=(SP["md"], 5)).pack(side="left", padx=(0, SP["sm"]))

    def show_what(result):
        """Show a summary.WhatHappened for the current result text, or hide the panel."""
        what["summary"], what["for"] = result, status_var.get() if result else None
        if result is None:
            what_frame.pack_forget()
        else:
            what_head.configure(text=result.outcome, fg={
                whatmod.OK: theme.PAPER_OK, whatmod.WARN: theme.PAPER_WARNING}.get(
                    result.tone, theme.PAPER_ERROR))
            what_body.configure(text="\n".join(result.lines()[1:]))
            what_frame.pack(fill="x")
        show_status()

    def what_open_folder():
        result = what["summary"]
        problem = (open_folder(result.folder) if result is not None and result.folder
                   else "This run has no folder to show.")
        if problem:
            messagebox.showinfo("Open folder", problem)

    def what_details():
        """The result's details: the full result text, the inventory and the timeline."""
        result = what["summary"]
        tl = tl_state["tl"]
        parts = ["\n".join(result.lines()) if result else "", "Result",
                 status_var.get().strip(), "Inventory",
                 "\n".join(f"  {line}" for line in (result.inventory if result else [])),
                 "Timeline", tl.text() if tl is not None else "(no timeline for this run)"]
        win = tk.Toplevel(root)
        win.title("What happened: details")
        win.configure(bg=w.BG)
        win.geometry("860x560")
        top_row = tk.Frame(win, bg=w.BG)
        top_row.pack(fill="x", padx=SP["lg"], pady=(SP["lg"], 0))
        label(top_row, "What happened", T["lead"], True).pack(side="left")
        w.PillButton(top_row, "Run log", lambda: open_log(), "plain", F(T["caption"]),
                     pad=(SP["md"], 4)).pack(side="right")
        frame = tk.Frame(win, bg=w.BG)
        frame.pack(fill="both", expand=True, padx=SP["lg"], pady=SP["lg"])
        box = text_box(frame, 24)
        scroll = tk.Scrollbar(frame, orient="vertical", command=box.yview)
        box.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        box.pack(side="left", fill="both", expand=True)
        set_text(box, "\n\n".join(parts))
        what["details"] = (win, box)
        return win

    def show_status(*_):  # no empty gap while there is nothing to say
        head, body = split_result(status_var.get())
        head_var.set(head)
        body_var.set(body)
        if what["summary"] is not None and what["for"] != status_var.get():
            what["summary"] = what["for"] = None  # a newer status replaces the summary
            what_frame.pack_forget()
        if what["summary"] is not None:  # the result text is in Details
            head = body = ""
        if head:
            status_label.pack(anchor="w", pady=(SP["sm"], 0))
        else:
            status_label.pack_forget()
        if body:
            status_body.pack(anchor="w", pady=(SP["xs"], 0))
        else:
            status_body.pack_forget()

    status_var.trace_add("write", show_status)

    from gitfurl.assembly_art import APP_MILESTONES, draw_canvas


    heading(det, "Installer")
    c = paper_card(det)
    c.pack(fill="x")
    ir = tk.Frame(c.body, bg=theme.PAPER_SURFACE)
    ir.pack(fill="x")

    def browse():
        path = filedialog.askopenfilename(title="Choose an installer",
                                          filetypes=[("Installers", "*.exe *.msi"), ("All", "*")])
        if path:
            installer_var.set(path)

    entry(ir, installer_var).pack(side="left", fill="x", expand=True, ipady=6)
    w.PillButton(ir, "Browse...", browse, "plain", F(T["body"]), outer=theme.PAPER_SURFACE
                 ).pack(side="left", padx=(10, 0))

    def segmented_for(var, choices, after=None):
        def build(parent):
            f = tk.Frame(parent, bg=parent.cget("bg"))
            buttons = {}

            def paint():
                for key, b in buttons.items():
                    b.style = "selected" if var.get() == key else "plain"
                    b._draw()

            var.trace_add("write", lambda *_: paint() if f.winfo_exists() else None)

            def pick(k):
                var.set(k)
                if after:
                    after()

            for key in choices:
                b = w.PillButton(f, key, lambda k=key: pick(k), "plain", F(T["caption"]),
                                 outer=parent.cget("bg"), pad=(10, 5))
                b.pack(side="left", padx=2)
                buttons[key] = b
            paint()
            return f

        return build

    # Put installer choices next to the selected file, before the other options.
    from gitfurl.choices_panel import ChoicesPanel
    from gitfurl.setup_choices import window_mode

    def choose_setup_mode(silent):
        # "Run Setup instead" from these buttons applies to this installer only (see refresh_plan)
        setup_for["installer"] = installer_var.get().strip()
        setup_var.set(True)
        unattended_var.set(silent)
        refresh_plan()

    heading(det, "Installer steps and choices (Inno Setup)")
    c = paper_card(det)
    c.pack(fill="x")
    choices_panel = ChoicesPanel(c.body, bg=theme.PAPER_SURFACE, fg=theme.PAPER_TEXT,
                                 muted=theme.PAPER_MUTED, font=F(T["body"]),
                                 small=F(T["caption"]), on_change=lambda: refresh_plan(),
                                 on_silent=lambda: choose_setup_mode(True),
                                 on_wizard=lambda: choose_setup_mode(False))
    choices_panel.frame.pack(fill="x")

    heading(det, "Options  (all off except creating the prefix and the memory limit)")
    c = paper_card(det)
    c.pack(fill="x")
    row(c, "Create the prefix if it does not exist", "On by default. The prefix is created first, "
        "then the installer runs.", lambda p: w.Switch(p, create_var), first=True)

    dest_widgets: dict = {}

    def browse_dest():
        text, error = pick_destination(selected_prefix_path(), dest_var.get(),
                                       selected_prefix(), filedialog.askdirectory)
        if error is not None:
            messagebox.showerror("Destination refused", error)
        elif text is not None:
            dest_var.set(text)

    def dest_widget(p):
        f = tk.Frame(p, bg=theme.PAPER_SURFACE)
        dest_widgets["entry"] = entry(f, dest_var)
        dest_widgets["entry"].configure(width=30)
        dest_widgets["entry"].pack(side="left", ipady=4)
        dest_widgets["browse"] = w.PillButton(f, "Browse...", browse_dest, "plain",
                                              F(T["caption"]), outer=theme.PAPER_SURFACE, pad=(10, 5))
        dest_widgets["browse"].pack(side="left", padx=(8, 0))
        return f

    dest_row = row(c, DEST_TITLE, DEST_NOTE, dest_widget, stacked=True)

    def refresh_dest(native: bool, prefix_ok: bool) -> None:
        """The Install folder row's Browse button and note for the current route and prefix."""
        if not prefix_ok:
            ok, why = False, DEST_NO_BROWSE
        else:
            ok, why = destination_browse_state(selected_prefix_path())
        if not native and ok:
            why = DEST_WINE
        dest_widgets["browse"].state(["!disabled"] if ok else ["disabled"])
        for child in dest_row.winfo_children()[-1:]:  # the title and note frame
            for lab in child.winfo_children()[-1:]:
                if lab.cget("text") != why:
                    lab.configure(text=why)

    memory_switch = {}

    def memory_widget(p):
        memory_switch["w"] = w.Switch(p, memory_var, command=lambda: refresh_plan())
        return memory_switch["w"]

    row(c, MEMORY_TITLE, MEMORY_NOTE, memory_widget)
    def setup_switched():
        setup_for["installer"] = None  # set by hand: kept for the next installer
        refresh_plan()

    row(c, SETUP_INSTEAD_TITLE, SETUP_INSTEAD_NOTE,
        lambda p: w.Switch(p, setup_var, command=setup_switched))
    row(c, UNATTENDED_TITLE, UNATTENDED_NOTE,
        lambda p: w.Switch(p, unattended_var, command=lambda: refresh_plan()))
    row(c, "Runtime", "wine (default), or proton through umu-run. gitfurl itself downloads nothing, "
        "but umu-run may download its runtime on first use.",
        segmented_for(runtime_var, RUNTIMES, lambda: refresh_plan()))

    def proton_row(p):
        f = tk.Frame(p, bg=theme.PAPER_SURFACE)
        entry(f, proton_var).pack(side="left", ipady=4)
        w.PillButton(f, "Folder...", lambda: proton_var.set(
            filedialog.askdirectory(title="Choose the Proton folder") or proton_var.get()),
            "plain", F(T["caption"]), outer=theme.PAPER_SURFACE, pad=(10, 5)).pack(side="left", padx=(8, 0))
        return f

    row(c, "Proton folder", "Only used with the proton runtime. Defaults to PROTONPATH.",
        proton_row, stacked=True)

    portable_switch = {}

    def portable_widget(p):
        portable_switch["w"] = w.Switch(p, portable_var, command=lambda: refresh_plan())
        return portable_switch["w"]

    portable_row = row(c, "Offline Setup (portable install)", PORTABLE_NOTE,
                       portable_widget)

    def refresh_portable():
        ok, reason = portable_option_state(runtime_var.get(), shutil.which("bwrap"))
        if not ok:
            portable_var.set(False)
        portable_switch["w"].set_enabled(ok)
        for child in portable_row.winfo_children()[-1:]:  # the title and note frame
            for lab in child.winfo_children()[-1:]:
                lab.configure(text=reason)

    runtime_var.trace_add("write", lambda *_: refresh_portable())
    refresh_portable()

    scan_switch = {}

    def scan_widget(p):
        scan_switch["w"] = w.Switch(p, scan_var, command=lambda: refresh_plan())
        return scan_switch["w"]

    scan_row = row(c, "Scan the installer with ClamAV first", SCAN_NOTE, scan_widget)
    scan_reason = {"text": SCAN_NOTE}

    def refresh_scan():
        ok, reason = scan_option_state(scanmod.find_clamscan())
        if not ok:
            scan_var.set(False)
        scan_switch["w"].set_enabled(ok)
        scan_reason["text"] = reason
        for child in scan_row.winfo_children()[-1:]:  # the title and note frame
            for lab in child.winfo_children()[-1:]:
                lab.configure(text=reason)

    refresh_scan()

    advanced_panel = paper_card(det)
    advanced_panel.pack(fill="x", pady=(SP["md"], 0))
    advanced_open = {"on": False}  # collapsed in every mode; active choices keep it open
    advanced_summary = tk.StringVar()
    advanced_button = w.PillButton(advanced_panel.body, "Advanced options",
                                   lambda: toggle_advanced(), "plain", F(T["body"]),
                                   outer=theme.PAPER_SURFACE)
    advanced_button.pack(anchor="w")
    advanced_note = label(advanced_panel.body, "", T["caption"], False, w.MUTED, w.PANEL,
                          textvariable=advanced_summary, justify="left", anchor="w")
    advanced_note.pack(fill="x", pady=(SP["sm"], 0))
    autowrap(advanced_note, advanced_panel.body)
    c = advanced_card = paper_card(advanced_panel.body)
    c.pack(fill="x", pady=(SP["sm"], 0))
    row(c, WINE_ADDONS_TITLE, WINE_ADDONS_NOTE,
        lambda p: w.Switch(p, addons_var, command=lambda: refresh_plan()), first=True)

    row(c, LINK_NAMES_TITLE, LINK_NAMES_NOTE,
        lambda p: w.Switch(p, link_var, command=lambda: refresh_plan()))
    row(c, BAD_INDEX_CRC_TITLE, BAD_INDEX_CRC_NOTE,
        lambda p: w.Switch(p, bad_index_crc_var, command=lambda: refresh_plan()))
    row(c, KEEP_BAD_CRC_TITLE, KEEP_BAD_CRC_NOTE,
        lambda p: w.Switch(p, keep_bad_crc_var, command=lambda: refresh_plan()))
    row(c, SETUP_ENTRIES_TITLE, SETUP_ENTRIES_NOTE,
        lambda p: w.Switch(p, entries_var, command=lambda: refresh_plan()))
    row(c, "Show what the installer changed on my system",
        "Lists new files and registry keys in the prefix and in a few places outside it.",
        lambda p: w.Switch(p, changes_var))
    row(c, "Detailed log", "Also writes a JSON event log with progress samples next to the log.",
        lambda p: w.Switch(p, detail_var))
    row(c, "Find the installed program",
        "Guesses which new program the installer added, from names and sizes. Local only; "
        "nothing is run or added to any launcher.", lambda p: w.Switch(p, find_var))
    row(c, "Delete the original installer after a good run",
        "installer = the file, folder = everything beside it. Only when it exits with status 0.",
        segmented_for(cleanup_var, MODES))

    advanced_flags = (
        (addons_var, "Wine add-ons"), (link_var, "Archive name links"),
        (bad_index_crc_var, "Accept bad index checksum"),
        (keep_bad_crc_var, "Keep files with bad checksums"),
        (entries_var, "Apply setup entries"), (changes_var, "Changes report"),
        (detail_var, "Detailed log"), (find_var, "Find installed program"),
    )

    def refresh_advanced(*_):
        active = [name for var, name in advanced_flags if var.get()]
        if cleanup_var.get() != "none":
            active.append("Cleanup: " + cleanup_var.get())
        advanced_summary.set("Active advanced choices: " + ", ".join(active)
                             if active else "No advanced overrides selected.")
        if active:
            advanced_open["on"] = True
        advanced_button.text = ("Clear active choices to collapse" if active else
                                "Hide advanced options" if advanced_open["on"] else
                                "Show advanced options")
        advanced_button.state(["disabled"] if active else ["!disabled"])
        advanced_button.refit()
        if advanced_open["on"]:
            if not advanced_card.winfo_manager():
                advanced_card.pack(fill="x", pady=(SP["sm"], 0))
        else:
            advanced_card.pack_forget()

    def toggle_advanced():
        if busy["on"]:
            return
        advanced_open["on"] = not advanced_open["on"]
        refresh_advanced()

    for var, _name in advanced_flags:
        var.trace_add("write", refresh_advanced)
    cleanup_var.trace_add("write", refresh_advanced)
    refresh_advanced()

    heading(det, "Plan  (nothing runs until you approve)")
    c = paper_card(det)
    c.pack(fill="x")
    plan_box = text_box(c.body, 8)
    plan_box.configure(bg=theme.PAPER_INPUT, fg=theme.PAPER_TEXT,
                       highlightbackground=theme.PAPER_BORDER)
    plan_box.pack(fill="x")

    heading(det, "Progress")
    c = paper_card(det)
    c.pack(fill="x")
    from gitfurl.build_progress import BuildProgress

    build_progress = BuildProgress(c.body, F(T["body"]))
    build_progress.frame.pack(fill="x", pady=(0, SP["sm"]))
    bar = w.Bar(c.body)
    bar.pack(fill="x")
    progress_label = tk.Label(c.body, textvariable=progress_var, bg=theme.PAPER_SURFACE, fg=theme.PAPER_MUTED,
                              font=F(T["caption"]), justify="left", anchor="w")
    progress_label.pack(fill="x", pady=(SP["sm"], 0))
    autowrap(progress_label, c.body)

    # ---- Activity: what the run is doing now (gitfurl.activity), read on the Tk thread ----
    heading(det, "Activity")
    c = paper_card(det)
    c.pack(fill="x")
    activity_var = tk.StringVar(value=activity.panel_text(None))
    activity_label = tk.Label(c.body, textvariable=activity_var, bg=theme.PAPER_SURFACE, fg=theme.PAPER_MUTED,
                              font=F(T["caption"]), justify="left", anchor="w")
    activity_label.pack(fill="x")
    autowrap(activity_label, c.body)
    live: dict = {"text": None}  # a callable giving the panel's text while a run works

    def activity_tick(last: bool = False):
        if live["text"] is not None:
            try:  # a snapshot reads counters only; it never waits for the unpack
                activity_var.set(live["text"]())
            except Exception:  # noqa: BLE001 - the panel must never stop the window
                activity_var.set("Activity is unavailable for this run.")
        if last:
            live["text"] = None
        else:
            root.after(ACTIVITY_MS, activity_tick)

    root.after(ACTIVITY_MS, activity_tick)

    # ---- Timeline: what each step of the run did and why (gitfurl.timeline) ----
    # Self-contained: the run code calls timeline_begin, timeline_tick, timeline_note_stop
    # and timeline_finish; the library calls last_run_button.
    from gitfurl import timeline as tlmod

    tl_state: dict = {"tl": None, "lines": [], "version": -1, "open": True, "prefix": None,
                      "last_run": {}, "buttons": {}}

    def timeline_text(parent, height):
        """A read-only text in the normal (not monospace) font, with its own scroll bar."""
        frame = tk.Frame(parent, bg=w.PANEL)
        box = tk.Text(frame, height=height, bg=w.BG, fg=FG, relief="flat", bd=0, wrap="word",
                      highlightthickness=1, highlightbackground=w.LINE, state="disabled",
                      font=F(T["body"]), padx=10, pady=SP["sm"], spacing1=2, cursor="arrow")
        bar = tk.Scrollbar(frame, orient="vertical", command=box.yview, bg=w.PANEL,
                           troughcolor=w.BG, activebackground=w.LINE, highlightthickness=0,
                           bd=0, width=12)
        box.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        box.pack(side="left", fill="both", expand=True)
        box.tag_configure("muted", foreground=w.MUTED)
        box.tag_configure("end", foreground=w.CYAN, font=F(T["body"], True))
        return frame, box

    def timeline_render(box, lines, old):
        """Show `lines`, rewriting only from the first row that changed; keeps following the
        newest row unless the user scrolled up."""
        keep = 0
        while keep < min(len(lines), len(old)) and lines[keep] == old[keep]:
            keep += 1
        following = box.yview()[1] >= 0.999
        box.configure(state="normal")
        box.delete(f"{keep}.end" if keep else "1.0", "end")
        for i, line in enumerate(lines[keep:], keep):
            if i:
                box.insert("end", "\n")
            stamp, _sp, rest = line.partition("  ")
            what, sep, why = rest.partition(tlmod.SEP)
            end = i == len(lines) - 1 and tl_state["tl"] is not None and tl_state["tl"].ended \
                and box is tl_box
            box.insert("end", stamp + "  ", "muted")
            box.insert("end", what, "end" if end else ())
            if sep:
                box.insert("end", sep + why, "muted")
        box.configure(state="disabled")
        if following:
            box.see("end")  # at once; nothing in this panel moves on its own otherwise

    def timeline_show(on):
        tl_state["open"] = on
        tl_toggle.text = "Hide" if on else "Show"
        tl_toggle.refit()
        if on:
            tl_card.pack(fill="x")
        else:
            tl_card.pack_forget()
            tl_slot.configure(height=1)

    def copy_text(text):
        root.clipboard_clear()
        root.clipboard_append(text)

    def current_run_file():
        """The current run's saved timeline or log (None before a run has saved one)."""
        tl = tl_state["tl"]
        if tl is None or tl_state.get("preview"):
            return None
        return tl.path or tl.log_path

    def open_support_report(source):
        """The scrubbed support report, read-only, first; Copy and Save need a press."""
        from gitfurl import report

        try:
            det_, choice, _err = current_route()
            names = report.plan_names(det_, choice)
        except Exception:  # noqa: BLE001 - extra names only remove more; none is fine
            names = []
        wine, umu = wine_path.get("version"), bool(wine_path["umu"])  # from the doctor
        notice, text, shareable = support_report_view(source, names, wine, umu)
        win = tk.Toplevel(root)
        win.title("Support report")
        win.configure(bg=w.BG)
        win.geometry("860x560")
        top_row = tk.Frame(win, bg=w.BG)
        top_row.pack(fill="x", padx=SP["lg"], pady=(SP["lg"], 0))
        label(top_row, "Support report", T["lead"], True).pack(side="left")
        done_var = tk.StringVar(win, "")

        def copy():
            copy_text(text)
            done_var.set("Copied to the clipboard. Nothing was sent anywhere.")

        def save():
            path = filedialog.asksaveasfilename(parent=win, title="Save the support report",
                                                initialfile="gitfurl-support-report.txt",
                                                defaultextension=".txt")
            if not path:
                return
            try:
                report.write_report(Path(path), text)
            except FileExistsError:
                messagebox.showerror("Save the support report", "That file exists (or is a "
                                     "link); nothing was written. Choose a new name.", parent=win)
                return
            except OSError as exc:
                messagebox.showerror("Save the support report", "The file could not be "
                                     f"written ({exc.strerror or exc}).", parent=win)
                return
            done_var.set(f"Saved to {short_path(Path(path))} (readable only by you). Nothing "
                         "was sent anywhere.")

        buttons = {}
        if shareable:
            buttons["save"] = w.PillButton(top_row, "Save…", save, "plain", F(T["caption"]),
                                           pad=(SP["md"], 4))
            buttons["copy"] = w.PillButton(top_row, "Copy", copy, "plain", F(T["caption"]),
                                           pad=(SP["md"], 4))
            buttons["save"].pack(side="right", padx=(SP["sm"], 0))
            buttons["copy"].pack(side="right")
        note = label(win, notice, T["body"], False, w.YELLOW if shareable else w.MUTED,
                     justify="left", anchor="w")
        note.pack(fill="x", padx=SP["lg"], pady=(SP["sm"], 0))
        autowrap(note, win)
        label(win, "", T["caption"], False, w.MUTED, textvariable=done_var).pack(
            anchor="w", padx=SP["lg"])
        box = text_box(win, 22)
        box.pack(fill="both", expand=True, padx=SP["lg"], pady=SP["lg"])
        set_text(box, text)
        tl_state["report"] = {"win": win, "text": text, "notice": notice, "box": box,
                              "buttons": buttons, "copy": copy, "done": done_var}
        return win

    def open_log(path=None, timeline=None):
        """Show a private run log, following new output until the reader pauses it."""
        win = tk.Toplevel(root)
        win.title("Run log")
        win.configure(bg=w.BG)
        win.geometry("860x520")
        win.minsize(420, 260)
        controls = tk.Frame(win, bg=w.BG)
        controls.pack(fill="x", padx=12, pady=(12, 0))
        following = tk.BooleanVar(win, True)
        status = tk.StringVar(win, "Following latest output")
        note = label(win, "Local output may include your user name and paths. "
                     "Scroll up to pause; return to the bottom or enable Follow latest to resume.",
                     T["caption"], fg=w.MUTED, justify="left", anchor="w")
        note.pack(fill="x", padx=12, pady=(6, 0))
        autowrap(note, win)
        frame = tk.Frame(win, bg=w.BG)
        frame.pack(fill="both", expand=True, padx=12, pady=12)
        box = text_box(frame, 22)
        bar = tk.Scrollbar(frame, orient="vertical", bg=w.MUTED, troughcolor=w.PANEL,
                           activebackground=FG, width=16, bd=1, highlightthickness=0)
        bar.pack(side="right", fill="y")
        box.pack(side="left", fill="both", expand=True)
        box.configure(yscrollcommand=bar.set)
        shown = timer = None
        paused_by_scroll = False

        def sync_scroll():
            nonlocal paused_by_scroll
            # Even one line above the bottom is a deliberate pause. The
            # scrollbar fraction may be very close to 1 for a long log.
            at_bottom = box.yview()[1] == 1.0
            if following.get() and not at_bottom:
                following.set(False)
                paused_by_scroll = True
            elif paused_by_scroll and at_bottom:
                following.set(True)
                paused_by_scroll = False

        def refresh(check_scroll=True):
            nonlocal shown, timer
            if timer is not None:
                win.after_cancel(timer)
                timer = None
            active = timeline is not None and not timeline.ended
            if check_scroll and shown is not None:
                sync_scroll()
            if following.get():
                log = timeline.log_path if timeline is not None else path
                if log is None:
                    body = ("Waiting for this run to open its log…" if active else
                            "No log for this run. See the timeline for details.")
                else:
                    try:
                        body = read_log_tail(log) or "Waiting for log output…"
                    except OSError as exc:
                        body = f"The log could not be read ({exc.strerror or exc})."
                if body != shown:
                    set_text(box, body)
                    shown = body
                box.see("end")
                status.set("Following latest output" if active else "End of log")
            else:
                status.set("Paused — return to bottom or enable Follow latest"
                           if paused_by_scroll else "Paused — enable Follow latest to catch up")
            if active or (timeline is not None and paused_by_scroll):
                timer = win.after(1000, refresh)

        def pause_if_scrolled():
            sync_scroll()
            refresh(check_scroll=False)

        def toggle_follow():
            nonlocal paused_by_scroll
            # An explicit pause remains in force even at the bottom.
            paused_by_scroll = False
            refresh(check_scroll=False)

        def scroll(*args):
            box.yview(*args)
            pause_if_scrolled()

        def wheel_or_key(_event):
            # Tk's Text class binding runs after the widget binding.
            box.after_idle(pause_if_scrolled)

        bar.configure(command=scroll)
        for seq in ("<Button-4>", "<Button-5>", "<MouseWheel>", "<Key-Prior>",
                    "<Key-Next>", "<Control-Home>", "<Key-Up>", "<Key-Down>"):
            box.bind(seq, wheel_or_key, add="+")
        follow = tk.Checkbutton(controls, text="Follow latest", variable=following,
                                command=toggle_follow, bg=w.BG, fg=FG, selectcolor=w.PANEL,
                                activebackground=w.BG, activeforeground=FG,
                                font=F(T["body"]))
        follow.pack(side="left")
        label(controls, textvariable=status, size=T["caption"], fg=w.MUTED).pack(side="right")

        def cancel_refresh(event):
            if event.widget is win and timer is not None:
                win.after_cancel(timer)

        win.bind("<Destroy>", cancel_refresh)
        refresh(check_scroll=False)
        return win

    def open_current_log():
        open_log(timeline=None if tl_state.get("preview") else tl_state["tl"])

    # The buttons sit in the heading row, a plain frame: a card far down the page is drawn
    # (and its buttons mapped) only once it has been on screen, and Tab must reach them.
    # They are made in screen order (Copy, Open run log, Hide) so Tab follows the screen.
    tl_top = tk.Frame(det, bg=theme.PAPER)
    tl_top.pack(fill="x", pady=(SP["lg"], SP["sm"] - 2))
    label(tl_top, "TIMELINE", T["caption"], True, w.MUTED).pack(side="left", padx=SP["xs"])
    tl_copy = w.PillButton(tl_top, "Copy", lambda: copy_text("\n".join(tl_state["lines"])),
                           "plain", F(T["caption"]), pad=(SP["md"], 4))
    # Both open the scrubbed report read-only first; copying or saving takes a press there.
    tl_report = w.PillButton(tl_top, "Copy support report",
                             lambda: open_support_report(current_run_file()), "plain",
                             F(T["caption"]), pad=(SP["md"], 4))
    tl_report_save = w.PillButton(tl_top, "Save…",
                                  lambda: open_support_report(current_run_file()), "plain",
                                  F(T["caption"]), pad=(SP["md"], 4))
    tl_log = w.PillButton(tl_top, "Open run log", open_current_log, "plain", F(T["caption"]),
                          pad=(SP["md"], 4))
    tl_toggle = w.PillButton(tl_top, "Hide", lambda: timeline_show(not tl_state["open"]),
                             "ghost", F(T["caption"]), pad=(SP["sm"], 2))
    tl_toggle.pack(side="right", padx=(SP["sm"], 0))
    tl_log.pack(side="right", padx=(SP["sm"], 0))
    tl_report_save.pack(side="right", padx=(SP["sm"], 0))
    tl_report.pack(side="right", padx=(SP["sm"], 0))
    tl_copy.pack(side="right")
    tl_slot = tk.Frame(det, bg=theme.PAPER, height=1)
    tl_slot.pack(fill="x")
    tl_card = paper_card(tl_slot)
    tl_card.pack(fill="x")
    tl_frame, tl_box = timeline_text(tl_card.body, 10)
    tl_frame.pack(fill="x")
    label(tl_card.body, "What each step of the run did and why. Saved next to the run's log.",
          T["caption"], False, w.MUTED, w.PANEL, justify="left", anchor="w").pack(
        fill="x", pady=(SP["sm"], 0))
    timeline_render(tl_box, ["No run in this window yet. When a run starts, each step shows "
                             "here with the reason for it."], [])

    def timeline_tick():
        tl = tl_state["tl"]
        if tl is None or tl.version == tl_state["version"]:
            return
        tl_state["version"] = tl.version
        lines = tl.lines()
        timeline_render(tl_box, lines, tl_state["lines"])
        tl_state["lines"] = lines

    def timeline_begin(prefix_path, exists, create, target=None):
        """After the approval: a new timeline with the plan's rows (route, reasons, prefix,
        what is skipped) and the approval."""
        det_, choice, _err = current_route()
        tl = tlmod.Timeline()
        tlmod.plan_entries(tl, det_, choice, prefix_path, exists, create, target,
                           entries_var.get())
        tlmod.choices_entry(tl, choices_panel.picked())
        tlmod.approval_entry(tl, "window")
        tl_state.update(tl=tl, version=-1, prefix=selected_prefix(), preview=False,
                        run_key=timeline_key())
        tl_state["lines"] = []
        timeline_render(tl_box, [], ["-"])
        timeline_show(True)
        timeline_tick()
        return tl

    def timeline_key():
        return (route_cache.get("key"), selected_prefix(), create_var.get(), dest_var.get())

    def timeline_preview():
        """Before a run: the rows the plan starts the timeline with (route, reasons, prefix,
        what is skipped). Nothing is saved; the last run's timeline stays while its installer
        and prefix stay chosen."""
        tl = tl_state["tl"]
        if busy["on"] or (tl is not None and not tl_state.get("preview") and not tl.ended):
            return
        try:
            det_, choice, _err = current_route()
            key = timeline_key()
            if det_ is None or key == tl_state.get("preview_key" if tl_state.get("preview")
                                                   else "run_key"):
                return
            path = prefixes_root() / validate_prefix_name(selected_prefix())
        except Exception:  # noqa: BLE001 - the checklist shows the problem; nothing runs
            return
        preview = tlmod.Timeline()
        try:
            choice = with_dest(choice)
        except ValueError:  # a destination gitfurl refuses: the plan box says why
            pass
        target = choice.extract.target if choice is not None and choice.extract else None
        tlmod.plan_entries(preview, det_, choice, path, path.is_dir(), create_var.get(), target,
                           entries_var.get())
        preview.add("note", "Nothing has run yet",
                    "these rows start the run's timeline once you approve the plan")
        tl_state.update(tl=preview, preview=True, preview_key=key, version=-1)
        timeline_tick()

    def timeline_note_stop():
        tl = tl_state["tl"]
        if tl is not None:
            tl.add("note", "You pressed Stop", "you confirmed the Stop dialog; only what "
                   "gitfurl started is stopped")
        timeline_tick()

    def timeline_finish():
        """The outcome row, from the result headline, once the run has ended."""
        tl = tl_state["tl"]
        if busy["on"] or tl is None or tl.ended or tl_state.get("preview"):
            return  # still running (a second approval after a scan match started it again)
        if str(root.tk.call("grab", "current")):  # a dialog is open (the scan's second
            root.after(200, timeline_finish)  # question): its answer decides the end
            return
        tl.save(logs_root(), tl_state["prefix"])
        tl.end(*tlmod.end_words(head_var.get(), body_var.get()))
        timeline_tick()

    def open_last_run(name, path):
        """A prefix's last saved timeline, read-only, in its own window."""
        try:
            text = tlmod.read_text(path)
        except OSError as exc:
            text = f"The timeline could not be read ({exc.strerror or exc})."
        win = tk.Toplevel(root)
        win.title(f"Last run: {name}")
        win.configure(bg=w.BG)
        win.geometry("860x520")
        top_row = tk.Frame(win, bg=w.BG)
        top_row.pack(fill="x", padx=SP["lg"], pady=(SP["lg"], 0))
        label(top_row, f"Last run of {name}", T["lead"], True).pack(side="left")
        log = tlmod.log_for(path)
        copy = w.PillButton(top_row, "Copy", lambda: copy_text(text), "plain", F(T["caption"]),
                            pad=(SP["md"], 4))
        rep = w.PillButton(top_row, "Copy support report", lambda: open_support_report(path),
                           "plain", F(T["caption"]), pad=(SP["md"], 4))
        rep_save = w.PillButton(top_row, "Save…", lambda: open_support_report(path),
                                "plain", F(T["caption"]), pad=(SP["md"], 4))
        w.PillButton(top_row, "Open run log", lambda: open_log(log), "plain", F(T["caption"]),
                     pad=(SP["md"], 4)).pack(side="right", padx=(SP["sm"], 0))
        rep_save.pack(side="right", padx=(SP["sm"], 0))
        rep.pack(side="right", padx=(SP["sm"], 0))
        copy.pack(side="right")
        label(win, short_path(path), T["caption"], False, w.MUTED).pack(
            anchor="w", padx=SP["lg"], pady=(SP["xs"], 0))
        frame, box = timeline_text(win, 20)
        frame.pack(fill="both", expand=True, padx=SP["lg"], pady=SP["lg"])
        timeline_render(box, text.splitlines(), [])
        box.see("end")
        tl_state["last_run"][name] = (win, box)
        return win

    def last_run_button(parent, name):
        """'Last run' on a library card, when the prefix has a saved timeline."""
        path = tlmod.latest(logs_root(), name)
        if path is None:
            return
        b = w.PillButton(parent, "Last run", lambda: open_last_run(name, path), "plain",
                         F(T["caption"]), outer=w.PANEL, pad=(SP["md"], 4))
        b.pack(side="right", padx=(SP["sm"], 0))
        tl_state["buttons"][name] = b
    warn_label = tk.Label(det, text=WARNING, bg=theme.PAPER, fg=theme.PAPER_WARNING, font=F(T["caption"]),
                          justify="left")
    warn_label.pack(anchor="w", pady=(SP["lg"], 0))
    autowrap(warn_label, det)
    # The action bar stays on screen whatever the scroll position. It is built last so that
    # Tab reaches it after the options, which is also where it is on screen.
    action = tk.Frame(pages["details"], bg=SIDE)
    action.grid(row=2, column=0, sticky="ew")
    tk.Frame(action, bg=w.LINE, height=1).pack(fill="x")
    action_in = tk.Frame(action, bg=SIDE)
    action_in.pack(fill="x", padx=SP["xl"], pady=SP["md"])
    buttons_box = tk.Frame(action_in, bg=SIDE)
    buttons_box.pack(side="right")
    reason_var = tk.StringVar()
    reason_label = tk.Label(action_in, textvariable=reason_var, bg=SIDE, fg=w.AMBER,
                            font=F(T["body"]), justify="left", anchor="w")
    reason_label.pack(side="left", fill="x", expand=True, padx=(0, SP["md"]))
    autowrap(reason_label, action_in, margin=330)
    stop_btn = w.PillButton(buttons_box, "Stop", lambda: stop_clicked(), "plain", F(T["body"]),
                            outer=SIDE)  # packed only during a run
    create_btn = w.PillButton(buttons_box, "Create now", lambda: create_clicked(), "plain",
                              F(T["body"]), outer=SIDE)
    create_btn.pack(side="left", padx=(0, SP["md"]))
    run_btn = w.PillButton(buttons_box, "Run installer", lambda: run_clicked(), "accent",
                           F(T["lead"], True), outer=SIDE, pad=(22, 10))
    run_btn.pack(side="left")

    # ---- Settings page ----
    st = scroll_page("settings")
    label(st, "Settings", T["title"], True).pack(anchor="w")
    heading(st, "Environment")
    env_card = w.RoundCard(st)
    env_card.pack(fill="x")
    env_rows = tk.Frame(env_card.body, bg=w.PANEL)
    env_rows.pack(fill="x")
    w.PillButton(env_card.body, "Check again", lambda: refresh_env(), "plain", F(T["caption"]),
                 outer=w.PANEL, pad=(SP["md"], 6)).pack(anchor="w", pady=(SP["sm"], 0))

    # ---- view settings: the View menu and the Window card share these ----
    size_names = {"smaller": "Smaller", "normal": "Normal", "larger": "Larger"}
    size_var = tk.StringVar(value=size_names[view["prefs"].text_size])
    motion_var = tk.BooleanVar(value=view["prefs"].reduced_motion)
    remember_var = tk.BooleanVar(value=view["prefs"].remember_size)

    def walk_widgets(wd):
        yield wd
        for child in wd.winfo_children():
            yield from walk_widgets(child)

    def set_view(**changes):
        old = view["prefs"]
        new = view["prefs"] = replace(old, **changes)
        if new.text_size != old.text_size:
            for (size, _bold, _mono, _step), font in fonts.items():
                font.configure(size=round(size * new.scale))
            for wd in walk_widgets(root):
                if isinstance(wd, w.PillButton):
                    wd.refit()
        size_var.set(size_names[new.text_size])
        motion_var.set(new.reduced_motion)
        remember_var.set(new.remember_size)
        problem = viewprefs.save(new)
        if problem:
            messagebox.showerror("View settings", problem)

    def text_size_step(step):
        order = list(viewprefs.TEXT_SIZES)
        i = order.index(view["prefs"].text_size)
        set_view(text_size=order[max(0, min(len(order) - 1, i + step))])

    heading(st, "Window")
    c = w.RoundCard(st)
    c.pack(fill="x")
    row(c, "Text size", "Also in the View menu (Ctrl+= and Ctrl+-). Saved for the next start.",
        segmented_for(size_var, list(size_names.values()),
                      after=lambda: set_view(text_size=size_var.get().lower())), first=True)
    row(c, "Reduce motion", "The page moves at once when you turn the mouse wheel, without the "
        "glide.", lambda p: w.Switch(p, motion_var,
                                     command=lambda: set_view(reduced_motion=motion_var.get())))
    row(c, "Remember window size", "gitfurl starts with the size it had when you closed it. "
        "Where it opens is up to your desktop.",
        lambda p: w.Switch(p, remember_var,
                           command=lambda: set_view(remember_size=remember_var.get())))
    from gitfurl.i18n import LANGUAGES, tr

    language_var = tk.StringVar(value=LANGUAGES.get(view["prefs"].language, "English"))
    by_name = {name: code for code, name in LANGUAGES.items()}

    def pick_language():
        code = by_name[language_var.get()]
        set_view(language=code)
        language_note.configure(text=tr(code, "language_note"))

    language_row = row(c, tr("en", "language"), tr(view["prefs"].language, "language_note"),
                       segmented_for(language_var, list(LANGUAGES.values()),
                                     after=pick_language))
    language_note = language_row.winfo_children()[-1].winfo_children()[-1]  # the row's note
    label(st, f"View settings are kept in {short_path(viewprefs.prefs_path())} ("
          "written when you change one).", T["caption"], False, w.MUTED).pack(
        anchor="w", pady=(SP["sm"], 0))

    # ---- Where games go: the games folder, applied only by Save ----
    games = {"pending": None}  # None: nothing chosen; "default"; or a gamesfolder.Check
    games_now_var = tk.StringVar()
    games_check_var = tk.StringVar()

    def games_now_text():
        where = gamesfolder.current()
        if where.problem:
            return (f"Now: {short_path(where.root)} (the default; the saved folder "
                    f"{short_path(where.saved)} cannot be used now: {where.problem})")
        how = {"default": "the default", "saved": "chosen here",
               "run": "chosen for this run"}[where.source]
        return f"Now: {short_path(where.root)} ({how})"

    def games_show_pending():
        p = games["pending"]
        if p is None:
            games_check_var.set("")
            games_save.state(["disabled"])
        elif p == "default":
            games_check_var.set("New prefixes will go to the default folder "
                                f"{short_path(gamesfolder.default_root())}. Nothing "
                                "is moved. Press Save to use it.")
            games_save.state(["!disabled"])
        else:
            lines = p.lines()
            if p.ok:
                lines.append("Nothing is moved: prefixes already made stay where they are. "
                             "Press Save to use this folder.")
            games_check_var.set("\n".join(lines))
            games_save.state(["!disabled" if p.ok else "disabled"])
        games_check.configure(fg=w.RED if p not in (None, "default") and not p.ok else w.MUTED)

    def games_choose():
        if busy["on"]:
            return
        start = str(gamesfolder.current().root)
        chosen = filedialog.askdirectory(title="Choose the games folder", parent=root,
                                         initialdir=start if os.path.isdir(start) else
                                         str(Path.home()), mustexist=False)
        if not chosen:
            return
        games["pending"] = gamesfolder.check(chosen)
        games_show_pending()

    def games_default():
        if busy["on"]:
            return
        games["pending"] = "default"
        games_show_pending()

    def games_save_clicked():
        p = games["pending"]
        if busy["on"] or p is None or (p != "default" and not p.ok):
            return
        _check, problem = gamesfolder.save(None if p == "default" else p.path)
        if problem:
            messagebox.showerror("Games folder", problem)
            if _check is not None:
                games["pending"] = _check
                games_show_pending()
            return
        games["pending"] = None
        games_now_var.set(games_now_text())
        games_show_pending()
        refresh_list()
        messagebox.showinfo("Games folder", "Saved. New prefixes go to "
                            f"{short_path(gamesfolder.current().root)}. Prefixes already made "
                            "were not moved.")

    heading(st, "Where games go")
    c = w.RoundCard(st)
    c.pack(fill="x")

    def games_widgets(parent):
        box = tk.Frame(parent, bg=w.PANEL)
        for text, command, style in (("Choose...", games_choose, "plain"),
                                     ("Use the default", games_default, "plain"),
                                     ("Save", games_save_clicked, "accent")):
            b = w.PillButton(box, text, command, style, F(T["caption"]), outer=w.PANEL)
            b.pack(side="left", padx=(0, SP["sm"]))
            games_buttons[text] = b
        return box

    games_buttons: dict = {}
    games_now_var.set(games_now_text())
    row(c, "Games folder", "Where gitfurl makes new prefixes. Choose a folder on another drive "
        "if you like; it must use a Linux file system (not NTFS, FAT or exFAT). Nothing changes "
        "until you press Save, and prefixes already made are not moved.", games_widgets,
        first=True, stacked=True)
    games_now = label(c.body, "", T["caption"], False, FG, w.PANEL, justify="left",
                      textvariable=games_now_var)
    games_now.pack(anchor="w", pady=(SP["sm"], 0))
    autowrap(games_now, c.body, minimum=80)
    games_check = label(c.body, "", T["caption"], False, w.MUTED, w.PANEL, justify="left",
                        textvariable=games_check_var)
    games_check.pack(anchor="w", pady=(SP["xs"], 0))
    autowrap(games_check, c.body, minimum=80)
    games_save = games_buttons["Save"]
    games_save.state(["disabled"])

    def save_install_defaults(reset=False):
        if busy["on"]:
            return
        prefs = (installprefs.InstallPrefs() if reset else
                 installprefs.InstallPrefs(scan_var.get(), detail_var.get(),
                                           changes_var.get(), find_var.get()))
        problem = installprefs.save(prefs)
        if problem:
            messagebox.showerror("Installation defaults", problem)
            return
        if reset:
            scan_var.set(prefs.scan)
            detail_var.set(prefs.detailed_log)
            changes_var.set(prefs.show_changes)
            find_var.set(prefs.find_program)
            refresh_plan()
        messagebox.showinfo("Installation defaults", "Defaults reset." if reset else
                            "Defaults saved for the next start.")

    heading(st, "Installation defaults")
    c = w.RoundCard(st)
    c.pack(fill="x")
    row(c, "Save current defaults", "Remember scan, detailed log, changes report and find "
        "program options only. The plan and approval are still required.",
        lambda p: w.PillButton(p, "Save defaults", save_install_defaults, "plain",
                               F(T["caption"]), outer=w.PANEL), first=True)
    row(c, "Reset defaults", "Return these four options to their original defaults.",
        lambda p: w.PillButton(p, "Reset defaults", lambda: save_install_defaults(True),
                               "plain", F(T["caption"]), outer=w.PANEL))

    heading(st, "About")
    c = w.RoundCard(st)
    c.pack(fill="x")
    row(c, "gitfurl", f"Version {__version__}. Licence GPL-3.0-or-later. Not affiliated with Wine "
        "or any publisher.", first=True)
    row(c, "Safety", WARNING.replace("\n", " "))

    def show_text(title, body):
        win = tk.Toplevel(root)
        win.title(title)
        win.configure(bg=w.BG)
        box = text_box(win, min(24, body.count("\n") + 2), size=10)
        box.pack(fill="both", expand=True, padx=12, pady=12)
        set_text(box, body)

    def choose_installer():
        if busy["on"]:
            return
        show("details")
        browse()

    menubar = tk.Menu(root, tearoff=0, bg=SIDE, fg=FG, activebackground=w.LINE, font=F(T["body"]),
                      activeforeground=FG, relief="flat", bd=0)
    menu_style = dict(tearoff=0, bg=w.PANEL, fg=FG, activebackground=w.LINE, font=F(T["body"]),
                      activeforeground=FG, selectcolor=w.ORANGE, relief="flat", bd=1)
    file_menu = tk.Menu(menubar, **menu_style)
    file_menu.add_command(label="Choose installer...", accelerator="Ctrl+O",
                          command=choose_installer)
    file_menu.add_command(label="New prefix...", accelerator="Ctrl+N",
                          command=lambda: new_prefix())
    file_menu.add_command(label="Delete prefix...",
                          command=lambda: delete_clicked(selected_prefix()))
    file_menu.add_separator()
    file_menu.add_command(label="Settings", accelerator="Ctrl+,",
                          command=lambda: show("settings"))
    file_menu.add_separator()
    file_menu.add_command(label="Quit", accelerator="Ctrl+Q", command=lambda: on_close())
    view_menu = tk.Menu(menubar, **menu_style)
    for name in size_names.values():
        view_menu.add_radiobutton(label=f"{name} text", variable=size_var, value=name,
                                  command=lambda n=name: set_view(text_size=n.lower()))
    view_menu.add_separator()
    view_menu.add_checkbutton(label="Reduce motion", variable=motion_var,
                              command=lambda: set_view(reduced_motion=motion_var.get()))
    view_menu.add_checkbutton(label="Remember window size", variable=remember_var,
                              command=lambda: set_view(remember_size=remember_var.get()))
    help_menu = tk.Menu(menubar, **menu_style)
    help_menu.add_command(label="Keys", accelerator="F1", command=lambda: show_text(
        "Keys", key_help_text(os.environ.get("XDG_CURRENT_DESKTOP", ""))))
    help_menu.add_command(label="About gitfurl", command=lambda: show_text(
        "About gitfurl", about_text(__version__)))
    for title, sub in (("File", file_menu), ("View", view_menu), ("Help", help_menu)):
        menubar.add_cascade(label=title, menu=sub)
    root.configure(menu=menubar)
    for seq, fn in (("<Control-o>", choose_installer), ("<Control-n>", lambda: new_prefix()),
                    ("<Control-comma>", lambda: show("settings")),
                    ("<Control-q>", lambda: on_close()),
                    ("<Control-equal>", lambda: text_size_step(1)),
                    ("<Control-plus>", lambda: text_size_step(1)),
                    ("<Control-minus>", lambda: text_size_step(-1)),
                    ("<Control-0>", lambda: set_view(text_size="normal")),
                    ("<F1>", lambda: help_menu.invoke(0))):
        def shortcut(event, f=fn):
            if event.widget.winfo_toplevel() is root:
                f()
                return "break"
            return None

        root.bind_all(seq, shortcut)

    def selected_prefix() -> str:
        return prefix_var.get().strip()

    def selected_prefix_path() -> Path:
        return prefixes_root() / selected_prefix()

    def proton_dir():
        return proton_var.get().strip() or None

    def current_route():
        """(detection, RouteChoice or None, error) for the chosen installer and switches.
        Reads headers and archive indexes; cached until the file or a switch changes."""
        text = installer_var.get().strip()
        if installer_problem(text) is not None:
            return None, None, None
        installer = validate_installer(text)
        try:
            st = installer.stat()
        except OSError:
            return None, None, None
        options = tuple(window_setup_options(portable_var.get(), unattended_var.get(),
                                             runtime_var.get(), changes_var.get()))
        key = (str(installer), st.st_mtime_ns, st.st_size, selected_prefix(), setup_var.get(),
               options, link_var.get(), bad_index_crc_var.get(), keep_bad_crc_var.get())
        if route_cache.get("key") != key:
            route_cache.clear()  # a failed choice must not leave the old value under a new key
            value = window_route(installer, selected_prefix(), setup_instead=setup_var.get(),
                                 setup_options=options, link_names=link_var.get(),
                                 accept_bad_index_crc=bad_index_crc_var.get(),
                                 keep_bad_file_crc=keep_bad_crc_var.get())
            route_cache["key"], route_cache["value"] = key, value
        return route_cache["value"]

    def route_text_now():
        """The route line for the approval: the route Run takes, from current_route()."""
        det, choice, error = current_route()
        if det is None:
            return ""
        if choice is None:
            return describe_detection(det) + f"\nroute: not chosen ({error})."
        return window_words(describe_detection(det, choice))

    def with_dest(choice):
        """The route choice with the Install folder row's folder (native route only). Cheap: the
        archives' indexes are not read again. Raises extract.DestinationRefused."""
        if choice is None or choice.route != "native" or choice.extract is None:
            return choice
        text = dest_var.get()
        if text.strip() == default_destination(selected_prefix()):
            return choice
        return replace(choice, extract=choice.extract.with_destination(text))

    def native_choice():
        _det, choice, _err = current_route()
        return with_dest(choice) if choice is not None and choice.route == "native" else None

    def refresh_plan(*_):
        now = installer_var.get()
        if crc_switches_reset(crc_for["installer"], now):  # another installer: back to off
            bad_index_crc_var.set(False)
            keep_bad_crc_var.set(False)
        crc_for["installer"] = now
        if crc_switches_reset(setup_for["installer"], now):  # the choices buttons' Setup route
            setup_for["installer"] = None
            setup_var.set(False)
        name = selected_prefix()
        if dest_for["key"] != (now.strip(), name):  # another installer or prefix: the default
            dest_for["key"] = (now.strip(), name)
            dest_for["quiet"] = True
            try:
                dest_var.set(default_destination(name) if name else "")
            finally:
                dest_for["quiet"] = False
        title_var.set(name or "No prefix")
        try:
            path = prefixes_root() / validate_prefix_name(name)
            exists, prefix_error = path.is_dir(), None
            if exists and incomplete_marker(path) is not None:
                prefix_error = ("Prefix was not completely created (its creation stopped, "
                                "timed out or failed): use a new name, or delete the folder")
            sub_var.set(f"{short_path(path)}   "
                        f"{'incomplete' if prefix_error else 'ready' if exists else 'not created yet'}")
        except ValueError as exc:
            exists, prefix_error = False, ("Choose or create a prefix." if not name.strip()
                                           else str(exc))
            sub_var.set("invalid name")
        runtime = runtime_var.get()
        tool = wine_path["umu"] if runtime == "proton" else wine_path["value"]
        native, preview_error = None, None
        try:
            native = native_choice() if prefix_error is None else None
            choices_panel.update(installer_var.get().strip(), window_mode(
                native is not None, entries_var.get(), unattended_var.get()))
            if native is not None:
                plan, stops, mem_lines = native_plan_for(
                    validate_installer(installer_var.get().strip()), native,
                    create_ok=create_var.get(), memory_on=memory_var.get(),
                    wine=wine_path["value"], setup_entries=entries_var.get(),
                    choices=choices_panel.picked())
        except Exception as exc:  # noqa: BLE001 - shown in the checklist; nothing runs
            native, preview_error = None, f"The plan could not be made: {exc}"
        if preview_error is not None:
            preview = preview_error
            rows = plan_checklist(installer_problem(installer_var.get()), prefix_error, exists,
                                  create_var.get(), runtime, bool(tool), preview_error,
                                  as_root=running_as_root())
        elif native is not None:
            preview = "\n".join([window_words(ln) for ln in plan.describe()] + mem_lines)
            plan_stops = [s for s in stops if s.kind not in ("no_prefix", "no_wine")]
            needs_wine = not exists and create_var.get()
            rows = plan_checklist(installer_problem(installer_var.get()), prefix_error, exists,
                                  create_var.get(), "wine", bool(wine_path["value"]),
                                  native_stop_text(plan_stops[0]) if plan_stops else None,
                                  None, runtime_needed=needs_wine, as_root=running_as_root())
            dest = native.extract.dest
            finished_here = (not busy["on"] and done["dest"] == str(dest)
                             and os.path.lexists(dest))
            if finished_here:
                rows = done_rows(rows, dest)
        else:
            text, err = describe_plan(installer_var.get(), name, runtime, proton_dir(),
                                      portable_var.get(), scan_var.get(), memory_var.get(),
                                      unattended_var.get(), wine_addons=addons_var.get(),
                                      link_names=link_var.get(),
                                      choices=choices_panel.picked(), dest=dest_var.get())
            preview = text or (err or "")
            rows = plan_checklist(installer_problem(installer_var.get()), prefix_error, exists,
                                  create_var.get(), runtime, bool(tool), err,
                                  memory_limit_problem(memory_var.get()), as_root=running_as_root())
        if not (native is not None and preview_error is None):
            finished_here = False
        try:
            _d, routed, _e = current_route() if prefix_error is None else (None, None, None)
        except Exception:  # noqa: BLE001 - only the Install folder row's note depends on it
            routed = None
        needs_wine = routed is not None and (
            (routed.route == "native" and not exists and create_var.get())
            or (routed.route == "wine" and runtime == "wine")
        )
        set_banners(needed=routed is None or needs_wine)
        if needs_wine and preview_error is None:
            packages = dependency_previews(report_cache["tools"], only={"wine"})
            if packages:
                preview += f"\n\nPreview the Wine package\n  {packages[0][1]}"
        set_text(plan_box, preview)
        refresh_dest(routed is None or routed.route == "native",
                     prefix_error is None and exists)
        for key, (frame, mark, msg) in check_rows.items():
            hit = next((r for r in rows if r[0] == key), None)
            if hit is None:
                frame.pack_forget()
                continue
            _k, ok, line = hit
            mark.configure(text="\u2713" if ok else "\u2717",
                           fg=theme.PAPER_OK if ok else theme.PAPER_ERROR)
            msg.configure(text=line, fg=theme.PAPER_TEXT if ok else theme.PAPER_ERROR)
            if not frame.winfo_manager():
                frame.pack(fill="x", pady=2)
        reason = run_reason(rows, busy["on"])
        c_reason = create_reason(prefix_error, exists, busy["on"], running_as_root())
        reason_label.configure(fg=w.MUTED if finished_here else w.AMBER)
        if busy["on"]:
            reason_var.set(run_state_text(run["kind"], run["stopping"]) + ".")
        elif finished_here:
            reason = DONE_REASON  # Run stays off; Create keeps its own state (the prefix exists)
            reason_var.set(DONE_REASON)
        else:
            reason_var.set("\n".join(r for r in (reason, c_reason) if r))
        run_btn.state(["disabled"] if reason else ["!disabled"])
        create_btn.state(["disabled"] if c_reason else ["!disabled"])
        timeline_preview()

    def start_busy(message, kind):
        busy["on"] = True
        show_what(None)
        run["kind"], run["stopping"] = kind, False
        if kind in ("native", "install", "prefix"):
            build_progress.set("working")
            if kind == "native":
                if not bar.winfo_manager():
                    bar.pack(fill="x", before=progress_label)
            else:
                bar.pack_forget()
        status_var.set(message)
        run["message"] = message
        create_btn.state(["disabled"])
        run_btn.state(["disabled"])
        new_btn.state(["disabled"])
        refresh_plan()
        refresh_footer()

    def end_busy():
        busy["on"] = False
        run["kind"], run["stopping"] = None, False
        new_btn.state(["!disabled"])
        refresh_plan()
        refresh_footer()

    def new_prefix():
        if busy["on"]:
            return
        name = simpledialog.askstring("New prefix", "Name for the new prefix:", parent=root)
        if not name:
            return
        try:
            validate_prefix_name(name.strip())
        except ValueError as exc:
            messagebox.showerror("Prefix name", str(exc))
            return
        extra_names.append(name.strip())
        open_prefix(name.strip())

    def delete_clicked(name):
        """Delete a prefix gitfurl made: plan, approval (Cancel is the default), then the
        deletion on a thread; the library is refreshed and says what was removed."""
        from gitfurl.prefix_delete import DeleteRefused, plan_delete_prefix, window_text

        if busy["on"]:
            messagebox.showerror("Delete prefix", "Something is running in this window. Wait "
                                 "until it ends. Nothing was deleted.")
            return
        if running_as_root():
            messagebox.showerror("Not as root", f"{ROOT_MESSAGE} Nothing was deleted.")
            return
        if games_blocked("Nothing was deleted."):
            return
        try:
            plan = plan_delete_prefix(name)
        except DeleteRefused as exc:
            messagebox.showerror("Cannot delete this prefix", f"{exc}.\n\nNothing was deleted.")
            return
        if not messagebox.askokcancel("Delete prefix?", window_text(plan), icon="warning",
                                      default="cancel"):
            return
        from gitfurl.prefix_delete import perform_delete_prefix

        delete_results: queue.Queue = queue.Queue()
        start_busy(f"Deleting the prefix {name}...", "delete")
        lib_status_var.set(f"Deleting the prefix {name}...")
        lib_status.configure(fg=w.CYAN)
        run_in_thread(lambda: perform_delete_prefix(plan, how="window"), delete_results)

        def wait():
            try:
                state, value = delete_results.get_nowait()
            except queue.Empty:
                root.after(200, wait)
                return
            end_busy()
            if state == "error":
                text = (f"Not deleted: {value}. Nothing was deleted."
                        if isinstance(value, DeleteRefused) else f"Failed: {value}")
                ok = False
            else:
                text, ok = delete_result_text(plan, value), value.folder_gone and not value.left
            if name in extra_names and not (prefixes_root() / name).is_dir():
                extra_names.remove(name)
            lib_status_var.set(text)
            lib_status.configure(fg=w.CYAN if ok else w.AMBER)
            status_var.set(text)
            status_label.configure(fg=theme.paper_ink(w.CYAN if ok else w.AMBER))
            refresh_list()

        root.after(200, wait)

    banner_state = {"missing": False, "needed": True}

    def set_banners(wine_missing: bool | None = None, needed: bool | None = None):
        """The Wine-missing banner: shown when Wine is missing and the current route needs it
        (or the route is not known yet). Each argument left as None keeps its last value."""
        if wine_missing is not None:
            banner_state["missing"] = wine_missing
        if needed is not None:
            banner_state["needed"] = needed
        show = banner_state["missing"] and banner_state["needed"]
        for slot, card in banners:
            if show and card.winfo_manager():
                continue
            if show:
                card.pack(fill="x", pady=card.pady)
            else:
                card.pack_forget()
                slot.configure(height=1)  # an emptied frame would otherwise keep its old size

    def refresh_env():
        report = run_doctor()
        report_cache["tools"] = report
        wine_path["value"] = shutil.which("wine")
        wine_path["umu"] = shutil.which("umu-run")
        wine_path["version"] = report["wine"].version if not report["wine"].problem else None
        wr, br = report["wine"], report["bwrap"]
        set_banners(bool(wr.problem))
        for child in env_rows.winfo_children():
            child.destroy()
        for _i, (n, t) in enumerate((("Wine", wr), ("Bubblewrap", br), ("umu-run (optional)", report["umu"]))):
            r = tk.Frame(env_rows, bg=w.PANEL)
            r.pack(fill="x", pady=3)
            label(r, n, T["body"], False, FG, w.PANEL).pack(side="left")
            label(r, t.version if not t.problem else f"unavailable ({t.problem})", T["body"],
                  False, w.CYAN if not t.problem else w.RED, w.PANEL).pack(side="right")
        r = tk.Frame(env_rows, bg=w.PANEL)
        r.pack(fill="x", pady=3)
        label(r, "Platform", T["body"], False, FG, w.PANEL).pack(side="left")
        label(r, report["platform"], T["body"], False, w.MUTED, w.PANEL).pack(side="right")
        previews = dependency_previews(report)
        if previews:
            lines = ["Package previews (commands for your terminal):"]
            lines.extend(f"{purpose}:\n  {command}" for purpose, command in previews)
            hint_row = tk.Frame(env_rows, bg=w.PANEL)
            hint_row.pack(fill="x", pady=(8, 0))
            hints = label(
                hint_row, "\n".join(lines),
                T["body"], False, w.MUTED, w.PANEL, justify="left",
            )
            hints.pack(fill="x")
            autowrap(hints, hint_row)
        report_cache["text"] = describe_environment(report)
        refresh_scan()
        refresh_plan()
        refresh_footer()

    def games_blocked(nothing: str) -> bool:
        """Show why the chosen games folder stops this action; True when it does."""
        stop = gamesfolder.blocked()
        if stop:
            messagebox.showerror("Games folder", f"{stop}\n\n{nothing}")
        return bool(stop)

    def create_clicked():
        if busy["on"]:
            return
        if running_as_root():
            messagebox.showerror("Not as root", f"{ROOT_MESSAGE} Nothing was changed.")
            return
        if games_blocked("Nothing was changed."):
            return
        name = selected_prefix()
        try:
            validate_prefix_name(name)
        except ValueError as exc:
            messagebox.showerror("Prefix name", str(exc))
            return
        tool = wine_path["umu"] if runtime_var.get() == "proton" else wine_path["value"]
        if not tool:
            messagebox.showerror("Runtime not found",
                                 f"{'umu-run' if runtime_var.get() == 'proton' else 'Wine'} is not on "
                                 "PATH. Nothing was changed.")
            return
        try:
            extra_env = runtime_env(runtime_var.get(), proton_dir())
        except ValueError as exc:
            messagebox.showerror("Proton", str(exc))
            return
        extra_env = {**extra_env, **wineboot_env(runtime_var.get(), addons_var.get())}
        plan = plan_create(name, tool, extra_env=extra_env)
        boot = boot_line(runtime_var.get(), addons_var.get())
        if not messagebox.askyesno(
            "Create prefix?",
            f"Create a new dedicated prefix at:\n{plan['path']}\n"
            + "".join(f"{ln}\n" for ln in plan_lines(plan["path"]))
            + "\nCommand: "
            f"{' '.join(plan['argv'])}\nRuntime: {runtime_var.get()}\n\n"
            + (f"{boot}\n\n" if boot else "") + f"{MENU_LINE}.\n\n"
            "Your ~/.wine is not used or changed."
            + (RUNTIME_DOWNLOAD_NOTE if runtime_var.get() == "proton" else ""),
            default="no",
        ):
            return
        from gitfurl.route import NativeControl

        control = NativeControl()  # a flag: wineboot's own loop checks it (run_in_group)
        pending["control"], pending["portable"] = control, False
        pending["proton"] = runtime_var.get() == "proton"
        start_busy("Creating prefix (this can take a minute)...", "prefix")
        stop_btn.state(["!disabled"])
        stop_btn.pack(side="left", padx=(0, SP["md"]))
        run_in_thread(lambda: create_prefix(name, tool, extra_env=extra_env,
                                            should_stop=lambda: control.cancelled), results)
        poll("prefix")

    def run_clicked():
        if busy["on"]:
            return
        if running_as_root():
            messagebox.showerror("Not as root", f"{ROOT_MESSAGE} Nothing was run.")
            return
        if games_blocked("Nothing was run."):
            return
        route_cache.clear()  # Run decides from the files as they are now, not from the preview
        try:
            native = native_choice()
        except Exception as exc:  # noqa: BLE001 - shown, nothing started
            messagebox.showerror("Cannot run", f"{exc}. Nothing was run.")
            return
        if native is not None:
            run_native_clicked(native)
            return
        proton = runtime_var.get() == "proton"
        from datetime import datetime

        now = datetime.now()  # one time stamp: the approved text names the same Inno log
        picked = choices_panel.picked()
        text, err = describe_plan(installer_var.get(), selected_prefix(), runtime_var.get(),
                                  proton_dir(), portable_var.get(), scan_var.get(),
                                  memory_var.get(), unattended_var.get(), now,
                                  wine_addons=addons_var.get(), link_names=link_var.get(),
                                  choices=picked, dest=dest_var.get())
        err = err or memory_limit_problem(memory_var.get())
        if err:
            messagebox.showerror("Cannot run", err)
            return
        tool = wine_path["umu"] if proton else wine_path["value"]
        if not tool:
            messagebox.showerror("Runtime not found", f"{'umu-run' if proton else 'Wine'} is not on "
                                 "PATH. Nothing was run.")
            return
        try:
            scan_plan = scanmod.build_scan_plan(validate_installer(installer_var.get().strip()),
                                                scanmod.find_clamscan()) \
                if scan_var.get() else None
        except ValueError as exc:
            messagebox.showerror("Cannot scan", f"{exc}. Nothing was run.")
            return
        try:  # the same folder and switches as in the approved text
            unattended_plan, wizard, _picked = setup_plans_for(
                validate_installer(installer_var.get().strip()), selected_prefix(),
                unattended_var.get(), now, picked, dest_var.get())
        except ValueError as exc:
            messagebox.showerror("Cannot run", f"{exc}. Nothing was run.")
            return
        plan = build_plan(validate_installer(installer_var.get().strip()), selected_prefix(),
                          runtime=runtime_var.get(), proton_path=proton_dir(),
                          portable=portable_var.get(), scan=scan_plan,
                          memory_limit=memory_var.get(), unattended=unattended_plan,
                          wizard_folder=wizard, wine_addons=addons_var.get())
        try:  # the same staging folder as in the approved text (same time stamp)
            staging, _lines, links = window_links(
                validate_installer(installer_var.get().strip()), selected_prefix(),
                link_var.get(), portable_var.get(), now)
        except ValueError as exc:
            messagebox.showerror("Cannot run", f"{exc}. Nothing was run.")
            return
        if staging is not None:
            plan = staged_plan(plan, staging)
        missing = not plan.prefix.is_dir()
        if missing and not create_var.get():
            messagebox.showerror("Prefix missing", f"{plan.prefix} does not exist. Create it first, "
                                 "or turn on 'Create the prefix if it does not exist'.")
            return
        try:
            clean = plan_cleanup(validate_installer(installer_var.get().strip()), cleanup_var.get(),
                                 [plan.prefix, *protected_roots(), logs_root()])
        except ValueError as exc:
            messagebox.showerror("Cleanup not allowed", str(exc))
            return
        extra = f"\n\nThe prefix does not exist yet and will be created first:\n{plan.prefix}" \
            if missing else ""
        extra += "".join(f"\n{ln}" for ln in plan_lines(plan.prefix))
        if cleanup_var.get() != "none":
            extra += "\n\nIf the installer exits with status 0, " + clean.describe()
        extra += "\n\n" + route_text_now()
        from gitfurl.route import setup_unpacked

        checked = validate_installer(installer_var.get().strip())
        extra += "\n\nChecks before the run (read-only, advisory):\n" + measure(
            checked, plan.prefix, unpacked=setup_unpacked(checked, detect(checked),
                                                          links)).describe()
        if proton:
            extra += RUNTIME_DOWNLOAD_NOTE
        extra += "\n\n" + STALL_PLAN_LINE
        if plan.unattended is not None:
            extra += "\n\n" + PROMPT_PLAN_LINE
        if changes_var.get():
            extra += "\n\nWhat the installer changed will be listed afterwards."
            if plan.portable:
                extra += " (checked places only)"
        if find_var.get():
            extra += "\n\nA guess at the installed program will be shown afterwards."
        if scan_plan is not None:  # a bounded version probe for the database date, as doctor
            extra += "\n\n" + "\n".join(scanmod.describe_database(
                scanmod.database_info(scan_plan.clamscan)))
            extra += ("\n\nThe ClamAV scan runs first, after you approve. A match stops the run "
                      "(you are then asked a second time whether to run it anyway); a scan error "
                      "always stops it and is never overridden, also when a signature matched "
                      "in a scan that had an error.")
        summary = approval.wine_summary(
            Path(installer_var.get().strip()).name, runtime_var.get(), selected_prefix(), missing,
            plan.unattended is not None, scan_plan is not None, cleanup_var.get() != "none")
        if not ask_approval(root, "Run this installer?", summary, f"{text}{extra}\n\n{WARNING}",
                            "Run installer"):
            return
        pending["cleanup"] = clean
        cleanup_var.set("none")  # one run at a time; choose again for the next
        if plan.unattended is not None:
            message = ("Preparing the prefix, then running the installer without its windows."
                       if missing else "Installer running without its windows.")
        else:
            message = ("Preparing the prefix, then running the installer. Close its window when done."
                       if missing else "Installer running. Close its window when it is done.")
        start_busy(message, "install")
        create, track = create_var.get(), changes_var.get() or find_var.get()
        ctx = {"prefix": selected_prefix_path(), "changes": changes_var.get(), "find": find_var.get(),
               "portable": plan.portable, "staging": staging,
               "target": plan.unattended.target if plan.unattended is not None else None}
        bar.set(0)
        progress_var.set("Waiting for the installer to start reading its files...")
        control = RunControl()
        pending["control"], pending["proton"] = control, proton
        pending["portable"] = plan.portable
        options = RunOptions(on_progress=ui_updates.put, progress_interval=3.0,
                             detailed_log=detail_var.get(), control=control,
                             on_note=note_received, stall_after_s=WINDOW_STALL_S,
                             on_prompt=TkPromptBridge(ui_updates.put),
                             choices_line=picked.record() if picked and picked.applied else None)
        if scan_plan is not None:
            status_var.set("Scanning the installer with ClamAV first...")
        options = replace(options, timeline=timeline_begin(plan.prefix, not missing, create))
        launch(plan, tool, create, track, options, ctx)

    def run_native_clicked(choice):
        """The native route: Setup is not run; gitfurl unpacks the archives itself after one
        approval of the whole plan (scan, prefix creation, unpack, listings, cleanup)."""
        installer = validate_installer(installer_var.get().strip())
        det, _c, _e = current_route()
        xplan = choice.extract
        try:
            scan_plan = scanmod.build_scan_plan(installer, scanmod.find_clamscan()) \
                if scan_var.get() else None
            clean = plan_cleanup(installer, cleanup_var.get(),
                                 [xplan.prefix, xplan.dest, *protected_roots(), logs_root()])
        except ValueError as exc:
            messagebox.showerror("Cannot run", f"{exc}. Nothing was run.")
            return
        db = scanmod.database_info(scan_plan.clamscan) if scan_plan is not None else None
        plan, stops, mem_lines = native_plan_for(
            installer, choice, create_ok=create_var.get(), memory_on=memory_var.get(),
            wine=wine_path["value"], scan_plan=scan_plan, db_info=db,
            cleanup_text=clean.describe() if cleanup_var.get() != "none" else None,
            setup_entries=entries_var.get(), choices=choices_panel.picked())
        if stops:
            messagebox.showerror("Cannot run", "\n\n".join(native_stop_text(s) for s in stops)
                                 + "\n\nNothing was run, created or written.")
            return
        text = native_plan_text(plan, det, memory_lines=mem_lines,
                                preflight=measure(installer, xplan.prefix).describe(),
                                wine_addons=addons_var.get())
        summary = approval.native_summary(installer.name, xplan.target, xplan.prefix_name,
                                          plan.create_prefix, scan_plan is not None,
                                          cleanup_var.get() != "none")
        if not ask_approval(root, "Unpack this installer?", summary, text, "Unpack"):
            return
        pending["cleanup"] = clean
        cleanup_var.set("none")  # one run at a time; choose again for the next
        start_busy("Creating the prefix, then unpacking (Setup is not run)..."
                   if plan.create_prefix else "Unpacking (Setup is not run)...", "native")
        bar.set(0)
        progress_var.set("Waiting for the first files to be written...")
        if scan_plan is not None:
            status_var.set("Scanning the installer with ClamAV first...")
        timeline_begin(xplan.prefix, xplan.prefix.is_dir(), plan.create_prefix, xplan.target)
        launch_native(plan, scan_plan, None, False, memory_var.get(), detail_var.get())

    def launch_native(plan, scan_plan, scan_result, allow_hit, memory_on, detail):
        """Start the approved native run in a thread (scan, prefix creation, unpack)."""
        from gitfurl.route import NativeControl, perform_native

        control = NativeControl()
        pending["control"], pending["proton"], pending["portable"] = control, False, False
        pending["native"] = (plan, scan_plan, memory_on, detail)  # as approved
        pending["notes"] = []
        stop_btn.state(["!disabled"])
        stop_btn.pack(side="left", padx=(0, SP["md"]))
        record = activity.Activity()
        live["text"] = lambda: activity.panel_text(record.snapshot())
        run_in_thread(lambda: perform_native(
            plan, control, memory_limit=memory_on, scan_plan=scan_plan,
            scan_result=scan_result, allow_scan_hit=allow_hit,
            on_progress=lambda d, t, e: ui_updates.put(NativeSample(d, t, e)),
            on_note=note_received, detailed_log=detail, timeline=tl_state["tl"],
            activity=record), results)
        poll("native")

    def native_hit_override(blocked) -> bool:
        """After a ClamAV match on the native route: a second confirmation (default No)."""
        plan, scan_plan, memory_on, detail = pending["native"]
        if not messagebox.askyesno(
                "Unpack it anyway?", f"{blocked}\n\nThis is a second confirmation. Unpack the "
                "installer even though ClamAV matched a signature?", icon="warning",
                default="no"):
            return False
        start_busy("Unpacking (ClamAV match overridden; Setup is not run)...", "native")
        launch_native(plan, scan_plan, blocked.result, True, memory_on, detail)
        return True

    def native_finished(state, value, control):
        if state == "error" and isinstance(value, scanmod.ScanBlocked):
            return False  # handled with the Wine route's scan branch
        if state == "error":
            build_progress.set("failed")
            status_var.set(f"Failed: {value}")
            status_label.configure(fg=theme.paper_ink(w.RED))
            pending["cleanup"] = None
            return True
        cleanup_line = None
        clean = pending["cleanup"]
        stopped = control is not None and control.cancelled
        if clean is not None and clean.mode != "none":
            if native_cleanup_allowed(value, stopped):
                deleted, problems = perform_cleanup(clean, 0)
                cleanup_line = f"Cleanup: deleted {deleted} file(s)" + (
                    f", {len(problems)} problem(s)" if problems else "")
            else:
                cleanup_line = ("Cleanup skipped: you pressed Stop." if stopped
                                else "skipped")
        pending["cleanup"] = None
        if value.result is not None and value.result.status == 0:
            bar.set(100)
            done["dest"] = str(value.result.result.dest)
            if stopped:
                pending.setdefault("notes", []).append(
                    "Stop came after the unpack had finished; the files are complete.")
        text, colour = native_end_text(value, cleanup_line, pending.get("notes") or [])
        build_progress.set("complete" if colour == "ok" else
                           "attention" if colour == "warn" else "failed")
        status_var.set(text)
        status_label.configure(fg={"ok": theme.PAPER_OK, "warn": theme.PAPER_WARNING}.get(
            colour, theme.PAPER_ERROR))
        xplan = pending["native"][0].extract
        res = value.result
        show_what(whatmod.native(
            res.status if res is not None else value.status,
            res.result if res is not None else None, xplan.target, xplan.prefix_name,
            run_entries(), window_words(value.message or "")))
        refresh_list()
        refresh_plan()  # the checklist now shows the unpack as done, not as a problem
        return True

    def run_entries():
        tl = tl_state["tl"]
        return tl.entries() if tl is not None else []

    def wine_summary(value, ctx, cancelled=False):
        prefix = Path(ctx["prefix"]) if ctx else selected_prefix_path()
        unattended = getattr(value, "unattended", None)
        folder = (unattended.folder if unattended is not None and unattended.folder_exists
                  else prefix / "drive_c")
        return whatmod.wine(value, prefix.name, cancelled, ctx.get("target") if ctx else None,
                            folder, getattr(value, "changes", None), run_entries())

    def note_received(message):
        """A run note (scan result, memory limit change, stall advisory): shown on the
        progress line now and kept for the end text."""
        pending["notes"].append(message)
        ui_updates.put(message)

    def launch(plan, tool, create, track, options, ctx):
        """Start the approved run in a thread (the scan, if any, runs first inside it)."""
        pending["rerun"] = (plan, tool, create, track, options, ctx)
        pending["notes"] = []
        live["text"] = None
        activity_var.set("Waiting for the first look at the run's processes...")
        stop_btn.state(["!disabled"])  # a Stop from an earlier run must not leave it disabled
        stop_btn.pack(side="left", padx=(0, SP["md"]))
        staging = ctx.get("staging")

        def staging_line(line):  # removal of the staging folder: kept for the end text
            if options.control is not None:
                options.control.notes.append(line)
            note_received(line)

        run_in_thread(lambda: run_staged(staging, lambda: run_tracked(
            plan, tool, create, track, options=options), on_line=staging_line), results)
        poll("install", ctx)

    def scan_hit_override(blocked) -> bool:
        """After a ClamAV match: a second, explicit confirmation (default No). True = run."""
        plan, tool, create, track, options, ctx = pending["rerun"]
        if not messagebox.askyesno(
                "Run it anyway?", f"{blocked}\n\nThis is a second confirmation. Run the "
                "installer even though ClamAV matched a signature?", icon="warning",
                default="no"):
            return False
        control = RunControl()
        pending["control"] = control
        start_busy("Installer running (ClamAV match overridden). Close its window when it is "
                   "done.", "install")
        launch(plan, tool, create, track,
               replace(options, control=control, scan_result=blocked.result,
                       allow_scan_hit=True), ctx)
        return True

    def stop_clicked():
        control = pending["control"]
        if not stop_applies(pending, control):
            return
        if run["kind"] == "prefix":
            if not messagebox.askyesno(
                    "Stop creating the prefix?",
                    f"{PREFIX_STOP_TEXT_PROTON if pending['proton'] else PREFIX_STOP_TEXT}"
                    "\n\nStop it?",
                    icon="warning", default="no"):
                return
            if not stop_applies(pending, control):  # wineboot ended while the dialog was open
                return
            stop_btn.state(["disabled"])
            run["stopping"] = True
            status_var.set("Stopping the prefix creation...")
            refresh_plan()
            refresh_footer()
            control.request_stop()  # sets the flag; wineboot's loop ends its group
            return
        if run["kind"] == "native":
            if not messagebox.askyesno(
                    "Stop the unpack?", f"{NATIVE_STOP_LINE}\n\nThe run is reported as "
                    "stopped and the log is kept.\n\nStop it?", icon="warning", default="no"):
                return
            if not stop_applies(pending, control):
                return
            stop_btn.state(["disabled"])
            run["stopping"] = True
            status_var.set("Stopping...")
            refresh_plan()
            refresh_footer()
            timeline_note_stop()
            threading.Thread(target=control.request_stop, daemon=True).start()
            return
        server = ("\n\nThis was a portable run: the sandbox ends with the run's process group, "
                  "so wineserver -k is not run." if pending.get("portable") else
                  "" if pending["proton"] else
                  "\n\nThen this prefix's Wine server is asked to exit (wineserver -k). That also "
                  "ends anything you started by hand in this same prefix.")
        if not messagebox.askyesno(
                "Stop the installer?",
                "Stop sends a polite stop to the installer gitfurl started and the programs it "
                "started in its own group, waits 10 seconds, then forces whatever is left." + server
                + "\n\nNothing is deleted. Partly installed files and registry changes can remain "
                "in the prefix, and files may have been written elsewhere. A program that moved "
                "itself out of the run's group, or (for Proton) the runtime's own container, may keep "
                "running; this is not guaranteed to end everything. The run is reported as "
                "cancelled and the log is kept.\n\nStop it?", icon="warning", default="no"):
            return
        if not stop_applies(pending, control):  # the run ended while the dialog was open
            return
        stop_btn.state(["disabled"])
        run["stopping"] = True
        status_var.set("Stopping the installer...")
        refresh_plan()
        refresh_footer()
        timeline_note_stop()
        threading.Thread(target=control.request_stop, daemon=True).start()

    def show_report(title, body):
        win = tk.Toplevel(root)
        win.title(title)
        win.configure(bg=w.BG)
        box = text_box(win, 24)
        box.pack(fill="both", expand=True, padx=12, pady=12)
        set_text(box, body)

    def poll(kind, ctx=None):
        timeline_tick()
        try:
            while True:  # keep only the newest progress sample
                smp = ui_updates.get_nowait()
                if isinstance(smp, PromptRequest):  # Setup's own message box: ask the user
                    progress_var.set(f"Setup asks: {smp.prompt.one_line}")
                    prompt_dialog(root, smp.prompt, smp.reply.put, F(T["body"]))
                    continue
                if isinstance(smp, str):  # a note (memory limit change, stall advisory)
                    progress_var.set(smp)
                    if keeps_note(smp) and busy["on"] and not run["stopping"]:
                        status_var.set(f"{run.get('message', '')}\n{smp}".strip())
                        status_label.configure(fg=theme.paper_ink(w.AMBER))
                    continue
                if isinstance(smp, NativeSample):
                    bar.set(smp.percent if smp.total else 0)
                    build_progress.set("measured", smp.done, smp.total)
                    progress_var.set(smp.line())
                else:  # Setup payload read is not the installer completion percentage.
                    progress_var.set(smp.line() + "\nPayload reading is not installation progress.")
                    live["text"] = lambda smp=smp: activity.wine_panel_text(smp)
        except queue.Empty:
            pass
        except Exception:  # noqa: BLE001 - a bad sample must not stop polling or leave the app busy
            progress_var.set("Progress is unavailable for this run.")
        try:
            state, value = results.get_nowait()
        except queue.Empty:
            root.after(300, poll, kind, ctx)
            return
        progress_var.set(RUN_ENDED)  # not the last sample's percentage and ETA
        activity_tick(last=True)  # the run's last state stays on screen
        root.after_idle(timeline_finish)  # after the result below has set the headline
        end_busy()
        build_progress.set("attention" if state == "ok" else "failed")
        stop_btn.pack_forget()
        stop_btn.state(["!disabled"])
        control = pending["control"]
        pending["control"] = None
        if kind == "native" and native_finished(state, value, control):
            return
        if state == "ok" and kind == "install" and control is not None and control.cancelled:
            log = value[1]
            notes = "".join(f"\nNote: {n}" for n in control.notes)
            facts = describe_result(value)
            status_var.set(f"Cancelled. {CANCEL_REMAINS}{notes}\n"
                           f"{facts + chr(10) if facts else ''}Cleanup skipped. "
                           f"Local log: {log} (may contain your user name and paths)")
            status_label.configure(fg=theme.paper_ink(w.AMBER))
            show_what(wine_summary(value, ctx, cancelled=True))
            pending["cleanup"] = None
            return
        if state == "error" and isinstance(value, scanmod.ScanBlocked):
            build_progress.set("attention")
            status_var.set(f"Not run. {value}")
            status_label.configure(fg=theme.paper_ink(w.AMBER))
            hit = value.result is not None and value.result.status == scanmod.HIT
            override = native_hit_override if kind == "native" else scan_hit_override
            if hit and not (control is not None and control.cancelled) and override(value):
                return
            pending["cleanup"] = None
            return
        if state == "error" and kind == "prefix" and isinstance(value, PrefixStopped):
            build_progress.set("attention")
            status_var.set(f"Stopped: {value}")
            status_label.configure(fg=theme.paper_ink(w.AMBER))
            refresh_list()
            return
        if state == "error":
            status_var.set(f"Failed: {value}")
            status_label.configure(fg=theme.paper_ink(w.RED))
        elif kind == "prefix":
            build_progress.set("complete" if value == 0 else "failed")
            status_var.set(f"The prefix tool exited with status {value}."
                           + ("" if value == 0 else " Check that Wine works; run doctor."))
            status_label.configure(fg=theme.paper_ink(w.CYAN if value == 0 else w.RED))
            refresh_list()
        else:
            status, log, changes = value
            build_progress.set("complete" if status == 0 else "failed")
            if status == 0:
                bar.set(100)
            note = "" if status == 0 else " (a non-zero status does not say why; read the log)"
            extra = ""
            clean = pending["cleanup"]
            if clean is not None and clean.mode != "none":
                if status == 0:
                    deleted, problems = perform_cleanup(clean, status)
                    extra = f"\nCleanup: deleted {deleted} file(s)" + (
                        f", {len(problems)} problem(s)" if problems else "")
                else:
                    extra = "\nCleanup skipped: the installer did not exit with status 0."
            facts = describe_result(value)
            extra += f"\n{facts}" if facts else ""
            notes = pending.get("notes") or []
            if len(notes) > 5:  # the first (the scan result, if any) and the latest four
                notes = [notes[0], "...", *notes[-4:]]
            extra += "".join(f"\n{n}" for n in notes)
            status_var.set(f"Installer exited with status {status}{note}{extra}\n"
                           f"Local log: {log} (may contain your user name and paths)")
            status_label.configure(fg=theme.paper_ink(w.CYAN if status == 0 else w.AMBER))
            show_what(wine_summary(value, ctx))
            if changes is not None:
                parts = []
                if ctx and ctx["changes"]:
                    parts.append(changes.describe() + (
                        "\nPortable run: this covers the checked places only; it says nothing "
                        "about places gitfurl did not check." if ctx.get("portable") else ""))
                if ctx and ctx["find"]:
                    parts.append(changes.describe_executables(ctx["prefix"]))
                show_report("After the install", "\n\n".join(parts))

    def on_close():
        if busy["on"] and not messagebox.askyesno(
                "Quit while running?",
                "Something is still running. Closing gitfurl now stops watching it and the log "
                "may be incomplete; the installer's own window may stay open.\n\nQuit anyway?",
                default="no"):
            return
        if view["prefs"].remember_size and root.state() == "normal":
            set_view(size=f"{root.winfo_width()}x{root.winfo_height()}")
        root.destroy()

    def on_exception(exc, val, tb):
        import traceback

        traceback.print_exception(exc, val, tb)
        if busy["on"]:
            end_busy()
        messagebox.showerror("Something went wrong", f"{exc.__name__}: {val}\n\nNothing more was "
                             "started. Details are on the terminal if you started gitfurl from one.")

    root.protocol("WM_DELETE_WINDOW", on_close)
    root.report_callback_exception = on_exception
    installer_var.trace_add("write", refresh_plan)
    create_var.trace_add("write", refresh_plan)
    changes_var.trace_add("write", refresh_plan)  # a Setup-only option: it changes the route
    proton_var.trace_add("write", refresh_plan)
    dest_var.trace_add("write", lambda *_: None if dest_for["quiet"] else refresh_plan())
    refresh_advanced()
    refresh_env()
    show(start)
    failed = {"on": False}
    if driver is not None:
        def drive():
            import traceback

            try:
                ui = {
                    "root": root,
                    "build_progress": build_progress,
                    "advanced_card": advanced_card,
                    "advanced_summary": advanced_summary,
                    "toggle_advanced": toggle_advanced,
                    "show": show,
                    "pages": pages,
                    "games_buttons": games_buttons,
                    "games_now_var": games_now_var,
                    "games_check_var": games_check_var,
                    "games_note_var": games_note_var,
                    "nav_items": nav_items,
                    "nav_state": nav_state,
                    "cards": cards,
                    "canvases": canvases,
                    "inners": inners,
                    "run_btn": run_btn,
                    "create_btn": create_btn,
                    "stop_btn": stop_btn,
                    "foot_env": foot_env,
                    "foot_hints": foot_hints,
                    "foot_state": foot_state,
                    "reason_var": reason_var,
                    "check_rows": check_rows,
                    "banners": banners,
                    "wine_path": wine_path,
                    "refresh_plan": refresh_plan,
                    "refresh_footer": refresh_footer,
                    "action": action,
                    "installer_var": installer_var,
                    "create_var": create_var,
                    "memory_var": memory_var,
                    "unattended_var": unattended_var,
                    "memory_switch": memory_switch,
                    "run": run,
                    "busy": busy,
                    "plan_box": plan_box,
                    "new_btn": new_btn,
                    "prefix_var": prefix_var,
                    "set_banners": set_banners,
                    "scan_var": scan_var,
                    "scan_switch": scan_switch,
                    "scan_reason": scan_reason,
                    "setup_var": setup_var,
                    "entries_var": entries_var,
                    "bad_index_crc_var": bad_index_crc_var,
                    "keep_bad_crc_var": keep_bad_crc_var,
                    "dest_var": dest_var,
                    "dest_widgets": dest_widgets,
                    "browse_dest": browse_dest,
                    "addons_var": addons_var,
                    "changes_var": changes_var,
                    "plan_checklist_rows": lambda: {k: (bool(f.winfo_manager()), m.cget("text"))
                                                    for k, (f, _mk, m) in check_rows.items()},
                    "run_clicked": run_clicked,
                    "stop_clicked": stop_clicked,
                    "status_var": status_var,
                    "head_var": head_var,
                    "body_var": body_var,
                    "view": view,
                    "set_view": set_view,
                    "language_var": language_var,
                    "language_note": language_note,
                    "pick_language": pick_language,
                    "fonts": fonts,
                    "menubar": menubar,
                    "menus": {"file": file_menu, "view": view_menu, "help": help_menu},
                    "done": done,
                    "progress_var": progress_var,
                    "pending": pending,
                    "timeline": tl_state,
                    "timeline_box": tl_box,
                    "timeline_show": timeline_show,
                    "open_last_run": open_last_run,
                    "open_log": open_log,
                    "open_support_report": open_support_report,
                    "refresh_list": refresh_list,
                    "delete_clicked": delete_clicked,
                    "delete_buttons": delete_buttons,
                    "lib_status_var": lib_status_var,
                    "choices_panel": choices_panel,
                    "what": what,
                    "what_details": what_details,
                }
                driver(root, ui)
            except BaseException:  # noqa: BLE001 - reported on stderr, the exit status says it
                traceback.print_exc()
                failed["on"] = True
                root.destroy()

        def driver_error(*exc):
            import traceback

            traceback.print_exception(*exc)
            failed["on"] = True
            root.destroy()

        root.report_callback_exception = driver_error
        root.after(50, drive)
    root.mainloop()
    return 1 if failed["on"] else 0
