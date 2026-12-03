"""The plan helpers both windows use: the route, the plan and approval texts, the end text,
the option titles and Open folder. No toolkit here; nothing is started except Open folder's
xdg-open, and only when it is called."""

from __future__ import annotations

import os
import queue
import re
import shutil
import stat
import threading
from dataclasses import dataclass, replace
from pathlib import Path

from gitfurl import gamesfolder
from gitfurl import scan as scanmod
from gitfurl.detect import clean as describe_clean
from gitfurl.detect import describe as describe_detection
from gitfurl.detect import detect
from gitfurl.gamesfolder import plan_lines
from gitfurl.memlimit import availability as memory_availability
from gitfurl.memlimit import describe as describe_memory
from gitfurl.namelinks import plan_staging, propose_for, staged_plan
from gitfurl.prefixes import MENU_LINE, SOUND_LINE, wineboot_line
from gitfurl.prefixrecord import RECORD_LINE
from gitfurl.runner import build_plan, validate_installer


LOG_VIEW_BYTES = 512 << 10

WARNING = (
    "A Wine prefix is not a sandbox: the installer can reach files your user can reach.\n"
    "Only run installers you are authorised to use and have chosen to trust."
)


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
                  dest: str = "", mute_setup: bool = False) -> tuple[str, str | None]:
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
                          wine_addons=wine_addons, mute_setup=mute_setup)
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
        + "".join(f"env:         {k}={v}\n" for k, v in plan.setup_overrides().items())
        + f"desktop:     {MENU_LINE} (wineboot and Setup)\n"
        + f"records:     {RECORD_LINE}\n"
        + (f"sound:       {SOUND_LINE}\n" if plan.mute_setup else "")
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


SETUP_INSTEAD_TITLE = "Run Setup instead (Wine/Proton route)"
SETUP_INSTEAD_NOTE = ("Off by default: when the installer's payload is FreeArc archives gitfurl "
                      "can read, gitfurl unpacks them itself and Setup is not run (the plan says "
                      "what is skipped). Turn this on to have Setup run and do all of its own "
                      "steps.")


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


# --- the route card (the booklet window's Check step) ----------------------------------------
# The words and decisions of the card that sets the two routes side by side: "Unpack natively"
# (possible, or not and why, with the methods gitfurl does not decode and their status) and
# "Setup under Wine/Proton". The Qt card (gitfurl.qt.routecard) only lays these out.

CARD_NATIVE = "Unpack natively"
CARD_SETUP = "Setup under Wine/Proton"
CARD_CHOSEN = "chosen"
NATIVE_SWITCH = "Unpack natively instead"
NATIVE_YES = "possible"
NATIVE_NO = "not possible"
NATIVE_UNCHECKED = "not checked"
CARD_NATIVE_DOES = "gitfurl unpacks the archives; Setup is not run."
CARD_UNCHECKED = f"You chose '{SETUP_INSTEAD_TITLE}', so gitfurl did not check."
CARD_METHODS_SCROLL = 4  # more methods than this: their table scrolls in a fixed height
NATIVE_WHY_SHORT = {
    "method": "The archives use a method gitfurl does not decode.",
    "native_module": "gitfurl's native module is not installed.",
    "index_crc": "An archive's table of contents fails its checksum.",
    "unrecognised_input": "This is not an Inno Setup installer or a FreeArc archive.",
    "no_archives": "There are no FreeArc archives beside the installer.",
    "unlinked": "The archives are not linked to this installer.",
}
NATIVE_WHY_OTHER = "gitfurl cannot unpack these archives itself."


@dataclass(frozen=True)
class MethodRow:
    """One method that keeps the native route out: its name in gitfurl's spelling and its
    status (farc.METHOD_STATUS) in words; an unrecognised one has no name and no status."""

    name: str
    status: str  # farc.STATUS_PLANNED, farc.STATUS_SETUP, or "" (not recognised)
    words: str


@dataclass(frozen=True)
class RouteCard:
    """The route card: which route is chosen, the native column and the Setup column."""

    chosen: str  # "native" or "setup"
    native_state: str  # NATIVE_YES, NATIVE_NO or NATIVE_UNCHECKED
    native_line: str  # one line: what the native route does, or why it is not possible
    setup_line: str  # what the Setup route does, in one or two lines
    methods: tuple[MethodRow, ...] = ()
    offer: bool = False  # NATIVE_SWITCH is shown under the card
    details: str = ""  # the full words, for the card's fixed-height box ("" = no box)

    @property
    def methods_scroll(self) -> bool:
        return len(self.methods) > CARD_METHODS_SCROLL

    @property
    def quiet(self) -> bool:
        """Nothing to decide: the native route is chosen. A narrow window leaves the card out
        then, as it left out the route line before."""
        return self.chosen == "native" and not self.details


def method_rows(named, unknown: bool) -> tuple[MethodRow, ...]:
    """The card's table rows: each named method with its status from farc's one table; an
    unrecognised method as one row of its own, never with its name."""
    from gitfurl import farc

    rows = [MethodRow(n, farc.method_status(n), farc.status_words(n)) for n in named]
    if unknown:
        rows.append(MethodRow("", "", farc.KIND_UNKNOWN))
    return tuple(rows)


def _sentence(text: str) -> str:
    text = text.strip()
    return (text[:1].upper() + text[1:]).rstrip(".") + "." if text else text


def _native_why_text(choice) -> str:
    why = "; ".join(choice.reasons[1:])
    if not why:
        return ""
    text = _sentence(window_words("The native route is not possible: " + why))
    if choice.needs_native_module:
        from gitfurl.farc_codecs import NATIVE_MODULE_LINE

        text += " " + NATIVE_MODULE_LINE
    return text


