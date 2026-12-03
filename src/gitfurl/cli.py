from __future__ import annotations

import argparse
import math
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path

from gitfurl import __version__
from gitfurl import summary
from gitfurl import discdelete
from gitfurl.media import AttachedDisc, DiscError, plain
from gitfurl.media import probe as probe_disc
from gitfurl.activity import CliProgress, wine_progress_text
from gitfurl.completions import SHELLS
from gitfurl.cleanup import DISC_REFUSAL, MODES, on_read_only_mount, perform_cleanup, plan_cleanup
from gitfurl.detect import describe as describe_detection
from gitfurl.detect import detect
from gitfurl.doctor import format_report, run_doctor
from gitfurl.gamesfolder import plan_lines, protected_roots
from gitfurl.jsonout import methods_data as jsonout_methods
from gitfurl.memlimit import MemoryLimitError
from gitfurl.namelinks import plan_staging, propose_for, run_staged, staged_plan
from gitfurl.prefixes import (
    MENU_LINE,
    SOUND_LINE,
    create_prefix,
    list_prefixes,
    plan_create,
    prefixes_root,
    validate_prefix_name,
    wineboot_env,
    wineboot_line,
)
from gitfurl.prefixrecord import RECORD_LINE
from gitfurl.preflight import measure
from gitfurl.route import ROUTE_CHOICES, ROUTE_NATIVE, choose_route, setup_unpacked
from gitfurl.runner import (
    CANCEL_REMAINS,
    CANCELLED_STATUS,
    RUNTIMES,
    RunControl,
    RunOptions,
    build_plan,
    describe_result,
    logs_root,
    run_tracked,
    runtime_env,
    validate_installer,
    validate_wine_debug,
)
from gitfurl.safety import ROOT_MESSAGE, running_as_root
from gitfurl.scan import DEFAULT_TIMEOUT_S as SCAN_TIMEOUT_S
from gitfurl.setupprompt import TerminalPrompts
from gitfurl.timeline import approval_entry

DEFAULT_PREFIX = "default"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gitfurl cli",
        description="Helper for running user-supplied Windows installers "
        "through Wine. Wine prefixes are not security sandboxes.",
    )
    p.add_argument("--version", action="version", version=f"gitfurl {__version__}")
    p.add_argument("--games-folder", metavar="DIR", default=None,
                   help="keep prefixes in DIR for this run only (not saved; it must exist and "
                   "pass the same checks as Settings)")
    sub = p.add_subparsers(dest="command", required=True)
    sets = sub.add_parser("settings", help="show or change saved settings")
    sets_sub = sets.add_subparsers(dest="settings_command", required=True)
    gf = sets_sub.add_parser("games-folder", help="show, check or save the games folder "
                             "(where new prefixes are made); existing prefixes are not moved")
    gf.add_argument("dir", nargs="?", metavar="DIR", help="the folder to save")
    gf.add_argument("--default", action="store_true",
                    help="go back to the default folder ($XDG_DATA_HOME/gitfurl/prefixes)")
    gf.add_argument("--dry-run", action="store_true", help="check only; save nothing")
    gf.add_argument("--yes", action="store_true", help="approve without prompting")
    doc = sub.add_parser("doctor", help="report the local environment (read-only)")
    doc.add_argument("--json", action="store_true",
                     help="print the report as one JSON object (schema gitfurl.doctor/1)")
    inst = sub.add_parser("install", help="preview or run an installer")
    _complete_as("file", inst.add_argument(
        "installer", help="path to a local installer file, or a disc image (.iso) holding one"))
    _complete_as("prefix", inst.add_argument("--prefix", help="name of a dedicated prefix"))
    inst.add_argument("--dry-run", action="store_true", help="show the plan and change nothing")
    inst.add_argument("--create-prefix", action="store_true",
                      help="create the prefix first if it does not exist")
    inst.add_argument("--wine-addons", action="store_true",
                      help="when gitfurl creates the prefix, let Wine show its Mono and Gecko install "
                           "dialogs (answering Install makes Wine download them); default: off, "
                           "wineboot runs with WINEDLLOVERRIDES=mscoree,mshtml=")
    inst.add_argument("--runtime", choices=RUNTIMES, default="wine",
                      help="wine (default) or proton, through umu-run")
    inst.add_argument("--proton-path", metavar="DIR",
                      default=os.environ.get("PROTONPATH"),
                      help="a Proton folder you already have (or set PROTONPATH); never downloaded")
    inst.add_argument("--portable", "--offline", action="store_true",
                      help="run Setup inside bwrap with its network namespace isolated and "
                           "reduced host writes (Wine only; prefix creation runs outside "
                           "bwrap). Downloads may fail; not a security boundary; default: off")
    inst.add_argument("--route", choices=ROUTE_CHOICES, default="auto",
                      help="auto (default): gitfurl picks the route and says why. native: "
                           "gitfurl unpacks the FreeArc archives beside an Inno Setup installer "
                           "itself and does not run Setup (refused, with the reason, when that "
                           "is not possible). wine: Setup runs under Wine/Proton")
    inst.add_argument("--link-names", action="store_true",
                      help="when the setup script expects archives that are missing and the "
                           "folder holds one matching numbered series of FreeArc archives under "
                           "another name (fg-01.bin expected, other-01.bin there), use that "
                           "mapping: Setup runs from a staging folder of symbolic links that "
                           "gitfurl makes and deletes afterwards (your files are not renamed), "
                           "and the route check counts the archives as named. Default: off")
    inst.add_argument("--apply-setup-entries", action="store_true",
                      help="native route only: after a complete unpack, also add the registry "
                           "values and menu entries the setup itself declares that gitfurl can "
                           "apply exactly (written without Wine; the plan lists each one and "
                           "each skipped entry)")
    inst.add_argument("--unattended", action="store_true",
                      help="Wine route only. Inno Setup installers only: run without the installer's wizard and "
                           "windows (Inno's /VERYSILENT switches), install to C:\\Games\\PREFIX "
                           "in the prefix (or the folder --dest names), and read Inno's log "
                           "afterwards. The installer still does the unpacking. Default: off")
    inst.add_argument("--setup-answer", action="append", default=[], metavar="BUTTON",
                      type=_setup_answer,
                      help="with --unattended: the answer to give when Setup shows one of its "
                           "own message boxes (OK, Cancel, Yes, No, Retry, Ignore, Abort). "
                           "Repeat it for several boxes; they are used in order, and each is "
                           "written in the timeline. Without it gitfurl asks on the terminal, "
                           "or only reports the box when there is no terminal")
    inst.add_argument("--no-memory-limit", action="store_true",
                      help="run without the memory limit. By default the run is put in a "
                           "systemd user scope with a soft and a hard memory limit, which reduces "
                           "the chance that the run pushes the system out of memory")
    inst.add_argument("--find-exe", action="store_true",
                      help="after the run, guess which new program was installed (local only)")
    inst.add_argument("--progress", action="store_true",
                      help="print what the run is doing every interval: for Setup, the payload "
                           "read, rate, estimate and the processes; for gitfurl's own unpack, "
                           "the data block, each decoder's counters, the file, the rates and an "
                           "estimate. Several lines on a terminal, one line otherwise")
    inst.add_argument("--stall-after", type=float, default=None, metavar="SECONDS",
                      help="print an advisory note each time nothing moves (no payload read, "
                           "no CPU use, no log growth) for this long; after the run moves again, "
                           "a later quiet period gets a note too. Off by default. It never "
                           "stops anything")
    inst.add_argument("--progress-interval", type=float, default=10.0, metavar="SECONDS",
                      help="seconds between two --progress outputs (default 10)")
    inst.add_argument("--timeline", action="store_true",
                      help="also print the run's timeline rows as they come (what each step "
                           "did and why); the timeline is saved next to the log either way")
    inst.add_argument("--detailed-log", action="store_true",
                      help="also write a JSON-lines event log next to the log")
    inst.add_argument("--wine-debug", metavar="CHANNELS",
                      help="set WINEDEBUG for the run (more output in the log), e.g. err+all")
    inst.add_argument("--setup-sound", action="store_true",
                      help="let Setup play its sound; by default Wine's audio drivers are off "
                           "for the Setup run only (never for the program it installs)")
    inst.add_argument("--show-changes", action="store_true",
                      help="after the run, list what the installer changed (files, registry keys)")
    inst.add_argument("--cleanup", choices=MODES, default="none",
                      help="after a successful install (exit status 0), delete the installer "
                           "file or its whole folder; default: none")
    inst.add_argument("--delete-image", action="store_true",
                      help="for a disc image (.iso) gitfurl attaches: after a successful "
                           "install, detach the disc and delete the image file (only that "
                           "file), after a last question. --yes alone never deletes it; with "
                           "--yes and --delete-image the question is answered yes. Off by "
                           "default; never remembered")
    inst.add_argument("--scan", action="store_true",
                      help="scan the installer and the files beside it that run code with the "
                           "clamscan on PATH first; a match or a scan error stops the run (a "
                           "scan error can not be overridden). Off by default on the command "
                           "line. "
                           "gitfurl never updates the ClamAV database")
    inst.add_argument("--allow-scan-hit", action="store_true",
                      help="with --scan: run even if ClamAV matched a signature (false positives "
                           "are common for game installers). Never overrides a scan error, "
                           "also not a match in a scan that had an error")
    inst.add_argument("--scan-timeout", type=float, default=SCAN_TIMEOUT_S, metavar="SECONDS",
                      help=f"with --scan: stop the scan after this long (default {SCAN_TIMEOUT_S:g})")
    inst.add_argument("--yes", action="store_true", help="approve the run without prompting")
    que = sub.add_parser("queue", help="approve several installers once and run them in turn")
    _complete_as("file", que.add_argument(
        "installers", nargs="+", metavar="INSTALLER",
        help="paths to local installer files, run in this order (disc images are not taken)"))
    _complete_as("prefix", que.add_argument(
        "--prefix", action="append", default=[], metavar="NAME",
        help="the prefix of each installer, in order: give it once per installer, or not at "
             "all to name each prefix after its setup (as the window does). Two entries with "
             "the same prefix are refused"))
    que.add_argument("--dry-run", action="store_true",
                     help="show every entry's plan and change nothing")
    que.add_argument("--keep-going", action="store_true",
                     help="go on with the next entry after a failure (default: stop the queue)")
    que.add_argument("--json", action="store_true",
                     help="with --dry-run: print the entries and their plans as one JSON object "
                          "(schema gitfurl.queue/1)")
    for flag, helptext in (
            ("--create-prefix", "create each prefix first if it does not exist"),
            ("--wine-addons", "as for install"),
            ("--no-memory-limit", "run without the memory limit (as for install)"),
            ("--progress", "print each run's progress (as for install)"),
            ("--timeline", "print each run's timeline rows as they come"),
            ("--detailed-log", "also write a JSON-lines event log next to each log"),
            ("--scan", "scan each installer with clamscan first (as for install)"),
            ("--allow-scan-hit", "with --scan: run even if ClamAV matched (as for install)")):
        que.add_argument(flag, action="store_true", help=helptext)
    que.add_argument("--runtime", choices=RUNTIMES, default="wine",
                     help="wine (default) or proton, for every entry")
    que.add_argument("--proton-path", metavar="DIR", default=os.environ.get("PROTONPATH"),
                     help="a Proton folder you already have (or set PROTONPATH)")
    que.add_argument("--route", choices=ROUTE_CHOICES, default="auto",
                     help="auto (default), native or wine, for every entry")
    que.add_argument("--yes", action="store_true", help="approve the queue without prompting")
    ext = sub.add_parser(
        "extract", help="files only: extract FreeArc archives (storing, lzma, exe, x86, delta, "
                        "rep, 4x4, srep, cm, rolz, tor, grzip, bz3, precomp and mpz) into an "
                        "existing prefix "
                        "without running "
                        "the installer. "
                        "'install' picks this route itself when it can")
    _complete_as("file", ext.add_argument(
        "installer", help="the installer, or a disc image (.iso) holding one; FreeArc archives "
                          "beside it are read"))
    _complete_as("prefix", ext.add_argument(
        "--prefix", required=True, help="name of an existing dedicated prefix; files go to "
                                        "C:\\Games\\PREFIX in it (or the folder --dest names)"))
    ext.add_argument("--dry-run", action="store_true", help="show the plan and change nothing")
    ext.add_argument("--yes", action="store_true", help="approve without prompting")
    ixt = sub.add_parser(
        "extract-inno", help="extract the files an Inno Setup installer holds for its program "
                             "folder into a prefix, without running the installer")
    for command in (inst, ext, ixt):
        command.add_argument("--json", action="store_true",
                             help="with --dry-run: print the plan as one JSON object (schema "
                                  "gitfurl.plan/1); refused without --dry-run")
    for command in (inst, ext):
        command.add_argument("--accept-bad-index-crc", action="store_true",
                             help="read FreeArc indexes with a bad index or footer CRC, with "
                                  "a warning; each file's CRC is still checked. Default: off")
        command.add_argument("--keep-bad-file-crc", action="store_true",
                             help="keep (and list) a file whose decoded CRC-32 does not match "
                                  "the archive instead of removing it; its size must still "
                                  "match, and nothing is overwritten. Only for an installer "
                                  "you trust. This run only. Default: off")
        command.add_argument("--verify-md5-list", action="store_true",
                             help="native route, Inno Setup installers: check each written "
                                  "file the setup's own MD5 list names (a .md5 file among its "
                                  "own files, read in memory) against it instead of the "
                                  "archive's CRC-32; a mismatch is handled like a bad CRC-32. "
                                  "Refused when the setup ships no such list, or its list names none of the files this run writes. This run only. "
                                  "Default: off")
        command.add_argument("--dest", metavar="WINPATH", default=None,
                             help="the install folder, a new folder on the prefix's drive C:, "
                                  "for example 'C:\\Games\\My Game' (or C:/Games/My Game). It "
                                  "must not exist yet. Not C:\\ itself, nothing in "
                                  "C:\\windows, C:\\users or C:\\ProgramData, and in "
                                  "C:\\Program Files (or its x86 twin) only a folder that is "
                                  "new directly below it. Native route: gitfurl unpacks into it "
                                  "and creates the folders above it. Wine/Proton route (install "
                                  "only, Inno Setup installers only): passed to Setup with "
                                  "/DIR=; with --unattended Setup installs there, and with "
                                  "Setup's wizard it is the folder the wizard suggests. "
                                  "Default: C:\\Games\\PREFIX (native and --unattended); "
                                  "Setup's own default in its wizard")
    _complete_as("file", ixt.add_argument(
        "installer", help="the Inno Setup installer (setup.exe), or a disc image (.iso) "
                          "holding one"))
    _complete_as("prefix", ixt.add_argument(
        "--prefix", required=True, help="name of an existing dedicated prefix; files go to "
                                        "C:\\Games\\PREFIX in it"))
    ixt.add_argument("--dry-run", action="store_true", help="show the plan and change nothing")
    ixt.add_argument("--yes", action="store_true", help="approve without prompting")
    for command in (inst, ixt):
        _choice_options(command)
    pre = sub.add_parser("prefix", help="manage dedicated prefixes")
    pre_sub = pre.add_subparsers(dest="prefix_command", required=True)
    create = pre_sub.add_parser("create", help="create a dedicated prefix")
    create.add_argument("name")
    create.add_argument("--yes", action="store_true", help="approve without prompting")
    create.add_argument("--wine-addons", action="store_true",
                        help="when gitfurl creates the prefix, let Wine show its Mono and Gecko install "
                           "dialogs (answering Install makes Wine download them); default: off, "
                           "wineboot runs with WINEDLLOVERRIDES=mscoree,mshtml=")
    create.add_argument("--runtime", choices=RUNTIMES, default="wine",
                        help="wine (default) or proton, through umu-run; use the runtime the "
                             "installs into this prefix will use")
    create.add_argument("--proton-path", metavar="DIR",
                        default=os.environ.get("PROTONPATH"),
                        help="a Proton folder you already have (or set PROTONPATH); never "
                             "downloaded")
    plist = pre_sub.add_parser("list", help="list dedicated prefixes")
    plist.add_argument("--json", action="store_true",
                       help="print the list as one JSON object (schema gitfurl.prefixes/1)")
    delete = pre_sub.add_parser(
        "delete", help="delete a prefix gitfurl made, with the menu entries gitfurl wrote "
                       "for it; shows the plan first")
    _complete_as("prefix", delete.add_argument("name"))
    delete.add_argument("--dry-run", action="store_true", help="show the plan; change nothing")
    delete.add_argument("--yes", action="store_true", help="approve without prompting")
    startcmd = pre_sub.add_parser(
        "start-command", help="print the command that would start the program chosen for a "
                              "prefix (in the window's Library) with its recorded runtime; "
                              "nothing is run: exit 0 printed, 2 no program chosen, 1 refused")
    _complete_as("prefix", startcmd.add_argument("name", help="the prefix name"))
    desk = sub.add_parser(
        "desktop-entry",
        help="add (or with --remove, remove) an application-menu entry for the window, in "
             "your own data folder; optional, shows the plan first")
    desk.add_argument("--remove", action="store_true",
                      help="remove the entry and icon gitfurl wrote (files it did not write "
                           "are left)")
    desk.add_argument("--dry-run", action="store_true", help="show the plan; change nothing")
    desk.add_argument("--yes", action="store_true", help="approve without prompting")
    tlog = sub.add_parser("log", help="print the timeline of a prefix's last run (read-only)")
    _complete_as("prefix", tlog.add_argument("prefix", nargs="?", help="the prefix name"))
    tlog.add_argument("--all", action="store_true",
                      help="list the timelines kept (for this prefix, or for every prefix)")
    chk = sub.add_parser(
        "check", help="check the files the native route wrote into a prefix against "
                      "gitfurl's record of them (read-only): exit 0 all match, 1 changed or "
                      "missing, 2 no record")
    _complete_as("prefix", chk.add_argument("prefix", help="the prefix name"))
    chk.add_argument("--json", action="store_true",
                     help="write the result as one JSON object (schema gitfurl.check/1)")
    srv = sub.add_parser(
        "survey", help="dry-run every installer in a folder: which ones gitfurl can unpack "
                       "itself, which need Setup, and why (read-only; nothing is installed, "
                       "unpacked or run)")
    _complete_as("dir", srv.add_argument("folder", help="the folder of installers"))
    srv.add_argument("--depth", type=int, default=1, choices=range(0, 4), metavar="N",
                     help="also look in folders down to N levels below FOLDER (0 to 3; "
                          "default 1)")
    srv.add_argument("--images", action="store_true",
                     help="also attach each disc image (.iso) read-only, plan the Setup on "
                          "it and detach it again (runs udisksctl; asks first)")
    srv.add_argument("--yes", action="store_true",
                     help="with --images: approve attaching the disc images without prompting")
    srv.add_argument("--json", action="store_true",
                     help="print the survey as one JSON object (schema gitfurl.survey/1)")
    rep = sub.add_parser(
        "report", help="a support report of a run, scrubbed of the software's names, file "
                       "names, checksums, your user, host and paths; printed (or written with "
                       "-o), never sent")
    _complete_as("prefix", rep.add_argument("prefix", nargs="?",
                                            help="the prefix name (its latest run)"))
    rep.add_argument("--run", metavar="STAMP",
                     help="the run with this stamp (YYYYMMDD-HHMMSS, as in the log's name)")
    rep.add_argument("--all-runs", action="store_true", help="every run of the prefix kept")
    rep.add_argument("--log", metavar="FILE",
                     help="a log or timeline file given directly (with the files of its run), "
                          "or Inno Setup's own log (/LOG)")
    rep.add_argument("--exact-sizes", action="store_true",
                     help="keep exact sizes and byte counts (default: rounded to two "
                          "significant figures; exact sizes can identify the software)")
    rep.add_argument("-o", "--output", metavar="FILE",
                     help="write the report to a new file (mode 0600); an existing file or a "
                          "link there is refused")
    rep.add_argument("--show-removed", action="store_true",
                     help="also list what was removed, by category and count (never the "
                          "values)")
    comp = sub.add_parser(
        "completions", help="print a completion script for your shell (fish, bash or zsh) to "
                            "stdout; it writes no file")
    comp.add_argument("shell", choices=SHELLS, help="the shell")
    return p