def native_words(choice, titles) -> tuple[str, str]:
    """(offer, why) when Setup-only switches (`titles`, the window's names of those that are
    on) chose the Wine/Proton route: the offer when the native route would be possible
    without them, else why it is not. ("", "") otherwise."""
    from gitfurl.route import ROUTE_NATIVE

    alt = getattr(choice, "native_alt", None)
    if alt is None or choice.route != "wine":
        return "", ""
    titles = list(titles)
    if alt.route == ROUTE_NATIVE:
        named = " and ".join(titles) or "an option you chose"
        verb = "need" if len(titles) > 1 else "needs"
        return (f"gitfurl could unpack these archives itself; {named} {verb} Setup, so Setup "
                f"runs. '{NATIVE_SWITCH}' turns {'them' if len(titles) > 1 else 'it'} off "
                "for this installer; your saved defaults stay as they are."), ""
    return "", _native_why_text(alt)


def setup_does(runtime: str = "wine", unattended: bool = False) -> str:
    engine = "Proton" if runtime == "proton" else "Wine"
    if unattended:
        return (f"Setup runs under {engine} without its own windows; gitfurl shows you any "
                "message box it opens.")
    return f"Setup runs under {engine} and does every step itself, in its own windows."


def route_card(choice, *, runtime: str = "wine", titles=(),
               unattended: bool = False) -> RouteCard | None:
    """The route card for a route.RouteChoice (None when no route was chosen). `titles`: the
    window's Setup-only switches that are on; `unattended`: Setup runs without its windows.
    Reads nothing."""
    if choice is None or choice.route not in ("native", "wine"):
        return None
    setup_line = setup_does(runtime, unattended)
    if choice.route == "native":
        return RouteCard("native", NATIVE_YES, CARD_NATIVE_DOES, setup_line)
    titles = list(titles)
    offer, why = native_words(choice, titles)
    if offer:
        named = " and ".join(titles) or "an option you chose"
        verb = "need" if len(titles) > 1 else "needs"
        return RouteCard("setup", NATIVE_YES, f"Not chosen: {named} {verb} Setup.", setup_line,
                         offer=True, details=offer)
    if choice.native_alt is None and choice.chosen_by == "you":
        return RouteCard("setup", NATIVE_UNCHECKED, CARD_UNCHECKED, setup_line)
    src = choice.native_check
    if not why:
        why = _native_why_text(src)
    short = NATIVE_WHY_SHORT.get(src.refusal, NATIVE_WHY_OTHER)
    return RouteCard("setup", NATIVE_NO, short, setup_line,
                     method_rows(*choice.refused_methods()), details=why)


PREFIX_STOP_TEXT = ("Stop ends the prefix creation: its own process group (a polite stop, then a "
                    "forced one after 5 seconds), then, if the creation started this prefix's "
                    "Wine server, gitfurl asks it to exit. The new "
                    "folder is kept and marked incomplete, so gitfurl will not use it; delete "
                    "it yourself before using that name again. Nothing else is deleted.")

PREFIX_STOP_TEXT_PROTON = ("Stop ends the prefix creation: its own process group (a polite stop, "
                           "then a forced one after 5 seconds). With Proton, Proton's own Wine "
                           "server and the runtime's container may keep running; this is not "
                           "guaranteed to end everything. The new folder is kept and marked "
                           "incomplete, so gitfurl will not use it; delete it yourself before "
                           "using that name again. Nothing else is deleted.")