def _complete_as(kind: str, action):
    """Tag an argument for the shell completions (gitfurl.completions): "prefix" completes
    the prefix names, "file" and "dir" files and folders."""
    action.complete = kind
    return action


def _setup_answer(value: str) -> str:
    from gitfurl.setupprompt import normalize_answer

    try:
        return normalize_answer(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv[:1] == ["_complete"]:  # the shell completions' callback; not in --help
        return _complete(argv[1:])
    args = build_parser().parse_args(argv)
    if args.games_folder is not None:
        from gitfurl.gamesfolder import clear_run, use_for_this_run

        try:
            use_for_this_run(args.games_folder)
        except ValueError as exc:
            print(f"error: {exc}. Nothing was run.", file=sys.stderr)
            return 1
        try:
            return _main(args)
        finally:
            clear_run()
    return _main(args)


def _games_folder_command(args) -> int:
    """gitfurl cli settings games-folder [DIR | --default]: show, check and save."""
    from gitfurl import gamesfolder

    if args.dir is not None and args.default:
        print("error: give a folder or --default, not both. Nothing was saved.", file=sys.stderr)
        return 1
    print(f"games folder now: {gamesfolder.describe()}")
    note = gamesfolder.old_note()
    if note:
        print(note)
    if args.dir is None and not args.default:
        return 0
    if args.default:
        if gamesfolder.saved() is None:
            print("The default folder is already used. Nothing was changed.")
            return 0
        print("This will forget the saved games folder; new prefixes go to the default folder "
              "again. Nothing is moved or deleted.")
        check = None
    else:
        check = gamesfolder.check(os.path.abspath(os.path.expanduser(args.dir)))
        for line in check.lines():
            print(line)
        if not check.ok:
            print("Nothing was saved.")
            return 1
        print("This will save it as the games folder: new prefixes are made there"
              + ("" if check.exists else " (the folder is made first, mode 0700)")
              + ". Existing prefixes are not moved.")
    if args.dry_run:
        print("DRY RUN: nothing was saved.")
        return 0
    if not args.yes:
        refused = _confirm("Type 'yes' to save it: ", "Nothing was saved.")
        if refused is not None:
            return refused
    _check, problem = gamesfolder.save(None if args.default else check.path)
    if problem:
        print(f"error: {problem}", file=sys.stderr)
        return 1
    print(f"Saved. games folder: {gamesfolder.describe()}")
    return 0


def _changes_something(args) -> bool:
    """Whether this command would create, run or delete something (not a dry run)."""
    if getattr(args, "dry_run", False):
        return False
    if args.command in ("install", "extract", "extract-inno"):
        return True
    return args.command == "prefix" and args.prefix_command in ("create", "delete")


def _new_out(args, json_mode: bool):
    from gitfurl import jsonout

    if args.command == "prefix":
        return jsonout.Out(json_mode, jsonout.PREFIXES, jsonout.PREFIXES_KEYS)
    out = jsonout.Out(json_mode, jsonout.PLAN, jsonout.PLAN_KEYS)
    out.field("command", args.command)
    out.field("dry_run", bool(getattr(args, "dry_run", False)))
    return out


def _out(args):
    """The Out the command writes its plan or list through: the --json one, else a text one
    that prints each line at once (gitfurl.jsonout)."""
    if getattr(args, "out", None) is None:
        args.out = _new_out(args, False)
    return args.out


JSON_REAL_RUN = ("error: --json works only with --dry-run: a real run asks for your approval "
                 "on the terminal and prints its progress as text. Nothing was run.")
JSON_DISC = ("error: --json does not take a disc image: attaching it needs your approval on "
             "the terminal. Nothing was attached or run.")


def _json_main(args) -> int:
    """--json: one JSON object on stdout, built from the same structure as the text. Never a
    real run; errors go to stderr, and then no JSON is written."""
    from gitfurl import jsonout

    if args.command in DISC_COMMANDS and not args.dry_run:
        print(JSON_REAL_RUN, file=sys.stderr)
        return 1
    if args.command == "doctor":
        jsonout.write(jsonout.doctor_data(run_doctor()))
        return 0
    out = args.out = _new_out(args, True)
    with jsonout.held(out) as buf:
        status = _main_text(args)
    stray = buf.getvalue()
    if status == 0:
        out.finish(stray)
    elif stray:
        sys.stderr.write(stray)
    return status


def _complete(what: list[str]) -> int:
    """`gitfurl cli _complete prefixes`: the prefix names, one per line, for the shell
    completions. Read-only; prints nothing when there is no prefix folder."""
    if what != ["prefixes"]:
        print("error: gitfurl cli _complete knows only 'prefixes'", file=sys.stderr)
        return 2
    from gitfurl.completions import prefix_names

    for name in prefix_names():
        print(name)
    return 0


def _main(args) -> int:
    if args.command == "check":
        return _check_command(args)
    if args.command == "survey":
        return _survey_command(args)
    if args.command == "queue":
        return _queue_command(args)
    if getattr(args, "json", False):
        return _json_main(args)
    return _main_text(args)


def _main_text(args) -> int:
    if args.command == "settings":
        return _games_folder_command(args)
    if args.command == "completions":
        from gitfurl.completions import script

        sys.stdout.write(script(args.shell, build_parser()))
        return 0
    if _changes_something(args):
        from gitfurl.gamesfolder import blocked

        stop = blocked()
        if stop:
            print(f"error: {stop} Nothing was run.", file=sys.stderr)
            return 1
    if args.command in DISC_COMMANDS:
        try:
            image = probe_disc(args.installer)
        except DiscError as exc:
            print(f"error: {exc}. Nothing was run.", file=sys.stderr)
            return 1
        except ValueError as exc:  # a path with an embedded NUL byte, say
            print(f"error: the installer path cannot be used ({exc}). Nothing was run.",
                  file=sys.stderr)
            return 1
        if image is not None:
            if getattr(args, "json", False):
                print(JSON_DISC, file=sys.stderr)
                return 1
            return _on_disc(args, image)
    return _command(args)


DISC_COMMANDS = ("install", "extract", "extract-inno")


def _on_disc(args, image) -> int:
    """Attach a disc image read-only (after approval), run the command on the Setup it
    holds, and detach it afterwards, whatever happens."""
    for line in image.describe():
        print(line)
    if running_as_root():
        print(f"error: {ROOT_MESSAGE}", file=sys.stderr)
        return 1
    if getattr(args, "cleanup", "none") != "none":
        print(f"error: {DISC_REFUSAL}. Nothing was attached or run.", file=sys.stderr)
        return 1
    delete = getattr(args, "delete_image", False)
    if delete:
        # An image chosen through a link is kept (the plan line says so); no early error.
        problem = None if discdelete.through_link(image) else discdelete.place_problem(image)
        if problem:
            print(f"error: --delete-image: {discdelete.shown_name(image)} cannot be deleted: "
                  f"{problem}. Nothing was attached or run.", file=sys.stderr)
            return 1
        print(f"  {discdelete.plan_line(image, args.dry_run)}")
    if not args.yes:
        refused = _confirm("Type 'yes' to attach the disc read-only: ", "Nothing was attached.")
        if refused is not None:
            return refused
    hook = None
    try:
        with AttachedDisc(image) as disc:
            print(f"attached read-only at {plain(disc.mountpoint)} ({disc.device}); "
                  f"Setup on the disc: {plain(disc.setup)}")
            args.installer = str(disc.setup)
            if delete:
                hook = args.disc_delete = _DiscDelete(image, disc, args)
            status = _command(args)
    except DiscError as exc:  # a disc left attached is named, with the commands to remove it
        print(f"error: {exc}.", file=sys.stderr)
        if hook is not None and hook.outcome is None and not args.dry_run:
            print(discdelete.Outcome(False, discdelete.shown_name(image),
                                     "the disc was not detached cleanly").line())
        return 1
    if hook is not None and hook.outcome is None and not args.dry_run:
        print(discdelete.Outcome(False, discdelete.shown_name(image),
                                 "the install did not complete").line())
    print("the disc was unmounted and its loop device removed")
    return status


LINKED_IMAGE = ("this is a link, which gitfurl does not open as a disc image; "
                + discdelete.LINK_REASON)


class _DiscDelete:
    """--delete-image for the disc attached in _on_disc: discdelete.finish() once, at the end
    of the run and before its timeline ends, with the outcome in the timeline, the log and the
    output. It never changes the run's exit status."""

    def __init__(self, image, disc, args):
        self.image, self.disc, self.args = image, disc, args
        self.outcome = None

    def confirm(self, text: str) -> bool:
        print(f"disc image: {plain(self.image.path)}")  # the full path, as the window shows it
        if self.args.yes:  # only together with --delete-image (this object exists only then)
            print(f"{text} yes (--yes with --delete-image)")
            return True
        if not sys.stdin.isatty():
            print(f"{text} No terminal to ask on; the image is kept.")
            return False
        try:
            return input(f"{text} Type 'yes' to delete it (anything else keeps it): ") \
                .strip() == "yes"
        except EOFError:
            return False

    def after(self, tl, success: bool, why: str, log_path=None, prefix=None) -> None:
        if self.outcome is not None or self.args.dry_run:
            return
        try:
            self.outcome = discdelete.finish(self.image, self.disc, success=success,
                                             why_not=why, confirm=self.confirm,
                                             prefixes=[prefix] if prefix is not None else ())
        except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 - a message, never a failure
            self.outcome = discdelete.Outcome(
                False, discdelete.shown_name(self.image),
                "interrupted" if isinstance(exc, KeyboardInterrupt) else f"an error ({exc})")
        line = self.outcome.line()
        print(line)
        if tl is not None:
            tl.add("cleanup", line, "you chose --delete-image for this disc image")
        discdelete.append_log(log_path, line)


def _disc_after(args, tl, success: bool, why: str, log_path=None, prefix=None) -> None:
    hook = getattr(args, "disc_delete", None)
    if hook is not None:
        hook.after(tl, success, why, log_path, prefix)


def _disc_then_end(args, tl, prefix_name: str, what: str, why_end: str, success: bool,
                   why: str, log_path=None, prefix=None) -> None:
    """--delete-image's step (if chosen), then the timeline's end row, which is written even
    if that step fails. The install's exit status is not changed by it."""
    try:
        _disc_after(args, tl, success, why, log_path, prefix)
    finally:
        _end_timeline(tl, prefix_name, what, why_end)


def _disc_lines(args) -> list[str]:
    hook = getattr(args, "disc_delete", None)
    return [discdelete.plan_line(hook.image, args.dry_run)] if hook is not None else []


def _command(args) -> int:
    approved = getattr(args, "approved_queue", None)
    if approved is not None:
        return approved.run(args)
    if getattr(args, "delete_image", False) and getattr(args, "disc_delete", None) is None:
        linked = os.path.islink(os.path.expanduser(args.installer))
        print("error: --delete-image applies only to a disc image (.iso) that gitfurl "
              "attaches" + (f" ({LINKED_IMAGE})" if linked else "") + ". Nothing was run.",
              file=sys.stderr)
        return 1
    if getattr(args, "cleanup", "none") != "none" and \
            on_read_only_mount(Path(args.installer).expanduser()):
        # A Setup on a disc (attached here or mounted some other way): also in a dry run.
        print(f"error: {DISC_REFUSAL}. Nothing was run.", file=sys.stderr)
        return 1
    if args.command == "doctor":  # --json: _json_main, from the same report
        print(format_report(run_doctor()))
        return 0
    if args.command == "prefix":
        return _prefix_command(args)
    if args.command == "extract":
        return _extract_command(args)
    if args.command == "extract-inno":
        return _extract_inno_command(args)
    if args.command == "desktop-entry":
        return _desktop_command(args)
    if args.command == "log":
        return _log_command(args)
    if args.command == "report":
        return _report_command(args)
    try:
        if args.dest is not None:
            from gitfurl.extract import parse_destination

            parse_destination(args.dest)  # refused whatever the route, before anything is read
        installer = validate_installer(args.installer)
        det = detect(installer)  # once; passed on
        links = propose_for(installer) if args.link_names else None
        choice = choose_route(installer, args.prefix or DEFAULT_PREFIX, det, args.route,
                              setup_options=_native_unused(args), links=links,
                              accept_bad_index_crc=args.accept_bad_index_crc,
                              keep_bad_file_crc=args.keep_bad_file_crc, dest=args.dest,
                              verify_md5_list=args.verify_md5_list)
    except ValueError as exc:
        print(f"error: {exc}. Nothing was run.", file=sys.stderr)
        return 1
    out = _out(args)
    out.field("installer", installer)
    out.field("route", choice.route)
    # JSON only; the text's route line names the same methods, each with its status
    out.field("methods", jsonout_methods(*choice.refused_methods()))
    out.field("prefix", args.prefix or DEFAULT_PREFIX)
    if choice.route != ROUTE_NATIVE and args.dest is not None:
        from gitfurl.unattended import DEST_NOT_INNO, is_inno

        if not is_inno(det):  # before any question is asked
            print(f"error: --dest: {DEST_NOT_INNO}. Nothing was run.", file=sys.stderr)
            return 1
    picked = _setup_choices(args, installer, _choices_mode(args, choice))
    if isinstance(picked, int):
        return picked
    if choice.route == ROUTE_NATIVE:
        return _native_install(args, installer, det, choice, links, picked)
    try:
        folders = _setup_plans(args, args.prefix or DEFAULT_PREFIX, det, picked)
    except ValueError as exc:
        print(f"error: {exc}. Nothing was run.", file=sys.stderr)
        return 1
    picked = _with_folder(picked, *folders)
    if args.keep_bad_file_crc:
        out.note("--keep-bad-file-crc does not apply to the Wine/Proton route: Setup runs and "
                 "checks its own files")
    if args.apply_setup_entries:
        out.note("--apply-setup-entries does not apply to the Wine/Proton route: Setup runs and "
                 "writes its own registry entries and shortcuts")
    if not args.dry_run:
        return _real_install(args, det, choice, links, picked, folders)
    try:
        scan_plan = _scan_plan(args, installer)
        plan = build_plan(installer, args.prefix or DEFAULT_PREFIX, runtime=args.runtime,
                          proton_path=args.proton_path, portable=args.portable, scan=scan_plan,
                          memory_limit=not args.no_memory_limit, unattended=folders[0],
                          wizard_folder=folders[1], wine_addons=args.wine_addons,
                          mute_setup=not args.setup_sound)
        portable_lines = _portable_lines(plan, installer, shutil.which("wine") or "wine",
                                         full=True) if args.portable else []
        staging = _staging(args, installer, links, args.prefix or DEFAULT_PREFIX)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if staging is not None:
        plan = staged_plan(plan, staging)
    queued = getattr(args, "queued", False)
    tool = shutil.which(plan.argv[0]) if queued else None
    if tool is not None:
        plan = replace(plan, argv=[tool, *plan.argv[1:]])
    out.note("DRY RUN: nothing was executed, created or changed.")
    out.field("preview", plan.preview(), f"command:     {plan.preview()}")
    out.field("argv", plan.argv)
    out.field("prefix_path", plan.prefix, f"prefix:      {plan.prefix}")
    out.section("games_folder", plan_lines(plan.prefix), indent=" " * 13)
    boot = wineboot_line(plan.runtime, plan.wine_addons)
    if boot and not plan.prefix.is_dir():
        out.section("if_created", [boot], indent="if created:  ")
    out.field("working_dir", plan.cwd, f"working dir: {plan.cwd}")
    out.field("env", dict(plan.setup_overrides()))
    for k, v in plan.setup_overrides().items():
        out.text(f"env:         {k}={v}")
    out.section("desktop", [f"{MENU_LINE} (wineboot and Setup)"], indent="desktop:     ")
    out.section("records", [RECORD_LINE], indent="records:     ")
    out.section("sound", [SOUND_LINE] if plan.mute_setup else [], indent="sound:       ")
    out.section("prerequisites", plan.prerequisites, indent="  - ",
                heading="needed for a real run:")
    out.section("portable", portable_lines)
    out.section("link_names", _link_lines(links, staging))
    out.section("setup_folder", _unattended_lines(plan))
    out.section("setup_choices", picked.lines() if picked else [])
    if plan.unattended is not None:
        out.section("setup_prompts", [_prompt_line(args)])
    folder_stop = _folder_problem(plan)
    if scan_plan is not None:
        out.section("scan", _dry_scan_lines(scan_plan, args.allow_scan_hit and queued)
                    + ["  database date: not checked in a dry run (see 'gitfurl cli doctor')"])
    memory_lines, limit_problem = _memory_lines(plan)
    out.section("memory_limit", memory_lines)
    out.section("detection", describe_detection(det, choice).splitlines())
    pre = measure(installer, plan.prefix, unpacked=setup_unpacked(installer, det, links))
    out.section("preflight", pre.describe().splitlines(), indent="  ",
                heading="preflight (read-only, advisory):")
    if queued:
        for stop in (
            f"{plan.argv[0]} not found on PATH" if tool is None else None,
            f"the prefix does not exist: {plan.prefix}"
            if not plan.prefix.is_dir() and not args.create_prefix else None,
            limit_problem,
        ):
            if stop:
                out.stop(stop, f"a real run would stop now: {stop}")
        args.queue_plan = _QueueInstall(plan, det, choice, scan_plan, tool, staging, picked, pre)
    out.note("Running an installer can expose files the current user can access.")
    out.section("disc", _disc_lines(args))
    if folder_stop:
        out.stop(folder_stop, f"a real run would stop now: {folder_stop}")
    return 0


def _staging(args, installer, links, prefix_name):
    """The staging folder for a Setup run with --link-names and a mapping, else None.
    Raises ValueError when it cannot be used."""
    if links is None or not links.ok:
        return None
    if args.portable:
        raise ValueError("--link-names cannot be combined with --portable: the sandbox does "
                         "not see the staging folder. Use one of them")
    return plan_staging(installer, links, prefix_name)


def _link_lines(links, staging) -> list[str]:
    if staging is not None:
        return staging.describe()
    if links is None:
        return []
    return [*links.lines(), "  Setup runs from the installer's own folder"]


def _setup_plans(args, prefix_name, det, picked=None):
    """(UnattendedPlan or None, WizardFolder or None) for a Setup run: --unattended, --dest
    (passed with /DIR=) and `picked` (setup_choices.Picked, Inno's switches for the answers).
    Uses the detection of the installer's headers. Raises ValueError (UnattendedRefused,
    DestinationRefused)."""
    from gitfurl.unattended import setup_folder_plans

    return setup_folder_plans(prefix_name, det, unattended=args.unattended, dest=args.dest,
                              choices=picked)


def _with_folder(picked, unattended, wizard):
    """`picked` with the install folder the user chose, for the plan's choices section."""
    from dataclasses import replace

    from gitfurl.unattended import folder_of

    target, chosen = folder_of(unattended, wizard)
    return replace(picked, folder=target) if picked is not None and chosen else picked


def _folder_problem(plan) -> str | None:
    """Why the chosen install folder cannot be passed to Setup now (it exists), or None."""
    from gitfurl.unattended import folder_of, setup_folder_problem

    target, chosen = folder_of(plan.unattended, plan.wizard_folder)
    return setup_folder_problem(plan.prefix, target, chosen) if target else None


# ---- Setup's own questions (gitfurl.setup_choices) ------------------------------------------

def _choice_options(command) -> None:
    g = command.add_argument_group(
        "Setup's choices (Inno Setup)", "Answers to the questions Setup's wizard would ask. "
        "Without them a terminal is asked each question; --yes or no terminal takes the "
        "script's defaults. Names not given keep the default; !name deselects")
    g.add_argument("--language", metavar="NAME", help="the setup's language (its [Languages] "
                   "name); on the native route it also leaves out archives the setup's own "
                   "entries mark for other languages")
    g.add_argument("--type", dest="setup_type", metavar="NAME", help="the setup type")
    g.add_argument("--components", metavar="A,!B", help="components to select or deselect")
    g.add_argument("--tasks", metavar="X,!Y", help="tasks to check or uncheck")


def _choices_mode(args, choice) -> str:
    from gitfurl import setup_choices as sc

    if choice.route == ROUTE_NATIVE:
        return sc.MODE_ENTRIES if args.apply_setup_entries else sc.MODE_NATIVE
    return sc.MODE_SWITCHES if args.unattended else sc.MODE_WIZARD


def _setup_choices(args, installer, mode):
    """Setup's questions for this route: asked on the terminal, given as options, or the
    script's defaults; the dry run prints them. Returns a setup_choices.Picked, None (not an
    Inno Setup installer, or nothing to ask) or an exit status."""
    from gitfurl import setup_choices as sc

    if not args.dry_run and not args.prefix:
        return None  # the run stops for the missing --prefix before anything is asked
    try:
        picked = sc.pick(installer, mode, answers=sc.given(args.language, args.setup_type,
                                                           args.components, args.tasks),
                         yes=args.yes, tty=sys.stdin.isatty(), dry_run=args.dry_run)
    except ValueError as exc:
        print(f"error: {exc}. Nothing was run.", file=sys.stderr)
        return 1
    except sc.ChoicesStopped as exc:
        print(f"error: {sc.HEADING}: {exc}. Nothing was run.", file=sys.stderr)
        return 2
    if picked is not None and (args.dry_run or picked.how != "asked"):
        mine = picked.how.startswith("given")
        _out(args).section("setup_choices", [
            f"{sc.HEADING}: the questions, with "
            + ("your answers:" if mine else "the script's defaults:"),
            *picked.choices.lines(picked.choice, "answer" if mine else "default")])
    return picked


def _desktop_command(args) -> int:
    from gitfurl.desktop import DesktopRefused, apply, check, plan_desktop

    if running_as_root():
        print(f"error: {ROOT_MESSAGE}", file=sys.stderr)
        return 1
    try:
        plan = plan_desktop(remove=args.remove)
        lines = plan.describe()
        check(plan)
    except DesktopRefused as exc:
        print(f"error: {exc}. Nothing was changed.", file=sys.stderr)
        return 1
    print("Plan (dry run, nothing changed):" if args.dry_run else "Plan:")
    for line in lines:
        print(f"  {line}")
    if args.dry_run:
        return 0
    if not args.yes:
        refused = _confirm("Type 'yes' to " + ("remove them: " if args.remove
                                               else "write them: "), "Nothing was changed.")
        if refused is not None:
            return refused
    done: list[str] = []
    try:
        apply(plan, done)
    except (DesktopRefused, OSError) as exc:
        what = exc if isinstance(exc, DesktopRefused) else f"{exc.strerror or exc}: " \
            f"{getattr(exc, 'filename', '') or ''}"
        for line in done:
            print(f"already done: {line}")
        print(f"error: {what}" + (". 'gitfurl cli desktop-entry --remove' takes away what "
                                  "was written." if done and not args.remove else
                                  "" if done else ". Nothing was changed."), file=sys.stderr)
        return 1
    for line in done:
        print(line)
    return 0


def _confirm(prompt: str, nothing: str) -> int | None:
    """None when approved (--yes is checked by the caller); otherwise the exit status 2."""
    if not sys.stdin.isatty():
        print("Not approved: no terminal to ask on. Re-run with --yes to approve.")
        return 2
    if input(prompt).strip() != "yes":
        print(f"Not approved. {nothing}")
        return 2
    return None


def _approval_how(args) -> str:
    """How the run was approved, for its timeline: the queue's one approval, --yes or typed."""
    return "queue" if getattr(args, "queued", False) else "yes" if args.yes else "typed"


def _unattended_lines(plan) -> list[str]:
    if plan.unattended is not None:
        return plan.unattended.describe(plan.prefix)
    return plan.wizard_folder.describe(plan.prefix) if plan.wizard_folder is not None else []


def _scan_plan(args, installer):
    """The ClamAV scan plan when --scan is given, else None. Runs nothing. Raises ValueError."""
    if not args.scan:
        if args.allow_scan_hit:
            raise ValueError("--allow-scan-hit only has a meaning together with --scan")
        return None
    from gitfurl.scan import build_scan_plan, find_clamscan

    if not math.isfinite(args.scan_timeout) or args.scan_timeout <= 0:
        raise ValueError("--scan-timeout must be a finite number above 0")
    return build_scan_plan(installer, find_clamscan(), args.scan_timeout)


def _dry_scan_lines(scan_plan, allow_hit):
    from gitfurl.scan import describe_scan_plan

    lines = describe_scan_plan(scan_plan)
    if allow_hit:
        lines[0] = ("Scan first with --allow-scan-hit: a match is allowed. A scan error stops "
                    "the run before anything is run or created.")
    return lines


def _portable_lines(plan, installer, wine: str, full: bool) -> list[str]:
    """Description of a portable run, with the real bwrap argument list. Raises ValueError."""
    import os
    from dataclasses import replace

    from gitfurl.portable import check_portable_supported, describe_portable, find_bwrap

    bwrap = find_bwrap()
    env = dict(os.environ)
    wrapped = replace(plan, argv=[wine, *plan.argv[1:]])
    check_portable_supported(wrapped, bwrap, env, installer)
    return describe_portable(wrapped, bwrap, installer, env, full_argv=full)


def _memory_lines(plan) -> tuple[list[str], str | None]:
    """The memory limit's plan lines and the problem that stops a run (None if none).

    Reads files only (PATH, the user manager's socket, cgroup files, /proc/meminfo)."""
    from gitfurl.memlimit import availability, describe

    return describe(plan.memory_limit, availability() if plan.memory_limit else None)


MEMORY_OFF_HINT = ("Nothing was run. To run without the memory limit, add --no-memory-limit "
                   "(the run can then use all free memory).")


def _prefix_interrupt_message(exc: BaseException) -> str:
    notes = getattr(exc, "notes", None)
    done = "; ".join(notes) if notes else "no cleanup details are available"
    return ("interrupted while creating the prefix. What gitfurl did: " + done
            + ". The prefix folder was kept and may be incomplete.")


def _prefix_delete_command(args) -> int:
    from gitfurl.prefix_delete import DeleteRefused, perform_delete_prefix, plan_delete_prefix

    if not args.dry_run and running_as_root():
        print(f"error: {ROOT_MESSAGE}", file=sys.stderr)
        return 1
    try:
        plan = plan_delete_prefix(args.name)
    except DeleteRefused as exc:
        print(f"error: {exc}. Nothing was deleted.", file=sys.stderr)
        return 1
    print("Plan (dry run, nothing changed):" if args.dry_run else "Plan:")
    for line in plan.describe():
        print(f"  {line}")
    if args.dry_run:
        return 0
    if not args.yes:
        refused = _confirm(f"Type 'yes' to delete the prefix {args.name}: ",
                           "Nothing was deleted.")
        if refused is not None:
            return refused
    try:
        res = perform_delete_prefix(plan, how="yes" if args.yes else "typed")
    except DeleteRefused as exc:
        print(f"error: {exc}. Nothing was deleted.", file=sys.stderr)
        return 1
    for line in res.lines(plan):
        print(line)
    if res.log_path is not None:
        print(f"log: {res.log_path}")
    print(res.headline(plan))
    return 0 if res.folder_gone and not res.left else 1


def _start_command_command(args) -> int:
    """Print the start command for the program chosen for a prefix; nothing is run."""
    from gitfurl import prefixrecord

    try:
        validate_prefix_name(args.name)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    try:
        cmd = prefixrecord.start_command(args.name)
    except prefixrecord.RecordRefused as exc:
        if str(exc) == prefixrecord.NO_PROGRAM:
            print(f"error: {exc} for {args.name}: choose it in the window's Library "
                  "(Program…). Nothing was run.", file=sys.stderr)
            return 2
        print(f"error: {exc}. Nothing was run.", file=sys.stderr)
        return 1
    for note in cmd.notes:
        print(f"note: {note}", file=sys.stderr)
    print(cmd.text())
    return 0


def _prefix_command(args) -> int:
    if args.prefix_command == "delete":
        return _prefix_delete_command(args)
    if args.prefix_command == "start-command":
        return _start_command_command(args)
    if args.prefix_command == "create" and running_as_root():
        print(f"error: {ROOT_MESSAGE}", file=sys.stderr)
        return 1
    if args.prefix_command == "list":
        from gitfurl.gamesfolder import describe, old_note

        names = list_prefixes()
        out = _out(args)
        root, where = prefixes_root(), describe()
        out.field("prefix_root", root, f"prefix root: {root}")
        out.field("games_folder", where, f"games folder: {where}")
        out.field("prefixes", names, "\n".join(names) if names else "(no prefixes)")
        note = old_note()
        if note:
            out.note(note)
        return 0
    try:
        validate_prefix_name(args.name)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.wine_addons and args.runtime != "wine":
        print("error: --wine-addons applies only to the wine runtime (Proton sets up its own "
              "prefix). Nothing was changed.", file=sys.stderr)
        return 1
    try:
        runtime_extra = runtime_env(args.runtime, args.proton_path)
    except ValueError as exc:
        print(f"error: {exc}. Nothing was changed.", file=sys.stderr)
        return 1
    tool = "umu-run" if args.runtime == "proton" else "wine"
    wine = shutil.which(tool)
    if wine is None:
        print(f"error: {tool} not found on PATH; run 'gitfurl doctor'. Nothing was changed.",
              file=sys.stderr)
        return 1
    extra = {**runtime_extra, **wineboot_env(args.runtime, args.wine_addons)}
    plan = plan_create(args.name, wine, extra_env=extra)
    print(f"This will create a new dedicated prefix at {plan['path']}")
    for line in plan_lines(plan["path"]):
        print(line)
    shown = " ".join(f"{k}={v}" for k, v in runtime_extra.items())
    print(f"command: {' '.join(plan['argv'])}  (with WINEPREFIX{' ' + shown if shown else ''} "
          "set for that command only)")
    line = wineboot_line(args.runtime, args.wine_addons)
    if line:
        print(line)
    print(f"{MENU_LINE}.")
    print(f"{RECORD_LINE}.")
    if args.runtime == "proton":
        print("umu-run downloads the Steam Linux Runtime on its first run unless it is already "
              "present (a network download that gitfurl does not make). Use this prefix for "
              "Proton installs (--runtime proton).")
    print("Your existing ~/.wine is not used or changed.")
    if not args.yes:
        if not sys.stdin.isatty():
            print("Not approved: no terminal to ask on. Re-run with --yes to approve.")
            return 2
        if input("Type 'yes' to create it: ").strip() != "yes":
            print("Not approved. Nothing was changed.")
            return 2
    try:
        status = create_prefix(args.name, wine, extra_env=extra,
                               on_saved=lambda w: print(w.line()))
    except FileExistsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt as exc:
        print(_prefix_interrupt_message(exc), file=sys.stderr)
        return 130
    except (RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"error: {exc}" if isinstance(exc, RuntimeError) else
              "error: wine did not finish in time; the prefix directory may be incomplete.",
              file=sys.stderr)
        return 1
    print(f"{tool} exited with status {status}")
    return 0 if status == 0 else 1


def _extract_command(args) -> int:
    """Native extraction: plan, approval, then gitfurl's own FreeArc reader writes the files."""
    from gitfurl.extract import ExtractRefused, extract, plan_extract

    if not args.dry_run and running_as_root():
        print(f"error: {ROOT_MESSAGE}", file=sys.stderr)
        return 1
    try:
        installer = validate_installer(args.installer)
        plan = plan_extract(installer, args.prefix,
                            accept_bad_index_crc=args.accept_bad_index_crc,
                            keep_bad_file_crc=args.keep_bad_file_crc, dest=args.dest,
                            verify_md5_list=args.verify_md5_list)
    except ValueError as exc:  # ExtractRefused is a ValueError
        print(f"error: {exc}. Nothing was written.", file=sys.stderr)
        return 1
    problem = plan.problem()
    out = _out(args)
    for key, value in (("installer", installer), ("route", "native"), ("prefix", args.prefix),
                       ("prefix_path", plan.prefix)):
        out.field(key, value)
    if args.dry_run:
        out.note("DRY RUN: nothing was extracted, created or changed.")
    out.section("plan", plan.describe())
    out.note("Only extract installers you are authorised to use.")
    if args.dry_run:
        if problem:
            out.stop(problem, f"a real extraction would stop now: {problem}")
        return 0
    if problem:
        print(f"error: {problem}. Nothing was written.", file=sys.stderr)
        return 1
    print("Ctrl-C stops the extraction; files already written are kept.")
    if not args.yes:
        refused = _confirm("Type 'yes' to extract the files: ", "Nothing was written.")
        if refused is not None:
            return refused
    try:
        if plan.warnings or plan.keep_bad_file_crc or plan.md5_list is not None:
            # logged, with a timeline
            from gitfurl.route import NativeInstallPlan, RouteChoice, run_native
            from gitfurl.timeline import Timeline, approval_entry, archive_warning_entries

            tl = Timeline()
            archive_warning_entries(tl, plan)
            approval_entry(tl, "yes" if args.yes else "typed")
            choice = RouteChoice("native", "you", (), plan)
            native = NativeInstallPlan(installer, args.prefix, plan.prefix, choice, False)
            try:
                run = run_native(native, timeline=tl)
                kept = run.result.kept_bad if run.result is not None else 0
                tl.end("Extraction ended",
                       f"complete; {kept} files kept with a CRC-32 mismatch" if kept and
                       run.status == 0 else "complete" if run.status == 0 else
                       "stopped" if run.status == 130 else "see the log for errors")
            finally:
                tl.close()
            print(f"log: {run.log_path}")
            for line in run.lines:
                print(line)
            return run.status
        else:
            from datetime import datetime

            from gitfurl.checkfiles import Recorder

            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            record = None
            try:
                log_dir = logs_root()
                log_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
                record = Recorder(log_dir / f"{args.prefix}-{stamp}", args.prefix, plan.prefix)
            except OSError as exc:
                print(f"note: the file record could not be written ({exc.strerror or exc}); "
                      "Check files will have no record of this unpack")
            result = extract(plan, record=record)
            if record is not None:
                print(record.log_line())
    except ExtractRefused as exc:
        print(f"error: {exc}. {exc.outcome()}", file=sys.stderr)
        return 1
    for line in result.lines():
        print(line)
    if result.stopped:
        return 130
    return 0 if result.ok else 1


def _extract_inno_command(args) -> int:
    """Inno Setup's own files: plan, approval, then gitfurl's own reader writes them."""
    from gitfurl.extract import ExtractRefused
    from gitfurl.inno import extract_inno_files, plan_inno_extract

    if not args.dry_run and running_as_root():
        print(f"error: {ROOT_MESSAGE}", file=sys.stderr)
        return 1
    from gitfurl.setup_choices import MODE_FILES

    try:
        installer = validate_installer(args.installer)
        picked = _setup_choices(args, installer, MODE_FILES)
        if isinstance(picked, int):
            return picked
        plan = plan_inno_extract(installer, args.prefix,
                                 choice=picked.entry_choice() if picked else None)
    except ValueError as exc:  # ExtractRefused is a ValueError
        print(f"error: {exc}. Nothing was written.", file=sys.stderr)
        return 1
    problem = plan.problem()
    out = _out(args)
    for key, value in (("installer", installer), ("route", "inno-files"),
                       ("prefix", args.prefix), ("prefix_path", plan.prefix)):
        out.field(key, value)
    if args.dry_run:
        out.note("DRY RUN: nothing was extracted, created or changed.")
    out.section("plan", plan.describe())
    out.section("setup_choices", picked.lines() if picked else [])
    out.note("Only extract installers you are authorised to use.")
    if args.dry_run:
        if problem:
            out.stop(problem, f"a real extraction would stop now: {problem}")
        return 0
    if problem:
        print(f"error: {problem}. Nothing was written.", file=sys.stderr)
        return 1
    print("Ctrl-C stops the extraction; files already written and checked are kept.")
    if not args.yes:
        if not sys.stdin.isatty():
            print("Not approved: no terminal to ask on. Re-run with --yes to approve.")
            return 2
        if input("Type 'yes' to extract the files: ").strip() != "yes":
            print("Not approved. Nothing was written.")
            return 2
    try:
        result = extract_inno_files(plan)
    except ExtractRefused as exc:
        print(f"error: {exc}. {exc.outcome()}", file=sys.stderr)
        return 1
    for line in result.lines():
        print(line)
    if result.stopped:
        return 130
    return 0 if result.ok else 1


def _real_install(args, det, choice, links=None, picked=None, folders=(None, None)) -> int:
    if running_as_root():
        print(f"error: {ROOT_MESSAGE}", file=sys.stderr)
        return 1
    if not args.prefix:
        print("error: a real run needs an explicit --prefix NAME (see 'gitfurl prefix list').",
              file=sys.stderr)
        return 1
    try:
        installer = validate_installer(args.installer)
        scan_plan = _scan_plan(args, installer)
        plan = build_plan(installer, args.prefix, runtime=args.runtime,
                          proton_path=args.proton_path, portable=args.portable, scan=scan_plan,
                          memory_limit=not args.no_memory_limit, unattended=folders[0],
                          wizard_folder=folders[1], wine_addons=args.wine_addons,
                          mute_setup=not args.setup_sound)
        if args.portable and args.runtime != "wine":
            raise ValueError("portable install is only supported with the wine runtime")
        staging = _staging(args, installer, links, args.prefix)
        if staging is not None:
            plan = staged_plan(plan, staging)
    except ValueError as exc:
        print(f"error: {exc}. Nothing was run.", file=sys.stderr)
        return 1
    tool = "umu-run" if args.runtime == "proton" else "wine"
    wine = shutil.which(tool)
    if wine is None:
        print(f"error: {tool} not found on PATH; run 'gitfurl cli doctor'. Nothing was run.",
              file=sys.stderr)
        return 1
    portable_lines: list[str] = []
    if args.portable:
        try:
            portable_lines = _portable_lines(plan, installer, wine, full=True)
        except ValueError as exc:
            print(f"error: {exc}. Nothing was run.", file=sys.stderr)
            return 1
    missing = not plan.prefix.is_dir()
    if missing and not args.create_prefix:
        print(f"error: prefix does not exist: {plan.prefix}. Create it first with "
              f"'gitfurl prefix create {args.prefix}'. Nothing was run. Or add --create-prefix.", file=sys.stderr)
        return 1
    folder_stop = _folder_problem(plan)
    if folder_stop:
        print(f"error: {folder_stop}. Nothing was run.", file=sys.stderr)
        return 1
    try:
        if args.wine_debug:
            validate_wine_debug(args.wine_debug)
        if args.progress_interval <= 0:
            raise ValueError("--progress-interval must be above 0")
        if args.stall_after is not None and args.stall_after <= 0:
            raise ValueError("--stall-after must be above 0")
        if args.setup_answer and plan.unattended is None:
            raise ValueError("--setup-answer needs --unattended (only then does gitfurl read "
                             "Setup's log, where its message boxes are written)")
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    try:
        clean = plan_cleanup(installer, args.cleanup,
                             [plan.prefix, *protected_roots(), logs_root()])
    except ValueError as exc:
        print(f"error: {exc}. Nothing was run.", file=sys.stderr)
        return 1
    memory_lines, limit_problem = _memory_lines(plan)
    if limit_problem:
        for line in memory_lines:
            print(line)
        print(f"error: {limit_problem}. {MEMORY_OFF_HINT}", file=sys.stderr)
        return 2
    print(f"About to run: {plan.preview()}")
    print(f"prefix: {plan.prefix}" + (" (will be created first)" if missing else ""))
    for line in plan_lines(plan.prefix):
        print(line)
    boot = wineboot_line(plan.runtime, plan.wine_addons) if missing else None
    if boot:
        print(boot)
    print(f"{MENU_LINE}.")
    if plan.mute_setup:
        print(f"{SOUND_LINE}.")
    if args.portable:
        for line in portable_lines:
            print(line)
    else:
        print("Wine prefixes are not sandboxes: the installer can reach files you can reach.")
    for line in _link_lines(links, staging):
        print(line)
    for line in _unattended_lines(plan) + (picked.lines() if picked else []):
        print(line)
    if plan.unattended is not None:
        print(_prompt_line(args))
    for line in memory_lines:
        print(line)
    print("Only run installers you are authorised to use and have chosen to trust.")
    for line in describe_detection(det, choice).splitlines():
        print(line)
    print("preflight (read-only, advisory):")
    for line in measure(installer, plan.prefix,
                        unpacked=setup_unpacked(installer, det, links)).describe().splitlines():
        print(f"  {line}")
    if scan_plan is not None:
        from gitfurl.scan import database_info, describe_scan_plan

        # A bounded version probe (as doctor runs), for the database date. The scan itself
        # runs only after approval.
        for line in describe_scan_plan(scan_plan, database_info(scan_plan.clamscan)):
            print(line)
        print("The scan runs first, after you approve. A match stops the run"
              + (" unless --allow-scan-hit is given" if args.allow_scan_hit else "")
              + "; a scan error always stops it and is never overridden (also when a "
              "signature matched in a scan that had an error).")
    print("Ctrl-C stops this run gracefully (see docs/user-guide.md for what it leaves behind).")
    if args.cleanup != "none":
        print("After the installer exits with status 0, " + clean.describe())
    for line in _disc_lines(args):
        print(line)
    tl = _new_timeline(args, det, choice, plan.prefix, not missing, args.create_prefix,
                       picked=picked)
    if not args.yes:
        refused = _confirm("Type 'yes' to run the installer: ", "Nothing was run.")
        if refused is not None:
            return refused
    approval_entry(tl, _approval_how(args))
    return _run_setup_install(args, plan, staging, wine, picked, tl, clean,
                              args.create_prefix)


def _run_setup_install(args, plan, staging, wine, picked, tl, clean, create_prefix):
    control = RunControl()
    try:
        options = RunOptions(timeline=tl,
            on_progress=(lambda smp: print(wine_progress_text(smp, sys.stdout.isatty()),
                                           flush=True)) if args.progress else None,
            progress_interval=args.progress_interval,
            detailed_log=args.detailed_log, wine_debug=args.wine_debug, control=control,
            stall_after_s=args.stall_after,
            on_note=(lambda note: print(f"[note] {note}", flush=True)),
            on_prompt=TerminalPrompts(args.setup_answer, tty=sys.stdin.isatty())
            if plan.unattended is not None else None,
            allow_scan_hit=args.allow_scan_hit,
            choices_line=picked.record() if picked is not None and picked.applied else None)
        result = run_staged(staging, lambda: run_tracked(
            plan, wine, create_prefix, args.show_changes or args.find_exe, options=options),
            on_line=lambda line: print(line, flush=True))
        status, log_path, changes = result
    except MemoryLimitError as exc:
        _disc_then_end(args, tl, args.prefix, "Not run: the memory limit could not be used",
                       str(exc), False, "the installer was not run")
        print(f"error: {exc}. {MEMORY_OFF_HINT}", file=sys.stderr)
        return 2
    except (RuntimeError, ValueError) as exc:
        _disc_then_end(args, tl, args.prefix, "Failed", str(exc), False, "the run failed")
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt as exc:
        _disc_then_end(args, tl, args.prefix, "Interrupted (Ctrl-C)",
                       "the run was not completed; see the log", False,
                       "the run was interrupted")
        if getattr(exc, "scan_interrupted", False):
            print("interrupted during the ClamAV scan. " + "; ".join(exc.notes) + ". Nothing "
                  "was run or created.", file=sys.stderr)
        elif hasattr(exc, "notes"):  # interrupted while the prefix was being created
            print(_prefix_interrupt_message(exc), file=sys.stderr)
            print("The installer was not started.", file=sys.stderr)
        else:
            print("interrupted; the installer may still be running or half-finished.",
                  file=sys.stderr)
        return 130
    _print_what(summary.wine(result, args.prefix, control.cancelled, _unattended_target(plan),
                             changes=changes, entries=tl.entries()))
    if control.cancelled:
        print("The run was cancelled, not completed.")
        if describe_result(result):
            print(describe_result(result))
        print(CANCEL_REMAINS)
        _print_hints(result, plan.prefix)
        for note in control.notes:
            print(f"note: {note}")
        if args.cleanup != "none":
            print("cleanup: skipped, the run was cancelled")
            tl.add("cleanup", "Cleanup skipped", "the run was cancelled")
        _disc_then_end(args, tl, args.prefix, "Cancelled.", "the run was stopped, not completed",
                       False, "the run was stopped", log_path, plan.prefix)
        if args.detailed_log:
            print(f"event log: {Path(log_path).with_suffix('.events.jsonl')}")
        print(f"local log: {log_path} (may contain your username and local paths)")
        if tl.path is not None:
            print(f"timeline: {tl.path}")
        sys.stdout.flush()
        return CANCELLED_STATUS
    print(f"installer exited with status {status}")
    if describe_result(result):
        print(describe_result(result))
    _print_hints(result, plan.prefix)
    if args.cleanup != "none":
        if status == 0:
            deleted, problems = perform_cleanup(clean, status)
            print(f"cleanup: deleted {deleted} file(s)")
            for item in problems:
                print(f"cleanup problem: {item}", file=sys.stderr)
            _cleanup_entry(tl, deleted, problems)
        else:
            print("cleanup: skipped, the installer did not exit with status 0")
            tl.add("cleanup", "Cleanup skipped", "the installer did not exit with status 0")
    _disc_then_end(args, tl, args.prefix, f"Installer exited with status {status}",
                   "0 usually means it finished" if status == 0 else
                   "a non-zero status does not say why; read the log",
                   status == 0 and not control.cancelled,
                   f"the installer exited with status {status}", log_path, plan.prefix)
    if changes is not None:
        if args.show_changes:
            print(changes.describe())
            if args.portable:
                print("Portable run: this report covers the checked places only; it says "
                      "nothing about places gitfurl did not check.")
        if args.find_exe:
            print(changes.describe_executables(plan.prefix))
    if args.detailed_log:
        print(f"event log: {Path(log_path).with_suffix('.events.jsonl')}")
    print(f"local log: {log_path} (may contain your username and local paths)")
    if tl.path is not None:
        print(f"timeline: {tl.path}")
    if status != 0:
        print("A non-zero status does not by itself say why it failed; read the log.")
    sys.stdout.flush()
    return 0 if status == 0 else 1


def _print_hints(result, prefix) -> None:
    """After a failed or stopped Setup run: what probably went wrong (gitfurl.hints), read
    from the run's logs. Advice only; nothing changes."""
    from gitfurl import hints

    found = hints.for_result(result, prefix)
    if found:
        print(f"{hints.TITLE} (read from this run's logs; hints only):")
        for line in hints.lines(found, details=True):
            print(f"  {line}")


def _prompt_line(args) -> str:
    """What happens when Setup shows one of its own message boxes (the plan's line)."""
    if args.setup_answer:
        how = f"they are answered in order with {', '.join(args.setup_answer)} (--setup-answer)"
    elif sys.stdin.isatty():
        how = "gitfurl asks you here and sends your answer to Setup's window"
    else:
        how = "gitfurl only reports them (no terminal to ask; see --setup-answer)"
    return ("Setup's own message boxes (read from its log after 5 s of waiting): " + how
            + "; nothing is answered without you. Sending needs xdotool and a display")


def _native_unused(args) -> list[str]:
    """Options the user set that only a Setup run uses. With --route auto they choose the
    Wine/Proton route; with --route native the plan lists them as not applying."""
    out = []
    for flag, on in (("--portable", args.portable), ("--unattended", args.unattended),
                     ("--wine-debug", bool(args.wine_debug)),
                     ("--show-changes", args.show_changes),
                     ("--runtime proton", args.runtime == "proton")):
        if on:
            out.append(flag)
    return out


def _native_install(args, installer, det, choice, links=None, picked=None) -> int:
    """The native route: Setup is not run; gitfurl unpacks the archives itself after one
    approval of the whole plan (scan, prefix creation, unpack, listings, cleanup)."""
    from gitfurl.route import NativeInstallPlan, native_language, native_stops

    dry = args.dry_run
    if not dry and running_as_root():
        print(f"error: {ROOT_MESSAGE}", file=sys.stderr)
        return 1
    if not dry and not args.prefix:
        print("error: a real run needs an explicit --prefix NAME (see 'gitfurl prefix list').",
              file=sys.stderr)
        return 1
    # the chosen language leaves out archives the setup's own entries mark for others
    choice = native_language(choice, picked)
    xplan = choice.extract
    prefix_name = xplan.prefix_name
    try:
        if args.progress_interval <= 0:
            raise ValueError("--progress-interval must be above 0")
        scan_plan = _scan_plan(args, installer)
        clean = plan_cleanup(installer, args.cleanup,
                             [xplan.prefix, xplan.dest, *protected_roots(), logs_root()])
    except ValueError as exc:
        print(f"error: {exc}. Nothing was run.", file=sys.stderr)
        return 1
    missing = not xplan.prefix.is_dir()
    create = missing and args.create_prefix
    wine = shutil.which("wine") if create else None
    memory_lines: list[str] = []
    scope_problem = None
    if create:
        from gitfurl.memlimit import availability
        from gitfurl.memlimit import describe as describe_memory

        enabled = not args.no_memory_limit
        memory_lines, scope_problem = describe_memory(enabled,
                                                      availability() if enabled else None)
        memory_lines = [f"for the prefix creation: {ln}" if i == 0 else ln
                        for i, ln in enumerate(memory_lines)]
    stops = native_stops(xplan, missing=missing, create_ok=args.create_prefix, wine=wine,
                         scope_problem=scope_problem, memory_check=not args.no_memory_limit)
    stop = {s.kind: s.detail for s in stops}
    if not dry and "no_prefix" in stop:
        print(f"error: prefix does not exist: {xplan.prefix}. Create it first with "
              f"'gitfurl prefix create {prefix_name}', or add --create-prefix. Nothing was run.",
              file=sys.stderr)
        return 1
    if not dry and "no_wine" in stop:
        print("error: wine not found on PATH; it is needed to create the prefix. Run 'gitfurl "
              "cli doctor'. Nothing was run.", file=sys.stderr)
        return 1
    if not dry and "scope" in stop:
        for line in memory_lines:
            print(line)
        print(f"error: {scope_problem}. {MEMORY_OFF_HINT}", file=sys.stderr)
        return 2
    scan_lines: list[str] = []
    if scan_plan is not None:
        from gitfurl.scan import database_info, describe_scan_plan

        scan_lines = (_dry_scan_lines(scan_plan, args.allow_scan_hit
                                     and getattr(args, "queued", False)) if dry else
                      describe_scan_plan(scan_plan, database_info(scan_plan.clamscan)))
    if picked is not None and xplan.dest_chosen:
        from dataclasses import replace

        picked = replace(picked, folder=xplan.target)
    entries = None
    if args.apply_setup_entries:
        from gitfurl.setup_entries import plan_setup_entries

        entries = plan_setup_entries(installer, xplan,
                                     choice=picked.entry_choice() if picked else None)
    plan = NativeInstallPlan(installer, prefix_name, xplan.prefix, choice, create, wine,
                             scan_lines,
                             clean.describe() if args.cleanup != "none" else None,
                             _native_unused(args), memory_check=not args.no_memory_limit,
                             setup_entries=entries, choices=picked)
    out = _out(args)
    out.field("prefix_path", xplan.prefix)
    if dry:
        out.note("DRY RUN: nothing was executed, created or changed.")
    plan_lines = plan.describe()
    if dry and args.allow_scan_hit and getattr(args, "queued", False):
        plan_lines = [line.replace("a match or a scan error stops the run",
                                   "a scan error stops the run") for line in plan_lines]
    out.section("plan", plan_lines)
    out.section("disc", _disc_lines(args))
    if args.wine_addons:
        out.note("--wine-addons does not apply to the native route: its wineboot always runs "
                 "without Wine's Mono and Gecko dialogs (the unpack needs neither)")
    if args.stall_after is not None:
        out.note("--stall-after does not apply to the native route: Setup is not run, and the "
                 "unpack prints its own progress (Ctrl-C stops it)")
    if getattr(args, "setup_sound", False):
        out.note("--setup-sound does not apply to the native route: Setup is not run")
    if links is not None and not links.ok:
        out.section("link_names", links.lines())
    elif links is not None:
        out.note("--link-names: no staging folder is needed on the native route; gitfurl "
                 "reads the archives under their own names")
    out.section("memory_limit", memory_lines)
    out.section("detection", describe_detection(det, choice).splitlines())
    out.section("preflight", measure(installer, xplan.prefix).describe().splitlines(),
                indent="  ", heading="preflight (read-only, advisory):")
    out.note("Only unpack installers you are authorised to use.")
    problem, mem_problem = stop.get("space"), stop.get("memory")
    if dry:
        dry_text = {
            "no_prefix": lambda d: (f"the prefix does not exist: {d} (add --create-prefix, or "
                                    "create it first)"),
            "no_wine": lambda d: "wine not found on PATH; it is needed to create the prefix",
            "scope": lambda d: (f"{d} (for the prefix creation; add --no-memory-limit to "
                                "create it without the memory limit)"),
            "space": lambda d: d,
            "memory": lambda d: f"{d} (add --no-memory-limit to unpack anyway)",
        }
        for s in stops:
            out.stop(dry_text[s.kind](s.detail),
                     f"a real run would stop now: {dry_text[s.kind](s.detail)}")
        if getattr(args, "queued", False):
            args.queue_plan = _QueueInstall(plan, det, choice, scan_plan, wine)
        return 0
    if problem:
        print(f"error: {problem}. " + ("Nothing was run or created." if create else
                                       "Nothing was written."), file=sys.stderr)
        return 1
    if mem_problem:
        print(f"error: {mem_problem}. Nothing was run or written. To unpack without this "
              "check, add --no-memory-limit (the unpack can then use all free memory).",
              file=sys.stderr)
        return 2
    print("Ctrl-C stops the unpack; files already written are kept and nothing is deleted.")
    tl = _new_timeline(args, det, choice, xplan.prefix, not missing, args.create_prefix,
                       xplan.target, picked)
    if not args.yes:
        refused = _confirm("Type 'yes' to unpack the files" + (
            " and add the setup entries listed above" if entries is not None else "") + ": ",
            "Nothing was run or written.")
        if refused is not None:
            return refused
    return _run_native_install(args, plan, scan_plan, clean, tl)


def _run_native_install(args, plan, scan_plan, clean, tl):
    approval_entry(tl, _approval_how(args))
    status = None
    try:
        status = _native_steps(args, plan, plan.extract, scan_plan, clean, plan.create_prefix, tl)
    finally:
        # A run that ended before the unpack's result (a scan stop, the prefix creation
        # failed, an error): the image is kept. After a result, _native_steps has already
        # decided (then a no-op). The timeline ends either way.
        _disc_then_end(args, tl, plan.prefix_name, NATIVE_HEADLINES.get(status, "Not unpacked."), "",
                       False, "the unpack did not complete")
    return status


def _native_steps(args, plan, xplan, scan_plan, clean, create, tl) -> int:
    """The approved native run: scan, prefix creation, unpack, cleanup."""
    from gitfurl.extract import ExtractRefused
    from gitfurl.route import native_prefix_create, run_native

    scan_summary = None
    if scan_plan is not None:
        from gitfurl.scan import decide, run_scan

        try:
            proceed, scan_summary = decide(run_scan(scan_plan), args.allow_scan_hit)
        except KeyboardInterrupt:
            print("interrupted during the ClamAV scan. Nothing was run or created.",
                  file=sys.stderr)
            return 130
        if not proceed:
            tl.add("note", "The ClamAV scan stopped the run", scan_summary)
            print(f"error: {scan_summary}", file=sys.stderr)
            return 1
        tl.add("note", "ClamAV scan passed", scan_summary)
        print(f"[note] {scan_summary}", flush=True)
    if create:
        tl.add("prefix", "Creating the prefix with wineboot",
               "it does not exist yet; Wine's Mono and Gecko dialogs are off for this command")
        from gitfurl.memlimit import MemoryLimitError as _MemErr

        try:
            status = native_prefix_create(plan, not args.no_memory_limit)
        except _MemErr as exc:
            print(f"error: {exc}. {MEMORY_OFF_HINT}", file=sys.stderr)
            return 2
        except FileExistsError as exc:
            print(f"error: {exc}. Nothing was unpacked.", file=sys.stderr)
            return 1
        except KeyboardInterrupt as exc:
            print(_prefix_interrupt_message(exc), file=sys.stderr)
            print("Nothing was unpacked.", file=sys.stderr)
            return 130
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            print(f"error: {exc}" if isinstance(exc, RuntimeError) else
                  "error: wine did not finish in time; the prefix directory may be incomplete.",
                  file=sys.stderr)
            print("Nothing was unpacked.", file=sys.stderr)
            return 1
        if status != 0:
            tl.add("prefix", f"Creating the prefix failed (wine exited {status})",
                   "so nothing was unpacked")
            print(f"error: creating the prefix failed (wine exited {status}). Nothing was "
                  "unpacked.", file=sys.stderr)
            return 1
        tl.add("prefix", "Prefix created", "wineboot exited with status 0")
        problem = xplan.problem()
        if problem:
            print(f"error: {problem}. The prefix was created; nothing was written in it.",
                  file=sys.stderr)
            return 1
    try:
        with CliProgress(args.progress, args.progress_interval) as live:
            res = run_native(plan, detailed_log=args.detailed_log,
                             progress_interval=args.progress_interval,
                             scan_summary=scan_summary, timeline=tl, **live.kwargs())
    except ExtractRefused as exc:
        tl.add("note", "The unpack did not start", f"{exc}. {exc.outcome()}")
        print(f"error: {exc}. {exc.outcome()}", file=sys.stderr)
        return 1
    except KeyboardInterrupt as exc:
        if getattr(exc, "unpack_started", False):
            print(f"interrupted during the unpack; files already written in {xplan.dest} are "
                  "kept and nothing was deleted. The unpack's result was not recorded.",
                  file=sys.stderr)
        else:
            print("interrupted before any file was written; nothing was deleted.",
                  file=sys.stderr)
        return 130
    _print_what(summary.native(res.status, res.result, xplan.target, args.prefix, tl.entries()))
    for line in res.lines:
        print(line)
    if args.cleanup != "none":
        if res.status == 0 and res.result.kept_bad:
            print("cleanup: skipped, files whose CRC-32 does not match were kept")
            tl.add("cleanup", "Cleanup skipped", "files whose CRC-32 does not match were kept "
                   "(--keep-bad-file-crc), so the installer stays")
        elif res.status == 0:
            deleted, problems = perform_cleanup(clean, 0)
            print(f"cleanup: deleted {deleted} file(s)")
            for item in problems:
                print(f"cleanup problem: {item}", file=sys.stderr)
            _cleanup_entry(tl, deleted, problems)
        else:
            print("cleanup: skipped, the unpack did not complete")
            tl.add("cleanup", "Cleanup skipped", "the unpack did not complete")
    _disc_after(args, tl, *discdelete.native_success(res), res.log_path, xplan.prefix)
    if res.events_path is not None:
        print(f"event log: {res.events_path}")
    print(f"local log: {res.log_path} (may contain your username and local paths)")
    if tl.path is not None:
        print(f"timeline: {tl.path}")
    sys.stdout.flush()
    return res.status


def _unattended_target(plan) -> str | None:
    return plan.unattended.target if plan.unattended is not None else None


def _print_what(result) -> None:
    """What happened, in one to three plain lines, before the detailed result."""
    for line in result.lines():
        print(line)
    print()


# ---- the timeline (gitfurl.timeline) --------------------------------------------------------

NATIVE_HEADLINES = {0: "Unpacked (Setup was not run).",
                    130: "Stopped. Files already written are kept; nothing was deleted.",
                    1: "The unpack ended with an error, or did not start."}


def _new_timeline(args, det, choice, prefix: Path, exists: bool, create: bool, target=None,
                  picked=None):
    from gitfurl.timeline import Timeline, choices_entry, plan_entries

    tl = Timeline(on_line=(lambda line: print(f"[timeline] {line}", flush=True))
                  if getattr(args, "timeline", False) else None)
    plan_entries(tl, det, choice, prefix, exists, create, target,
                 bool(getattr(args, "apply_setup_entries", False)))
    choices_entry(tl, picked)
    return tl


def _end_timeline(tl, prefix_name: str, what: str, why: str = "") -> None:
    """The outcome row; the file is made now when the run made no log of its own."""
    tl.save(logs_root(), prefix_name)
    tl.end(what, why)


def _cleanup_entry(tl, deleted: int, problems) -> None:
    tl.add("cleanup", f"Cleanup: deleted {deleted} file(s)"
           + (f", {len(problems)} problem(s)" if problems else ""),
           "the run completed and you chose to delete the installer afterwards")


def _check_command(args) -> int:
    """Check files: re-read the files the native route wrote and compare them with gitfurl's
    record (gitfurl.checkfiles). Reads files only; Ctrl-C stops it (status 130)."""
    from gitfurl import checkfiles, jsonout

    try:
        validate_prefix_name(args.prefix)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if not args.json:
        print(f"Checking the files gitfurl wrote into {args.prefix} (read-only; Ctrl-C stops)")
    res = checkfiles.check(args.prefix)
    if res.error:
        print(f"error: {res.error}", file=sys.stderr)
        return res.status
    if args.json:
        jsonout.write(checkfiles.data(res))
        return res.status
    print(res.summary())
    for line in res.lines():
        print(line)
    return res.status


SURVEY_JSON_IMAGES = ("error: --images with --json needs --yes: attaching the disc images "
                      "needs your approval, and stdout carries only the JSON. Nothing was "
                      "attached or read.")


def _survey_command(args) -> int:
    """Survey a folder of installers with the dry run's own planning (gitfurl.survey): reads
    files only, unless --images attaches disc images read-only after approval. Exit 0 when
    the survey completes, also with rows that could not be read."""
    from gitfurl import jsonout, survey

    def waiting(note):
        print(survey.escaped(note), file=sys.stderr)

    try:
        found = survey.find(args.folder, args.depth)
        refused = _survey_approval(args, found)
        if refused is not None:
            return refused
        progress = None
        if sys.stderr.isatty():
            def progress(done, total):
                print(f"\rsurvey: {done} of {total}", end="" if done < total else "\n",
                      file=sys.stderr, flush=True)
        res = survey.run(args.folder, depth=args.depth, images=args.images, found=found,
                         on_progress=progress, on_wait=waiting)
        if _survey_wait_late(res.pending):
            return 130
    except survey.SurveyError as exc:
        print(f"error: {exc}. Nothing was read.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped (Ctrl-C).", file=sys.stderr)
        _survey_wait_late(survey.late_detaches())
        return 130
    except DiscError as exc:
        print(f"error: {survey.escaped(str(exc))}.", file=sys.stderr)
        return 1
    if args.json:
        jsonout.write(survey.data(res))
    else:
        sys.stdout.write(survey.text(res))
    return int(res.failed_to_detach)


def _survey_approval(args, found) -> int | None:
    from gitfurl import survey

    if args.images and found.images:
        if running_as_root():
            print(f"error: {ROOT_MESSAGE}", file=sys.stderr)
            return 1
        if args.json and not args.yes:
            print(SURVEY_JSON_IMAGES, file=sys.stderr)
            return 1
        lead, lines = survey.images_plan(found)
        shown = sys.stderr if args.json else sys.stdout
        print(lead, file=shown)
        for line in lines:
            print(f"  {line}", file=shown)
        if not args.yes:
            return _confirm("Type 'yes' to attach the disc images read-only: ",
                            "Nothing was attached or read.")
    return None


def _survey_wait_late(late) -> bool:
    """Disc images still attached because their planning still runs: say so, wait for each
    planning to end, then say how the detach went. Return whether Ctrl-C arrived while waiting."""
    from gitfurl.procgroup import SigintGuard
    from gitfurl.survey import escaped

    with SigintGuard() as guard:
        for d in late:
            if not d.done:
                print(escaped(d.line()), file=sys.stderr)
                print("Waiting for that planning to end before exiting.", file=sys.stderr)
            d.wait()
            print(escaped(d.line()), file=sys.stderr)
    if guard.hits:
        print("Stopped (Ctrl-C).", file=sys.stderr)
    return bool(guard.hits)


def _log_command(args) -> int:
    """Print a prefix's latest timeline, or list the timelines kept. Reads files only."""
    from gitfurl.timeline import kept, latest, read_text

    if args.prefix is not None:
        try:
            validate_prefix_name(args.prefix)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    root = logs_root()
    if args.all:
        found = kept(root, args.prefix)
        if not found:
            print(f"no timelines kept in {root}" + (f" for {args.prefix}" if args.prefix else ""))
            return 0
        for path in found:
            try:
                size = path.stat().st_size
            except OSError:
                continue
            print(f"{path}  ({size} bytes)")
        return 0
    if args.prefix is None:
        print("error: name a prefix (or use --all to list every timeline kept)", file=sys.stderr)
        return 1
    path = latest(root, args.prefix)
    if path is None:
        print(f"no timeline for {args.prefix} in {root} (a run writes one next to its log)")
        return 1
    try:
        text = read_text(path)
    except OSError as exc:
        print(f"error: {path} could not be read ({exc.strerror or exc})", file=sys.stderr)
        return 1
    print(f"timeline: {path}")
    print(text)
    return 0


def _report_command(args) -> int:
    """A scrubbed support report, printed or written to a new file. Sends nothing."""
    from gitfurl import report

    if (args.prefix is None) == (args.log is None):
        print("error: name a prefix, or give a file with --log (not both)", file=sys.stderr)
        return 1
    try:
        wine, umu = report.probe_wine()
        rep = report.build_report(Path(args.log) if args.log else args.prefix,
                                  run=args.run, all_runs=args.all_runs,
                                  exact_sizes=args.exact_sizes, wine_version=wine, umu=umu)
    except (report.ReportRefused, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if args.output:
        try:
            report.write_report(Path(args.output), rep.text)
        except FileExistsError:
            print(f"error: {args.output} exists (or is a link); nothing was written. Name a "
                  "new file", file=sys.stderr)
            return 1
        except OSError as exc:
            print(f"error: {args.output} could not be written ({exc.strerror or exc})",
                  file=sys.stderr)
            return 1
        print(f"support report written to {args.output} (mode 0600). Check it before you "
              "share it; nothing was sent anywhere.")
        if args.show_removed:
            print("\n".join(rep.removed_lines()))
        return 0
    sys.stdout.write(rep.text)
    if args.show_removed:
        print("\n".join(rep.removed_lines()), file=sys.stderr)
    return 0


# ---- gitfurl cli queue: several installers, one approval (gitfurl.batch) --------------------

QUEUE_SCHEMA = "gitfurl.queue/1"
QUEUE_KEYS = ("schema", "dry_run", "keep_going", "entries", "refused", "notes")
QUEUE_ENTRY_KEYS = ("index", "installer", "prefix", "route", "summary", "plan")
QUEUE_FLAGS = ("create_prefix", "wine_addons", "no_memory_limit", "progress", "timeline",
               "detailed_log", "scan", "allow_scan_hit")
QUEUE_REFUSED = 2
DRY_RUN_LINE = "DRY RUN: nothing was executed, created or changed."
QUEUE_JSON_REAL_RUN = ("error: --json works only with --dry-run: a real queue asks for your "
                       "approval on the terminal and prints its progress as text. Nothing was "
                       "run.")


def _queue_refused(lines) -> int:
    for line in lines:
        print(f"error: {line}", file=sys.stderr)
    print("The queue was refused. Nothing was run.", file=sys.stderr)
    return QUEUE_REFUSED


def _queue_entries(args):
    """The batch.Entry list from the command line: each installer with its prefix (given in
    order with --prefix, or named after the setup as the window names it). Raises
    batch.QueueRefused; reads headers only."""
    from gitfurl import batch

    if args.prefix and len(args.prefix) != len(args.installers):
        raise batch.QueueRefused(
            f"--prefix was given {len(args.prefix)} time(s) for {len(args.installers)} "
            "installer(s); give it once per installer, in order, or not at all")
    entries = []
    for i, path in enumerate(args.installers):
        try:
            image = probe_disc(path)
            if image is None:
                installer = validate_installer(path)
                name = validate_prefix_name(args.prefix[i]) if args.prefix else \
                    batch.derive_prefix(installer, prefixes_root())
        except ValueError as exc:  # also DiscError
            raise batch.QueueRefused(f"{path}: {exc}") from exc
        if image is not None:
            raise batch.QueueRefused(
                f"{path}: a disc image is not taken in a queue (attaching it needs its own "
                "approval); install it with 'gitfurl cli install'")
        entries.append(batch.Entry(installer, name))
    clash = batch.collisions(entries)
    if clash:
        raise batch.QueueRefused("; ".join(clash))
    return entries


def _entry_args(args, entry, dry_run: bool):
    """The install command's arguments for one queue entry, with the queue's options."""
    argv = ["install", "--prefix", entry.prefix, "--route", args.route,
            "--runtime", args.runtime]
    if args.proton_path:
        argv += ["--proton-path", args.proton_path]
    argv += [f"--{f.replace('_', '-')}" for f in QUEUE_FLAGS if getattr(args, f)]
    argv += ["--dry-run"] if dry_run else ["--yes"]
    ns = build_parser().parse_args([*argv, "--", str(entry.installer)])
    ns.queued = True  # the timeline says the queue's approval covered this run
    return ns


@dataclass
class _QueueInstall:
    plan: object
    det: object
    choice: object
    scan: object
    tool: str | None
    staging: object = None
    picked: object = None
    preflight: object = None
    create: bool = False

    def check(self, installer, inputs, prefix_before, allow_scan_hit, stops):
        from gitfurl import batch

        if self.choice.route == ROUTE_NATIVE:
            extract = self.plan.extract
            destination, total = extract.target, extract.total_size
            space = None
        else:
            extract = None
            destination = _unattended_target(self.plan) or ""
            pre = self.preflight
            total = pre.unpacked.total if pre.unpacked is not None else pre.folder_bytes
            space = batch.wine_space_shortfall(pre)
        return batch.check_plan(installer, self.plan.prefix, destination, total,
                                (self.plan, self.tool, self.staging, self.scan, allow_scan_hit),
                                inputs, prefix_before, extract=extract, scan=self.scan,
                                space=space, blocking=stops)

    def run(self, args):
        plan = self.plan
        if self.choice.route == ROUTE_NATIVE:
            xplan = plan.extract
            tl = _new_timeline(args, self.det, self.choice, plan.prefix, not plan.create_prefix,
                               args.create_prefix, xplan.target, plan.choices)
            return _run_native_install(args, plan, self.scan, None, tl)
        print(f"About to run: {plan.preview()}")
        tl = _new_timeline(args, self.det, self.choice, plan.prefix, not self.create,
                           args.create_prefix, picked=self.picked)
        approval_entry(tl, _approval_how(args))
        return _run_setup_install(args, plan, self.staging, self.tool, self.picked, tl, None,
                                  self.create)


def _keeping_stops(out):
    """A text Out that also keeps what would stop a real run (as the JSON one does)."""
    if out.json:
        return out
    shown = out.stop

    def stop(detail, line):
        out.data["stops"].append(detail)
        shown(detail, line)

    out.stop = stop
    return out


def _plan_entry(args, entry, index: int, json_mode: bool):
    """Capture one execution plan, its preview and the read-only queue checks."""
    import contextlib
    import io

    from gitfurl import batch

    ns = _entry_args(args, entry, True)
    out = ns.out = _keeping_stops(_new_out(ns, json_mode))
    buf, err = io.StringIO(), io.StringIO()
    try:
        inputs = batch.nearby_inputs(entry.installer)
        prefix = prefixes_root() / entry.prefix
        prefix_before = prefix, batch.prefix_stamp(prefix)
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            status = _command(ns)
        if status != 0:
            return None, [ln.removeprefix("error: ") for ln in err.getvalue().splitlines()
                          if ln.strip()] or [f"its plan could not be made (status {status})"]
        check = ns.queue_plan.check(entry.installer, inputs, prefix_before, ns.allow_scan_hit,
                                    out.data["stops"])
    except (ValueError, OSError) as exc:
        return None, [str(exc)]
    if json_mode and buf.getvalue().strip():
        out.data["notes"].extend(ln for ln in buf.getvalue().splitlines() if ln.strip())
    problems = list(check.blocking)
    ns.queue_plan.create = ns.create_prefix and check.prefix_state == batch.MISSING
    ns.approved_queue = ns.queue_plan
    ns.dry_run, ns.yes = False, True
    summary = check.line(index, entry.installer.name, entry.prefix)
    text = "\n".join(ln for ln in buf.getvalue().splitlines() if ln != DRY_RUN_LINE)
    return batch.Planned(entry, check, summary, text, out.data if json_mode else None,
                         plan=ns), problems


class _LogTee:
    """stdout while one entry runs: everything is printed as it comes, and the 'local log:'
    line is kept for the queue's summary."""

    def __init__(self, stream):
        self.stream, self.log, self._part = stream, None, ""

    def write(self, text):
        self._part += text
        *lines, self._part = self._part.split("\n")
        for line in lines:
            if line.startswith("local log: "):
                self.log = line[len("local log: "):].split(" (may contain")[0]
        return self.stream.write(text)

    def __getattr__(self, name):  # flush, isatty, fileno ... as the terminal's
        return getattr(self.stream, name)


def _queue_run_entry(ns):
    """Run one approved entry as `gitfurl cli install --yes` runs it: (status, log or None).
    Ctrl-C is status 130, as for install."""
    import contextlib

    tee = _LogTee(sys.stdout)
    try:
        with contextlib.redirect_stdout(tee):
            status = _command(ns)
    except KeyboardInterrupt:
        status = 130
    return status, tee.log


def _queue_command(args) -> int:
    try:
        return _queue(args)
    except KeyboardInterrupt:
        print("Interrupted (Ctrl-C).", file=sys.stderr)
        return 130


def _queue(args) -> int:
    """gitfurl cli queue INSTALLER...: every plan first (read-only), one approval of the
    whole queue, then each entry in turn after a check again. Exit status: 0 every entry
    done; 1 incomplete; 2 refused; 130 interrupted."""
    from gitfurl import batch, jsonout

    if args.json and not args.dry_run:
        print(QUEUE_JSON_REAL_RUN, file=sys.stderr)
        return QUEUE_REFUSED
    if not args.dry_run:
        from gitfurl.gamesfolder import blocked

        stop = blocked()
        if stop:
            return _queue_refused([stop])
        if running_as_root():
            return _queue_refused([ROOT_MESSAGE])
    try:
        entries = _queue_entries(args)
    except batch.QueueRefused as exc:
        return _queue_refused([str(exc)])
    planned, refused = [], []
    for i, entry in enumerate(entries, 1):
        p, problems = _plan_entry(args, entry, i, args.json)
        planned.append(p)
        why = "" if p is None else "a real run would stop now: "
        refused += [f"entry {i} ({entry.installer.name}): {why}{x}" for x in problems]
    if args.json:
        jsonout.write({
            "schema": QUEUE_SCHEMA, "dry_run": True, "keep_going": args.keep_going,
            "entries": [dict(zip(QUEUE_ENTRY_KEYS, (
                i, str(e.installer), e.prefix, p.check.route if p else None,
                p.summary if p else None, p.data if p else None)))
                for i, (e, p) in enumerate(zip(entries, planned), 1)],
            "refused": refused,
            "notes": ["DRY RUN: nothing was executed, created or changed.",
                      batch.RECHECK_LINE]})
        return QUEUE_REFUSED if refused else 0
    good = [p for p in planned if p is not None]
    print(batch.approval_text(good, args.keep_going))
    if refused:
        return _queue_refused(refused)
    if args.dry_run:
        print("DRY RUN: nothing was executed, created or changed.")
        return 0
    print("Ctrl-C stops the current entry as a single run does; the next entry is not "
          "started.")
    if not args.yes and _confirm("Type 'yes' to run the queue: ", "Nothing was run."):
        return QUEUE_REFUSED
    run = batch.QueueRun(good, args.keep_going)
    def recheck(k):
        fresh, reasons = _plan_entry(args, good[k].entry, k + 1, False)
        if fresh is None:
            raise ValueError("; ".join(reasons))
        return fresh.check

    interrupted = False
    try:
        while (i := run.next(recheck)) is not None:
            entry = good[i].entry
            print(f"\n==== entry {i + 1} of {len(good)}: {entry.name} (prefix {entry.prefix}) ====",
                  flush=True)
            try:
                status, log = _queue_run_entry(good[i].plan)
            except OSError as exc:
                run.record(i, batch.FAILED, str(exc))
                continue
            if status == 130:
                run.record(i, batch.STOPPED, "you stopped it (Ctrl-C)", log)
                interrupted = True
            elif status == 0:
                run.record(i, batch.DONE, "", log)
            else:
                run.record(i, batch.FAILED, f"exit status {status}; see its log", log)
    except KeyboardInterrupt:
        interrupted = True
        if run.current is not None:
            run.record(run.current, batch.STOPPED, "you stopped it (Ctrl-C)")
        run.stop()
        run.finish()
    print()
    print(run.headline())
    for line in run.summary_lines():
        print(line)
    sys.stdout.flush()
    return 130 if interrupted else run.exit_status()