NATIVE_STOP_LINE = ("Stop ends the ClamAV scan, the prefix creation (its own process group, then "
                    "wineserver -k if it started this prefix's server) or the unpack between files or 1 MiB chunks. "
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
    from gitfurl.route import NativeInstallPlan, native_language, native_stops

    # the chosen language leaves out archives the setup's own entries mark for others
    choice = native_language(choice, choices)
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


def method_words(kind: str) -> str:
    """A block's method chain (farc.Method.kind, gitfurl's own stage names joined with "+")
    as the window shows it: "srep + lzma"."""
    from gitfurl.farc import KIND_OTHER

    if kind == KIND_OTHER:
        return kind
    return " + ".join(p for p in kind.split("+") if p)


def native_place_text(place) -> str:
    """The footer's line for a route.NativePlace: archive, which of how many, the method."""
    if place is None:
        return ""
    parts = [place.archive, f"archive {place.index} of {place.count}",
             method_words(place.method)]
    return " \u00b7 ".join(p for p in parts if p)


def native_cleanup_allowed(outcome, stopped: bool) -> bool:
    """Cleanup only after a complete unpack (status 0) that nobody asked to stop. A Stop that
    lands after the unpack has returned (during the listings) still skips the cleanup, since
    the Stop dialog says nothing is deleted."""
    return not stopped and outcome.result is not None and outcome.result.status == 0 \
        and not kept_bad_crc(outcome)


def kept_bad_crc(outcome) -> int:
    """Files a native run kept although their CRC-32 does not match (the opt-in)."""
    result = getattr(outcome.result, "result", None)
    kept = getattr(result, "crc_kept", None)
    md5 = getattr(result, "md5_kept", None)
    return (len(kept) if isinstance(kept, list) else 0) + (len(md5) if isinstance(md5, list)
                                                            else 0)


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


DEST_TITLE = "Install folder"
DEST_NOTE = "A new folder on drive C: for either route; default C:\\Games\\<prefix>, must not exist yet."
DEST_NO_BROWSE = ("Browse is off: the prefix does not exist yet (it is created first). Type "
                  "the Windows path instead (default C:\\Games\\<prefix>); it is checked again "
                  "once the prefix exists.")
DEST_WINE = ("Setup route, Inno Setup only: passed to Setup (its wizard shows it as the "
             "default); left at C:\\Games\\<prefix>, the wizard keeps its own.")

# ---- the Install folder's Browse (both windows) ---------------------------------------------

def short_path(path: Path) -> str:
    """Show a path with ~ for the home folder."""
    home = str(Path.home())
    text = str(path)
    return "~" + text[len(home):] if text.startswith(home + "/") else text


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
    """Browse for the destination: `ask` is the window's folder dialog (called as tkinter's askdirectory), opened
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


# ---- the games folder, in the windows' words (both windows) ----------------------------------

GAMES_TITLE = "Games folder"
GAMES_NOTE = ("Where gitfurl makes new prefixes. Choose a folder on another drive if you like; it "
              "must use a Linux file system (not NTFS, FAT or exFAT). Nothing changes until you "
              "press Save, and prefixes already made are not moved.")


# --- portable mode: files in a gitfurl-data folder beside the program (both windows) -------
def portable_footer() -> str | None:
    """The footer line in portable mode ('portable: <folder> (<fstype>)'), else None."""
    from gitfurl import paths

    try:
        i = paths.info()
    except paths.PortableRefused as exc:
        return f"portable: refused ({exc})"
    return None if i is None else i.line()


def portable_settings_text() -> str | None:
    """The Settings page's portable-mode paragraph, else None (portable mode off)."""
    from gitfurl import paths

    try:
        i = paths.info()
    except paths.PortableRefused as exc:
        return f"Portable mode is refused: {exc}"
    if i is None:
        return None
    lines = [f"Portable mode is on: settings, logs and the default games folder are in "
             f"{i.root} ({i.fstype or 'file system not known'}). Remove or rename that folder "
             "to use your home folder again. gitfurl writes no menu entries in this mode."]
    lines += [f"Note: {n[:1].upper()}{n[1:]}." for n in (i.prefix_problem(), i.log_note()) if n]
    return "\n".join(lines)


def games_folder_note(short=str) -> str:
    """The note above the Library (and the Qt window's Build and History pages): a saved
    games folder that cannot be used now, the folder chosen, and games left in the old folder.
    Empty for the default folder. `short` shortens a path for display. Reads only."""
    where = gamesfolder.current()
    parts = []
    if where.problem:
        parts.append(f"The games folder saved in Settings ({short(where.saved)}) cannot "
                     f"be used now: {where.problem}. New prefixes go to the default folder "
                     f"{short(where.root)}.")
    elif where.chosen:
        parts.append(f"Games folder: {short(where.root)}.")
    old = gamesfolder.old_note()
    if old:
        parts.append(old)
    return " ".join(parts)


def games_now_text(short=str) -> str:
    """Settings' "Now: ..." line under the games folder row. Reads only."""
    where = gamesfolder.current()
    if where.problem:
        return (f"Now: {short(where.root)} (the default; the saved folder "
                f"{short(where.saved)} cannot be used now: {where.problem})")
    how = {"default": "the default", "saved": "chosen here",
           "run": "chosen for this run"}[where.source]
    return f"Now: {short(where.root)} ({how})"


def games_pending_text(pending, short=str) -> tuple[str, bool, bool]:
    """(text, Save allowed, shown as a problem) for the games folder picked in Settings and not
    saved yet: None (nothing picked), "default" or a gamesfolder.Check."""
    if pending is None:
        return "", False, False
    if pending == "default":
        return ("New prefixes will go to the default folder "
                f"{short(gamesfolder.default_root())}. Nothing is moved. Press Save to use it.",
                True, False)
    lines = pending.lines()
    if pending.ok:
        lines.append("Nothing is moved: prefixes already made stay where they are. "
                     "Press Save to use this folder.")
    return "\n".join(lines), pending.ok, not pending.ok


def games_saved_text(short=str) -> str:
    """The message after the games folder was saved."""
    return (f"Saved. New prefixes go to {short(gamesfolder.current().root)}. Prefixes already "
            "made were not moved.")


def games_blocked_text(nothing: str) -> str | None:
    """Why the games folder stops an action that creates or changes something, ending with
    `nothing` ("Nothing was run."), or None (gamesfolder.blocked)."""
    stop = gamesfolder.blocked()
    return f"{stop}\n\n{nothing}" if stop else None


# ---- Setup's own message boxes (both windows; gitfurl.setupprompt) -------------------------

def keeps_note(note: str) -> bool:
    """Notes that stay on screen until the run ends (the progress line is overwritten every
    few seconds): a crash or a stall, which may need the user to look at a window."""
    return note.startswith(("crash:", "possibly stalled:", "Setup is waiting for an answer:"))


class PromptRequest:
    """A message box of Setup's for the window's thread: the box and where its answer goes."""

    def __init__(self, prompt):
        self.prompt = prompt
        self.reply: queue.Queue = queue.Queue()


class PromptBridge:
    """A window's on_prompt hook (gitfurl.setupprompt). Called on the watcher's helper
    thread: it hands the box to the window's thread through `put` (the Tk window's update
    queue, which its poll() reads, or a Qt signal) and waits for the answer from the
    dialog, or until the box goes away (answered in Setup's own window, or the run ended).
    Never touches the toolkit itself."""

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

# ---- the approval's plan in sections (both windows) -----------------------------------------

SECTION_TITLES = {"what": "What happens", "where": "Where it goes", "skipped": "Skipped",
                  "check": "Check after", "details": "Details"}
# Clauses that are a risk to check after the run, not a step of it.
_CHECK = ("may not work", "may have placed", "if the program needs", "not a sandbox",
          "authorised", "a detection is a guess", "cannot tell a damaged",
          "is kept and listed")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z'])")
_STEP = re.compile(r"^step \d+: (.*)$")
_PATH = re.compile(r"\s+(?:/[^\s:;,()]+|[A-Z]:\\[^\s:;,()]*)")


@dataclass(frozen=True)
class Section:
    kind: str  # one of SECTION_TITLES
    title: str
    lines: tuple[str, ...]


def split_outside(text: str, sep: str) -> list[str]:
    """`text` split at `sep`, but never inside parentheses."""
    out, depth, start, i = [], 0, 0, 0
    while i < len(text):
        ch = text[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and text.startswith(sep, i):
            out.append(text[start:i])
            start = i = i + len(sep)
            continue
        i += 1
    out.append(text[start:])
    return [part.strip() for part in out if part.strip()]


def bullet(text: str) -> str:
    """One short sentence: a capital first letter and a full stop."""
    text = text.strip().rstrip(";,")
    if not text:
        return text
    first = text.split(" ", 1)[0]
    if first != "gitfurl" and "." not in first:  # names (gitfurl, setup.exe) keep their case
        text = text[0].upper() + text[1:]
    return text if text[-1] in ".!?" else text + "."


def _step_words(rest: str) -> str:
    """A plan step's headline without its command, paths and parentheses."""
    head = split_outside(rest, ": ")[0]
    head = head.split(" (")[0].rstrip(":")
    return bullet(_PATH.sub("", head))


def plan_sections(text: str, summary: str = "", where: str = "", prefix: str = "",
                  create: bool = False, runtime: str = "wine") -> list[Section]:
    """The approval's plan as labelled sections: what happens, where it goes, what is skipped,
    what to check after, and the details: every line of `text` not shown above, as it is, so
    the full plan stays readable. `summary` is the approval's 1-3 plain lines, `where` the
    short destination and `prefix` the prefix name. Empty sections are left out."""
    lead = summary.strip().splitlines()[0] if summary.strip() else ""
    what = [bullet(c) for c in split_outside(lead, "; ")]
    skipped: list[str] = []
    check: list[str] = []
    details: list[str] = []
    seen: set[str] = set()
    for raw in text.splitlines():
        line = raw.rstrip()
        bare = line.strip()
        if not bare:
            if details and details[-1]:
                details.append("")
            continue
        low = bare.lower()
        step = _STEP.match(bare)
        if low.startswith("warning:"):
            check.append(bullet(bare[len("warning:"):]))
            continue
        if bare == "One approval covers every step above.":
            what.append(bare)
            continue
        if step:
            what.append(_step_words(step[1]))
        elif not low.startswith(("route:", "note:")):
            kept = []
            for sentence in _SENTENCE.split(bare):
                if sentence.startswith("Skipped:"):
                    for item in split_outside(sentence[len("Skipped:"):].rstrip("."), ", "):
                        skipped += [bullet(i) for i in
                                    split_outside(item.removeprefix("and "), " and ")]
                    continue
                if sentence == "Setup is not run." and "Setup is not run." in what:
                    continue
                left = []
                for clause in split_outside(sentence, "; "):
                    if "may have placed" in clause and any("may have placed" in c
                                                           for c in check):
                        continue  # said once is enough
                    if any(k in clause.lower() for k in _CHECK):
                        check.append(bullet(clause))
                    else:
                        left.append(clause)
                if left:
                    kept.append("; ".join(left))
            if not kept:
                continue
            line = line[:len(line) - len(line.lstrip())] + " ".join(kept)
        if line.strip() in seen:
            continue
        seen.add(line.strip())
        details.append(line)
    while details and not details[-1]:
        details.pop()
    place = [where] if where else []
    if prefix:
        tool = "Proton" if runtime == "proton" else "Wine"
        place.append(f"prefix {prefix} ({tool} creates it first)" if create
                     else f"prefix {prefix} (used as it is)")
    out = []
    for kind, lines in (("what", what), ("where", place), ("skipped", skipped),
                        ("check", check), ("details", details)):
        if lines:
            lines = lines if kind == "details" else list(dict.fromkeys(lines))
            out.append(Section(kind, SECTION_TITLES[kind], tuple(lines)))
    return out


# ---- the ClamAV scan, cleanup, the changes report and disc images (both windows) -----------

SCAN_TITLE = "Scan the installer with ClamAV first"
SCAN_NOTE = "Scans the installer and programs beside it; a match or scan error stops the run."
SCAN_RUNS_FIRST = ("The ClamAV scan runs first, after you approve. A match stops the run (you are "
                   "then asked a second time whether to run it anyway); a scan error always "
                   "stops it and is never overridden, also when a signature matched in a scan "
                   "that had an error.")


# one short line each, so the scan row does not grow (the Build page fits at 900x800)
SCAN_MISSING = "Not available: ClamAV (clamscan) not found."
SCAN_CHECKING = "Checking the ClamAV database\u2026"


@dataclass(frozen=True)
class ScanStart:
    """How the windows' scan switch starts: on or off, and the line shown next to it."""
    on: bool
    reason: str
    available: bool


def scan_option_state(clamscan_path: str | None,
                      start: ScanStart | None = None) -> tuple[bool, str]:
    """(available, reason) for the ClamAV scan toggle. The reason is shown next to it: why it
    started off (scan_start_state), while clamscan is still there, or else SCAN_NOTE."""
    if not clamscan_path:
        return False, SCAN_MISSING
    if start is not None and start.available:
        return True, start.reason
    return True, SCAN_NOTE


def scan_default(db, now=None) -> tuple[bool, str]:
    """(on, reason) for a window's scan switch with no saved choice, from the database
    report (scan.database_info) of the clamscan on PATH: on only when its version and date
    were read and it is at most scan.DB_WARN_DAYS days old. No toolkit, nothing run."""
    if db is None or db.db_date is None:
        if db is not None and db.problem == scanmod.NO_DATABASE:
            return False, "Off at the start: no ClamAV database found."
        return False, "Off at the start: the ClamAV database date could not be read."
    age = db.age_days(now)
    if age is not None and age > scanmod.DB_WARN_DAYS:
        return False, (f"Off at the start: ClamAV database {int(age)} days old (over "
                       f"{scanmod.DB_WARN_DAYS}).")
    return True, SCAN_NOTE


def scan_start_state(saved: bool | None, clamscan_path: str | None,
                     probe=None, now=None) -> ScanStart:
    """How a window's scan switch starts. A saved choice (installprefs.scan: True or False)
    wins, and nothing is run for it; with none, it is off without clamscan on PATH, and
    otherwise scan_default decides from a bounded `clamscan --version` probe
    (scan.database_info, with its clamconf fallback). Either way the windows keep the switch
    off and disabled while clamscan is missing (scan_option_state). The command line never
    uses this: there --scan stays opt-in."""
    if saved is not None:
        return ScanStart(bool(saved), SCAN_NOTE if clamscan_path else SCAN_MISSING,
                         bool(clamscan_path))
    if not clamscan_path:
        return ScanStart(False, SCAN_MISSING, False)
    db = (probe or scanmod.database_info)(clamscan_path)
    on, reason = scan_default(db, now)
    return ScanStart(on, reason, True)


def scan_start_now(saved: bool | None, clamscan_path: str | None) -> ScanStart | None:
    """The switch's state when a window opens, if it needs no check: a saved choice, or no
    clamscan on PATH (both final, nothing run). None means the database must be checked
    first (ScanStartCheck); until then the switch shows scan_checking()."""
    if saved is not None or not clamscan_path:
        return scan_start_state(saved, clamscan_path)
    return None


def scan_checking() -> ScanStart:
    """While the start check runs: off (never counted as on by a plan or an approval), with
    the switch usable, and the reason says the check is going on."""
    return ScanStart(False, SCAN_CHECKING, True)


def scan_check_result(current: ScanStart, result: ScanStart, kept: bool) -> ScanStart:
    """Apply the start check's result. kept (you turned the switch, or a run has started):
    the switch stays as it is and only the reason line takes the result's."""
    if kept:
        return ScanStart(current.on, result.reason, current.available)
    return result


class ScanStartCheck:
    """The windows' start check of the ClamAV database, off the UI thread.

    start() runs scan.database_info (each call limited to scan.START_TIMEOUT_S, at most three
    calls) in a daemon thread and calls deliver(ticket, ScanStart) from that thread; the window
    hands it to its own thread (Qt: a signal; Tk: the ui_updates queue) and applies it only
    while is_current(ticket). A newer start() or close() ends the previous check's process
    group (scan.StoppableRunner) and makes its result stale. No toolkit here."""

    def __init__(self, deliver, now=None):
        self.deliver = deliver
        self.now = now
        self.ticket = 0
        self.closed = False
        self.runner = None
        self._lock = threading.Lock()

    def start(self, clamscan_path: str) -> int:
        with self._lock:
            if self.runner is not None:
                self.runner.stop()
            self.ticket += 1
            ticket, runner = self.ticket, scanmod.StoppableRunner()
            self.runner = runner
        thread = threading.Thread(target=self._run, args=(ticket, clamscan_path, runner),
                                  name="gitfurl-scan-start", daemon=True)
        thread.start()
        return ticket

    def _run(self, ticket, clamscan_path, runner) -> None:
        try:
            db = scanmod.database_info(clamscan_path, runner=runner,
                                       timeout=scanmod.START_TIMEOUT_S)
            on, reason = scan_default(db, self.now)
        except Exception:  # noqa: BLE001 - the switch must not stay on "checking"
            on, reason = scan_default(None, self.now)
        try:
            if self.is_current(ticket):
                self.deliver(ticket, ScanStart(on, reason, True))
        except Exception:  # noqa: BLE001 - the window went away meanwhile: nothing to show
            pass
        with self._lock:  # pending() until the result is handed over (Tk polls until then)
            if self.runner is runner:
                self.runner = None

    def is_current(self, ticket: int) -> bool:
        with self._lock:
            return not self.closed and ticket == self.ticket

    def pending(self) -> bool:
        with self._lock:
            return not self.closed and self.runner is not None

    def cancel(self) -> None:
        """Forget the check in progress (a saved choice or no clamscan now decides)."""
        with self._lock:
            if self.runner is not None:
                self.runner.stop()
                self.runner = None
            self.ticket += 1

    def close(self) -> None:
        """The window closes: end the check's process group; a late result is dropped."""
        with self._lock:
            self.closed = True
            if self.runner is not None:
                self.runner.stop()
                self.runner = None


def scan_database_text(scan_plan) -> str:
    """The approval's lines on the signature database: a bounded version probe of the
    plan's clamscan (scan.database_info, as doctor does)."""
    return "\n".join(scanmod.describe_database(scanmod.database_info(scan_plan.clamscan)))


def scan_override_question(blocked, native: bool) -> tuple[str, str]:
    """(title, text) of the second confirmation after a ClamAV match; No is the default."""
    if native:
        return "Unpack it anyway?", (f"{blocked}\n\nThis is a second confirmation. Unpack the "
                                     "installer even though ClamAV matched a signature?")
    return "Run it anyway?", (f"{blocked}\n\nThis is a second confirmation. Run the installer "
                              "even though ClamAV matched a signature?")


CHANGES_TITLE = "Show what the installer changed on my system"
CHANGES_NOTE = "Lists new files and registry keys in the prefix and in a few places outside it."
FIND_TITLE = "Find the installed program"
FIND_NOTE = ("Guesses which new program the installer added, from names and sizes. Local only; "
             "nothing is run or added to any launcher.")
CHANGES_PLAN_LINE = "What the installer changed will be listed afterwards."
FIND_PLAN_LINE = "A guess at the installed program will be shown afterwards."
AFTER_INSTALL_TITLE = "After the install"


def after_install_text(changes, show_changes: bool, find: bool, prefix, portable: bool = False
                       ) -> str:
    """The "After the install" report: what changed and the guess at the installed program,
    from a run's changes.ChangeReport."""
    parts = []
    if show_changes:
        parts.append(changes.describe() + (
            "\nPortable run: this covers the checked places only; it says nothing "
            "about places gitfurl did not check." if portable else ""))
    if find:
        parts.append(changes.describe_executables(prefix))
    return "\n\n".join(parts)


CLEANUP_TITLE = "Delete the original installer after a good run"
CLEANUP_NOTE = ("installer = the file, folder = everything beside it. Only when it exits with "
                "status 0.")


def cleanup_refusal_text() -> str:
    """Cleanup refused for a Setup on a disc or another read-only mount."""
    from gitfurl.cleanup import DISC_REFUSAL

    return f"{DISC_REFUSAL}. Nothing was run."


def as_sentence(line: str) -> str:
    """A plan line as a sentence: a capital first letter and a full stop."""
    return f"{line[0].upper()}{line[1:]}."


class DiscSlot:
    """The disc image a window attached (media.AttachedDisc), without a toolkit: attach after
    the window's approval, detach (also on closing), the cleanup refusal, the approval's note
    and "Delete the disc image after a successful install" (discdelete). The window shows the
    messages these return; nothing here asks or shows anything."""

    def __init__(self):
        self.attached = None

    @staticmethod
    def attach_summary(image) -> str:
        from gitfurl.media import plain

        return (f"gitfurl attaches {plain(image.path.name)} read-only and uses the Setup on it.\n"
                "It is detached when you choose another installer or close the window.")

    def detach(self) -> tuple[bool, str | None]:
        """(no disc attached any more, the failure's text or None). A failure keeps the disc
        recorded, so the next call (another choice, closing the window) tries again; a device
        that no longer shows this image is not gitfurl's any more and is forgotten."""
        from gitfurl.media import DiscError

        attached = self.attached
        if attached is None:
            return True, None
        try:
            attached.detach()
        except DiscError as exc:
            if attached.device is not None:
                return False, f"{exc}."
            self.attached = None
            return True, f"{exc}."
        self.attached = None
        return True, None

    def attach(self, image) -> str | None:
        """Attach `image` read-only (the caller has detached the one before and has the
        approval). Returns the failure's text, or None; a device left over is recorded and
        tried again on closing."""
        from gitfurl.media import AttachedDisc, DiscError

        attached = AttachedDisc(image)
        try:
            attached.__enter__()
        except DiscError as exc:
            if attached.device is not None:
                self.attached = attached
            return f"{exc}." + ("" if attached.device is not None else " Nothing was attached.")
        self.attached = attached
        return None

    def leave_in_use(self) -> str | None:
        """Quitting while a run goes on: the disc stays attached (Setup may still read it).
        Returns the text naming the device and the commands, or None."""
        from gitfurl.media import by_hand, plain

        attached, self.attached = self.attached, None
        if attached is None or attached.device is None:
            return None
        return (f"Setup may still be using the disc, so gitfurl leaves it attached at "
                f"{plain(attached.mountpoint)}.\n\n{by_hand(attached.device)}.")

    def on_selected(self, installer: str) -> bool:
        attached = self.attached
        return attached is not None and attached.setup is not None \
            and installer.strip() == str(attached.setup)

    def cleanup_refused(self, mode: str, installer: str) -> bool:
        """Cleanup never touches a disc: the Setup on the attached disc, or on another
        read-only mount (cleanup.on_read_only_mount)."""
        from gitfurl.cleanup import on_read_only_mount

        if mode == "none":
            return False
        path = installer.strip()
        return self.on_selected(installer) or bool(path and on_read_only_mount(
            Path(path).expanduser()))

    def note(self, installer: str) -> str:
        """For the run approval: the installer is the Setup on an attached disc image."""
        from gitfurl.media import plain

        if not self.on_selected(installer):
            return ""
        attached = self.attached
        return (f"\n\nThe installer is on the disc image {plain(attached.image.path)}, "
                f"attached read-only at {plain(attached.mountpoint)} "
                f"({attached.device}). gitfurl detaches it "
                "(unmount, then removes the loop device) when you choose another installer or "
                "close the window.")

    def offers_delete(self, installer: str) -> bool:
        """Whether the delete checkbox is shown: the Setup on the attached disc, not chosen
        through a link (such an image is never deleted)."""
        from gitfurl.discdelete import through_link

        return self.on_selected(installer) and not through_link(self.attached.image)

    def delete_wanted(self, checked: bool, installer: str):
        """The attached disc whose image the user asked to delete after this run, or None."""
        from gitfurl.discdelete import through_link

        if not (checked and self.on_selected(installer)):
            return None
        attached = self.attached
        return None if through_link(attached.image) else attached

    @staticmethod
    def delete_refused(attached, prefix) -> str | None:
        """Before the approval: why an image in a place gitfurl protects cannot be deleted."""
        from gitfurl.discdelete import place_problem, shown_name

        problem = place_problem(attached.image, [prefix])
        if problem is None:
            return None
        return (f"{shown_name(attached.image)} cannot be deleted: {problem}. Turn the option off "
                "to run. Nothing was run.")

    @staticmethod
    def delete_detail(attached) -> str:
        """The last question's text below discdelete.question()."""
        from gitfurl.media import plain

        return (f"{plain(attached.image.path)}\n\nOnly this file is deleted: nothing beside it, "
                "not its folder. Cancel keeps it.")

    def finish_delete(self, attached, success: bool, why: str, confirm, prefix=None):
        """(discdelete.Outcome, the disc was detached and forgotten). Never raises."""
        from gitfurl import discdelete

        try:
            outcome = discdelete.finish(attached.image, attached, success=success, why_not=why,
                                        confirm=confirm,
                                        prefixes=[prefix] if prefix is not None else ())
        except Exception as exc:  # noqa: BLE001 - a message, never a failed run
            outcome = discdelete.Outcome(False, discdelete.shown_name(attached.image),
                                         f"an error ({exc})")
        cleared = attached.device is None and self.attached is attached
        if cleared:
            self.attached = None
        return outcome, cleared


# --- the Library: the prefix list, Create now and Delete (both windows) --------------------
LIBRARY_LEAD = ("Each prefix is a separate, dedicated Wine environment. Your own ~/.wine is "
                "never used.")
CREATE_TITLE = "Create the prefix if it does not exist"
CREATE_NOTE = "On by default. The prefix is created first, then the installer runs."
PREFIX_MISSING = ("Prefix does not exist: press Create now, or turn on "
                  "'Create the prefix if it does not exist'")
PREFIX_INCOMPLETE = ("Prefix was not completely created (its creation stopped, timed out or "
                     "failed): use a new name, or delete the folder")
WINE_MISSING = ("Wine was not found. Install it with your package manager (for example the "
                "'wine' package), then press Check again.")


def prefix_state(path: Path) -> str:
    """A library row's state: "incomplete", "ready" or "not created yet". Reads names only."""
    from gitfurl.prefixes import incomplete_marker

    if not path.is_dir():
        return "not created yet"
    return "incomplete" if incomplete_marker(path) is not None else "ready"


def library_rows(extra=()) -> list[tuple[str, Path, str]]:
    """The library's prefixes as (name, path, state), sorted: the folders in the games folder
    and the `extra` names typed but not created yet."""
    from gitfurl.prefixes import list_prefixes, prefixes_root

    here = prefixes_root()
    return [(n, here / n, prefix_state(here / n))
            for n in sorted(set(list_prefixes()) | set(extra))]


class CreateRefused(Exception):
    """Why Create now does nothing: a dialog title and its text. Nothing was changed."""

    def __init__(self, title: str, text: str):
        super().__init__(text)
        self.title = title


def prefix_create_plan(name: str, runtime: str, tool: str | None, proton_dir: str | None,
                       addons: bool) -> tuple[dict, dict, str]:
    """(prefixes.plan_create's plan, the extra environment, the approval text) for Create now,
    with the checks in the classic window's order after the busy, root and games-folder
    guards. Raises CreateRefused. Reads nothing but names; starts nothing."""
    from gitfurl.prefixes import plan_create, validate_prefix_name, wineboot_env
    from gitfurl.runner import runtime_env

    try:
        validate_prefix_name(name)
    except ValueError as exc:
        raise CreateRefused("Prefix name", str(exc)) from None
    if not tool:
        raise CreateRefused("Runtime not found",
                            f"{'umu-run' if runtime == 'proton' else 'Wine'} is not on PATH. "
                            "Nothing was changed.")
    try:
        extra_env = runtime_env(runtime, proton_dir)
    except ValueError as exc:
        raise CreateRefused("Proton", str(exc)) from None
    extra_env = {**extra_env, **wineboot_env(runtime, addons)}
    plan = plan_create(name, tool, extra_env=extra_env)
    boot = boot_line(runtime, addons)
    text = (f"Create a new dedicated prefix at:\n{plan['path']}\n"
            + "".join(f"{ln}\n" for ln in plan_lines(plan["path"]))
            + f"\nCommand: {' '.join(plan['argv'])}\nRuntime: {runtime}\n\n"
            + (f"{boot}\n\n" if boot else "") + f"{MENU_LINE}.\n{RECORD_LINE}.\n\n"
            "Your ~/.wine is not used or changed."
            + (RUNTIME_DOWNLOAD_NOTE if runtime == "proton" else ""))
    return plan, extra_env, text


def create_end_text(state: str, value) -> tuple[str, str]:
    """(text, tone) after Create now: tone "ok", "warn" (stopped) or "fail"."""
    from gitfurl.prefixes import PrefixStopped

    if state == "error" and isinstance(value, PrefixStopped):
        return f"Stopped: {value}", "warn"
    if state == "error":
        return f"Failed: {value}", "fail"
    return (f"The prefix tool exited with status {value}."
            + ("" if value == 0 else " Check that Wine works; run doctor."),
            "ok" if value == 0 else "fail")


def delete_result_text(plan, res) -> str:
    """The status after a prefix was deleted: the headline, then what was removed and left."""
    lines = res.lines(plan)
    if res.log_path is not None:
        lines.append(f"Local log: {res.log_path}")
    return "\n".join([res.headline(plan), *lines])


def delete_end_text(state: str, value, plan) -> tuple[str, bool]:
    """(text, all gone) after Delete prefix ran."""
    from gitfurl.prefix_delete import DeleteRefused

    if state == "error":
        return (f"Not deleted: {value}. Nothing was deleted." if isinstance(value, DeleteRefused)
                else f"Failed: {value}"), False
    return delete_result_text(plan, value), value.folder_gone and not value.left


def delete_refused_text(exc) -> str:
    return f"{exc}.\n\nNothing was deleted."


# --- Setup's choices card (both windows) ---------------------------------------------------
NO_QUESTIONS = ("No questions to show: the installer is not an Inno Setup installer gitfurl "
                "can read, or its setup asks for no language, setup type, component or task. "
                "Use the installer wizard for custom questions.")


class ChoicesState:
    """The card's state without a toolkit (setup_choices.window_rows and window_choice): the
    questions of the chosen installer, read-only, starting at the script's defaults and again
    at the defaults when another installer is chosen, and how the route uses the answers.
    `version` changes whenever the rows must be drawn again."""

    def __init__(self):
        from gitfurl import setup_choices as sc

        self.key = None
        self.mode = sc.MODE_WIZARD
        self.loaded = None  # (Setup, Choices) or None
        self.values: dict = {}
        self.version = 0
        # the native plan's language line (ExtractPlan.selection), shown under the card's note
        self.language_text = ""

    def follow(self, installer: str, mode: str) -> bool:
        """Follow the chosen installer and the route's mode; True when the rows changed."""
        from gitfurl import setup_choices as sc

        try:
            st = os.stat(installer) if installer else None
            key = (installer, st.st_mtime_ns, st.st_size) if st else None
        except (OSError, ValueError):
            key = None
        changed = key != self.key or mode != self.mode
        self.mode = mode
        if key != self.key:
            self.key = key
            got = sc.load(Path(installer)) if key else None
            self.loaded = got if got is not None and got[1].asks else None
            self.values = {}
        if changed:
            self.version += 1
        return changed

    def set_values(self, values: dict) -> None:
        self.values = dict(values)
        self.version += 1

    @property
    def applied(self) -> bool:
        from gitfurl import setup_choices as sc

        return self.mode in sc.APPLIED

    @property
    def live(self) -> bool:
        """The card's answers are used: every row (applied), or on the native route the
        language row only (the other rows come disabled, see rows())."""
        from gitfurl import setup_choices as sc

        return self.applied or self.mode == sc.MODE_NATIVE

    @property
    def silent_ok(self) -> bool:
        """"Choose tasks here (silent)" can be pressed."""
        from gitfurl import setup_choices as sc

        return self.loaded is not None and self.mode != sc.MODE_SWITCHES

    @property
    def wizard_ok(self) -> bool:
        """"Use installer wizard" can be pressed."""
        from gitfurl import setup_choices as sc

        return self.key is not None and self.mode != sc.MODE_WIZARD

    def note_text(self) -> str:
        from gitfurl import setup_choices as sc

        text = sc.MODE_TEXT[self.mode]
        if not self.loaded:
            return NO_QUESTIONS
        return text[:1].upper() + text[1:] + "." + (
            f" {self.language_text}" if self.language_text else "")

    def choice(self):
        """The answered gitfurl.inno.Choice, or None when there is nothing to answer."""
        from gitfurl import setup_choices as sc

        if self.loaded is None:
            return None
        ch = self.loaded[1]
        return sc.window_choice(ch, self.values) if self.values else ch.answer()

    def picked(self):
        """A setup_choices.Picked for the plan, or None."""
        from gitfurl import setup_choices as sc

        if self.loaded is None:
            return None
        setup, ch = self.loaded
        if self.applied:
            return sc.Picked(ch, self.choice(), self.mode, "chosen in the window", setup)
        if self.mode == sc.MODE_NATIVE:
            choice = sc.native_choice(ch, self.values.get("language"))
            return sc.Picked(ch, choice, self.mode, "shown; the language is used", setup)
        return sc.Picked(ch, ch.defaults(), self.mode, "shown", setup)

    def rows(self):
        """setup_choices.window_rows for the answers in use (the defaults when shown only)."""
        from gitfurl import setup_choices as sc

        if self.loaded is None:
            return []
        ch = self.loaded[1]
        if self.mode == sc.MODE_NATIVE:
            rows = sc.window_rows(ch, sc.native_choice(ch, self.values.get("language")))
            for r in rows:
                r.enabled = r.enabled and r.key == "language"
            return rows
        return sc.window_rows(ch, self.choice() if self.applied else ch.defaults())


# --- portable runs: Setup in bwrap (both windows) ------------------------------------------
PORTABLE_TITLE = "Offline Setup (portable install)"
PORTABLE_NOTE = (
    "Runs Setup in bwrap with the network off and reduced access to your files. "
    "Downloads may fail rather than be skipped. Prefix creation runs outside bwrap. "
    "Not a security boundary.")


def portable_option_state(runtime: str, bwrap_path: str | None) -> tuple[bool, str]:
    """(available, reason) for the portable toggle. The reason is shown next to it."""
    if runtime != "wine":
        return False, "Not available with the proton runtime (untested under bwrap)."
    if not bwrap_path:
        return False, "Not available: bwrap (bubblewrap) was not found on PATH."
    return True, PORTABLE_NOTE


# --- the environment, the support report (both windows) ------------------------------------
def describe_environment(report: dict) -> str:
    lines = [f"platform: {report['platform']}"]
    for key in ("wine", "bwrap"):
        t = report[key]
        lines.append(f"{t.name}: " + (f"unavailable ({t.problem})" if t.problem else t.version))
    return "\n".join(lines)


def environment_rows(report: dict) -> list[tuple[str, str, bool | None]]:
    """The Environment card's rows from doctor.run_doctor(): (name, text, found); found is
    None for the platform row."""
    rows: list[tuple[str, str, bool | None]] = []
    for name, key in (("Wine", "wine"), ("Bubblewrap", "bwrap"), ("umu-run (optional)", "umu")):
        t = report[key]
        rows.append((name, t.version if not t.problem else f"unavailable ({t.problem})",
                     not t.problem))
    rows.append(("Platform", report["platform"], None))
    return rows


def package_preview_lines(report: dict, only=None) -> list[str]:
    """doctor.dependency_previews as lines: commands for your terminal (gitfurl runs none)."""
    from gitfurl.doctor import dependency_previews

    previews = dependency_previews(report, only=only)
    if not previews:
        return []
    return ["Package previews (commands for your terminal):",
            *(f"{purpose}:\n  {command}" for purpose, command in previews)]


def wine_missing_report(wine_path: str | None) -> dict:
    """A doctor-shaped report for Wine from a PATH lookup only (no version probe), so the
    Wine package preview can be shown without running anything."""
    from gitfurl.doctor import ToolReport

    return {"wine": ToolReport("wine", wine_path, None,
                               None if wine_path else "not found on PATH")}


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


# --- The timeline before a run (both windows) ---------------------------------------------
TIMELINE_PREVIEW_NOTE = ("Nothing has run yet",
                         "these rows start the run's timeline once you approve the plan")


def timeline_preview(det, choice, prefix: Path, create: bool, target=None,
                     setup_entries: bool = False):
    """Before a run: the rows the plan starts the timeline with (route, reasons, prefix, what
    is skipped), then the note that nothing has run. Nothing is saved or written."""
    from gitfurl import timeline as tlmod

    tl = tlmod.Timeline()
    tlmod.plan_entries(tl, det, choice, prefix, prefix.is_dir(), create, target, setup_entries)
    tl.add("note", *TIMELINE_PREVIEW_NOTE)
    return tl


# --- Help: the keys and About (both windows) ------------------------------------------------
CLASSIC_KEYS = [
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
# The booklet window's own keys, by what they do (the window's tooltips name them too).
BOOKLET_SHORTCUTS = {
    "choose": "Ctrl+O", "run": "Ctrl+Return", "log": "Ctrl+L", "new": "Ctrl+N",
    "build": "Ctrl+1", "library": "Ctrl+2", "history": "Ctrl+3", "settings": "Ctrl+4",
    "help": "F1", "quit": "Ctrl+Q",
}
BOOKLET_KEYS = [
    "In gitfurl",
    "  Tab / Shift+Tab   move between controls",
    "  Enter or Space    press the focused button or switch",
    "  Up / Down         move between the Library's prefixes; Enter uses one",
    "  Ctrl+O            choose an installer",
    "  Ctrl+Return       Build it: opens the plan to approve (never skips it)",
    "  Ctrl+L            the log of the run going on now, or of the last run",
    "  Ctrl+N            new prefix (in the Library)",
    "  Ctrl+1 ... Ctrl+4 Build, Library, History, Settings",
    "  Ctrl+,            settings",
    "  Ctrl+= / Ctrl+-   larger / smaller text; Ctrl+0 normal text",
    "  Esc               close a dialog (Cancel); in the window it does nothing,",
    "                    also while a run goes on (Stop asks first)",
    "  F1                help: these keys",
    "  Ctrl+Q            quit (asks first while something runs)",
    "In a dialog, Enter alone never approves: Cancel, Close or Keep is the default.",
    "",
]


def key_help_text(desktop: str = "", keys=None) -> str:
    """The Help > Keys text (`keys`: the window's own list; the classic window's by default).
    On niri the window has no maximize or minimize of its own (niri does not act on those
    requests from X11 programs), so niri's own keys are listed."""
    lines = list(CLASSIC_KEYS if keys is None else keys)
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
