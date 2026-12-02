"""The booklet page's data, without a toolkit: what the install needs, its stages, the plan
and the approval texts. Reads installer headers, archive indexes and folder names only; starts
nothing. The Qt window draws this; the run itself is gitfurl.route / gitfurl.runner, as in the
Tk window, and the plan helpers come from gitfurl.planview, which the Tk window shares.
"""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import SimpleNamespace

from gitfurl import approval
from gitfurl import planview as core
from gitfurl.prefixes import incomplete_marker, prefixes_root, validate_prefix_name
from gitfurl.runner import validate_installer
from gitfurl.safety import ROOT_MESSAGE, running_as_root
from gitfurl.summary import short_place


@dataclass
class Options:
    """The Advanced section. Defaults are the recommended route."""

    existing_prefix: str = ""  # install into this existing prefix; "" = a new, auto-named one
    create_prefix: bool = True  # create the prefix first when it does not exist (as classic)
    # the Install folder row, both routes: a Windows path; "" = C:\Games\<prefix> on the
    # native route, Setup's own choice on the Wine/Proton route (passed to Setup with /DIR=)
    destination: str = ""
    unattended: bool = False  # Wine/Proton route, Inno Setup only: Setup without its windows
    memory_limit: bool = True
    setup_instead: bool = False  # use the game's own Setup (the Wine/Proton route)
    runtime: str = "wine"  # wine | proton
    proton_path: str = ""
    wine_addons: bool = False
    link_names: bool = False
    setup_entries: bool = False  # native route: add the setup's registry entries and shortcuts
    portable: bool = False  # Wine route: Setup in bwrap with the network off (Offline Setup)
    detailed_log: bool = False
    # offered inline only when this installer needs them; never remembered
    accept_bad_index_crc: bool = False
    keep_bad_file_crc: bool = False
    # the check step's callout and the last step's options (the classic window's switches)
    scan: bool = False  # ClamAV scans the installer and the programs beside it first
    cleanup: str = "none"  # cleanup.MODES; back to "none" after each approval
    delete_image: bool = False  # the attached disc's image; back to off after each approval
    show_changes: bool = False  # Setup route: list what the installer changed
    find_program: bool = False  # Setup route: guess the installed program
    mute_setup: bool = True  # Setup route: Wine's audio drivers off for the Setup run only


def slug(name: str) -> str:
    """A prefix name from a title: letters, digits and '-', lower case, at most 60 long."""
    text = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower()[:60].strip("-")
    return text or "game"


def auto_prefix(title: str, root: Path) -> str:
    """slug(title), or slug-2, slug-3 ... when a folder of that name exists."""
    base, n = slug(title), 1
    name = base
    while (root / name).exists():
        n += 1
        name = f"{base}-{n}"
    return name


def installer_title(installer: Path) -> str:
    """The setup's application name, else the installer's folder name."""
    from gitfurl.inno import InnoError, read_setup

    try:
        name = read_setup(installer).app_name.strip()
    except (InnoError, OSError, ValueError):
        name = ""
    return name or installer.parent.name or installer.stem


@dataclass
class Booklet:
    """One installer's page: the needed box, the stages, the checks and the plan."""

    installer: Path | None = None
    title: str = ""
    prefix: str = ""
    prefix_exists: bool = False
    route: str | None = None  # native | wine | unsupported | None (no installer)
    archives: int = 0
    det: object = None
    choice: object = None
    how: str = ""
    problems: list[str] = field(default_factory=list)
    crc_offer: bool = False  # the archive's index fails its checksum: offer "Read it anyway"
    # Setup-only options chose the Wine/Proton route: native_offer says gitfurl could unpack
    # the archives itself (with "Unpack natively instead"); native_why says why it could not
    native_offer: str = ""
    native_why: str = ""
    stages: list[str] = field(default_factory=list)
    summary: str = ""  # the approval's short text
    native_plan: object = None  # route.NativeInstallPlan for the native route
    setup_target: str | None = None  # Wine/Proton route: the folder passed to Setup, if any
    unattended: bool = False  # Wine/Proton route: Setup runs without its windows
    done: bool = False  # this installer was installed into this prefix from this window
    disc: str = ""  # the disc image the installer is on (gitfurl attached it), as plain text
    picked: object = None  # setup_choices.Picked from step 2's card, or None

    @property
    def create(self) -> bool:
        return not self.prefix_exists

    @property
    def destination(self) -> str:
        """Where the files go, as a short path."""
        if self.route == "native" and self.choice is not None:
            return short_place(self.choice.extract.target)
        if self.setup_target:
            return (short_place(self.setup_target) if self.unattended
                    else f"{short_place(self.setup_target)} (suggested to Setup)")
        return "the folder Setup chooses"

    def needed(self) -> list[tuple[str, str, str]]:
        """The needed box: (count, what, kind) rows, then the destination ("", "-> ...",
        "dest"). kind: installer, archives, prefix or dest."""
        if self.installer is None:
            return []
        rows = [("1x", self.installer.name, "installer")]
        if self.disc:
            rows.insert(0, ("1x", f"disc image {self.disc}", "disc"))
        if self.archives:
            rows.append((f"{self.archives}x", "archive" if self.archives == 1 else "archives",
                         "archives"))
        rows.append(("1x", f'new prefix "{self.prefix}"' if self.create
                     else f'prefix "{self.prefix}"', "prefix"))
        rows.append(("", f"\u2192 {self.destination}", "dest"))
        return rows

    def checks(self) -> list[str]:
        """What was checked, in plain words (shown when the page is ready)."""
        if self.route == "native":
            many = "its archives" if self.archives != 1 else "its archive"
            return [f"The installer and {many} can be read.",
                    "gitfurl can unpack every file itself.",
                    "Wine is used only to create the prefix." if self.create
                    else "Wine is not needed."]
        if self.route == "wine":
            return ["The installer can be read.", "The runtime for Setup is installed."]
        return []

    @property
    def ready(self) -> bool:
        return self.route in ("native", "wine") and not self.problems and not self.done


PREFIX_MISSING = ("The prefix does not exist: create it in Library (Create now), or turn on "
                  f"'{core.CREATE_TITLE}' under Advanced.")


ROUTE_HOW = {
    "native": "gitfurl unpacks the game files itself; Setup is not run.",
    "wine": "Setup runs under Wine; its own windows ask what to install.",
    "proton": "Setup runs under Proton; its own windows ask what to install.",
}


SCAN_STAGE = "Scan the installer"
WORK_STAGES = ("Unpack the archives", "Run Setup")


def stages_for(route: str | None, create: bool, entries: bool = False,
               scan: bool = False) -> list[str]:
    """Only the stages this route has, in order."""
    if route not in ("native", "wine"):
        return []
    out = [SCAN_STAGE] if scan else []
    if create:
        out.append("Create the prefix")
    if route == "native":
        out.append("Unpack the archives")
        if entries:
            out.append("Add the setup's entries")
    else:
        out.append("Run Setup")
    return [*out, "Ready"]


# Which of the three house pictures each route stage builds.
HOUSE_OF_STAGE = {SCAN_STAGE: 1, "Create the prefix": 1, "Unpack the archives": 2, "Add the setup's entries": 2,
                  "Run Setup": 2, "Ready": 3}


def work_stage(stages: list[str]) -> int:
    """The index of the stage that unpacks or runs Setup."""
    return next((i for i, name in enumerate(stages) if name in WORK_STAGES), 0)


@dataclass(frozen=True)
class House:
    """The house beside the needed box: picture `stage` (1 to 3), settled (`plain`) or with
    the stage's new piece lifted, faint before anything is built, outlined red on a failure."""

    stage: int
    plain: bool
    faint: bool = False
    failed: bool = False
    label: str = ""


def house_for(stages: list[str], current: int | None = None,
              outcome: str | None = None) -> House:
    """The house for the route's `stages`: before a run (current None), while stage `current`
    runs, or after the run (outcome "ok" or "fail"; a failed run stays on its stage)."""
    if outcome == "ok":
        return House(3, True, label="Built")
    if current is None or not stages:
        return House(1, True, faint=True, label="Ready to build" if stages
                     else "Pick a setup.exe to start building")
    stage = HOUSE_OF_STAGE.get(stages[min(current, len(stages) - 1)], 1)
    if outcome == "fail":
        return House(stage, True, failed=True, label="Stopped here")
    return House(stage, False, label=stages[current])


def _archive_count(installer: Path, choice) -> int:
    if choice is not None and choice.extract is not None:
        return len(choice.extract.archives)
    from gitfurl.extract import ExtractRefused, find_archives

    try:
        paths, _notes = find_archives(installer)
    except (ExtractRefused, OSError):
        return 0
    return sum(1 for p in paths if p != installer)


def prepare(installer_text: str, opts: Options, title: str | None = None,
            which=shutil.which, root: Path | None = None, choices=None) -> Booklet:
    """The booklet for an installer and the Advanced options. Starts nothing. `choices` (a
    planview.ChoicesState, step 2's card) follows the installer and the route, and its
    answers go into the plan as the classic window's card does."""
    page = Booklet()
    if not installer_text.strip():
        return page
    root = prefixes_root() if root is None else root
    try:
        installer = validate_installer(installer_text.strip())
    except ValueError as exc:
        page.problems.append(str(exc))
        return page
    page.installer = installer
    page.title = title or installer_title(installer)
    page.prefix = opts.existing_prefix or auto_prefix(page.title, root)
    try:
        path = root / validate_prefix_name(page.prefix)
    except ValueError as exc:
        page.problems.append(str(exc))
        return page
    page.prefix_exists = path.is_dir()
    if page.prefix_exists and incomplete_marker(path) is not None:
        page.problems.append("This prefix was not completely created; choose another one.")
    if not page.prefix_exists and not opts.create_prefix:
        page.problems.append(PREFIX_MISSING)
    if running_as_root():
        page.problems.append(ROOT_MESSAGE)
    options = core.window_setup_options(opts.portable, False, opts.runtime, opts.show_changes)
    det, choice, error = core.window_route(
        installer, page.prefix, setup_instead=opts.setup_instead, setup_options=options,
        link_names=opts.link_names, accept_bad_index_crc=opts.accept_bad_index_crc,
        keep_bad_file_crc=opts.keep_bad_file_crc)
    page.det = det
    if choices is not None:
        from gitfurl.setup_choices import window_mode

        native = choice is not None and choice.route == "native"
        choices.follow(str(installer), window_mode(native, opts.setup_entries, opts.unattended))
        page.picked = choices.picked()
        choices.language_text = ""  # set again below when the native plan is made
    if choice is None:
        page.route = "unsupported"
        page.problems.append(core.window_words(error or "No route could be chosen."))
        return page
    if choice.route == "native" and opts.destination.strip():
        try:
            choice = replace(choice, extract=choice.extract.with_destination(
                opts.destination.strip()))
        except ValueError as exc:
            page.problems.append(f"{exc}.")
    page.choice, page.route = choice, choice.route
    page.archives = _archive_count(installer, choice)
    reasons = " ".join(choice.reasons)
    page.crc_offer = "--accept-bad-index-crc" in reasons and not opts.accept_bad_index_crc
    page.native_offer, page.native_why = native_words(choice, opts)
    if page.route == "unsupported":
        page.problems.append("; ".join(choice.reasons).capitalize() + ".")
        return page
    page.how = ROUTE_HOW["proton" if page.route == "wine" and opts.runtime == "proton"
                         else page.route]
    page.stages = stages_for(page.route, page.create, opts.setup_entries, opts.scan)
    if page.route == "native":
        _native(page, opts, which)
        if choices is not None and page.native_plan is not None:
            choices.language_text = page.native_plan.extract.selection
    else:
        _wine(page, opts, which)
    return page


def setup_only_titles(opts: Options) -> list[str]:
    """The window's switches that only a Setup run uses and that are on, by their titles."""
    return [title for on, title in (
        (opts.show_changes, f"'{core.CHANGES_TITLE}'"),
        (opts.portable, f"'{core.PORTABLE_TITLE}'"),
        (opts.runtime == "proton", "'Runtime for Setup: Proton'")) if on]


NATIVE_SWITCH = "Unpack natively instead"


def except_names(why: str) -> list[str]:
    """The methods a refusal names (extract.unsupported_text), taken only from gitfurl's own
    table (farc.OTHER_NAMES), so nothing from the archive is shown."""
    from gitfurl.farc import KIND_OTHER, OTHER_NAMES

    known = set(OTHER_NAMES.values())
    found: list[str] = []
    for listed in re.findall(re.escape(KIND_OTHER) + r": ([\w, ]+?)(?: and | \()", why):
        found += [n for n in listed.split(", ") if n in known and n not in found]
    return found


def native_words(choice, opts: Options) -> tuple[str, str]:
    """(offer, why) when Setup-only switches chose the Wine/Proton route: the offer when the
    native route would be possible without them, else why it is not. ("", "") otherwise."""
    from gitfurl.route import ROUTE_NATIVE

    alt = getattr(choice, "native_alt", None)
    if alt is None or choice.route != "wine":
        return "", ""
    titles = setup_only_titles(opts)
    if alt.route == ROUTE_NATIVE:
        named = " and ".join(titles) or "an option you chose"
        verb = "need" if len(titles) > 1 else "needs"
        return (f"gitfurl could unpack these archives itself; {named} {verb} Setup, so Setup "
                f"runs. '{NATIVE_SWITCH}' turns {'them' if len(titles) > 1 else 'it'} off "
                "for this installer; your saved defaults stay as they are."), ""
    why = "; ".join(alt.reasons[1:])
    if not why:
        return "", ""
    text = sentence(core.window_words("The native route is not possible: " + why))
    names = except_names(why)
    if names:
        text = f"gitfurl unpacks natively except: {', '.join(names)}. {text}"
    if "native decoder module" in why:
        from gitfurl.farc_codecs import NATIVE_MODULE_LINE

        text += " " + NATIVE_MODULE_LINE
    return "", text


def _native(page: Booklet, opts: Options, which) -> None:
    try:
        plan, stops, _mem = core.native_plan_for(
            page.installer, page.choice, create_ok=opts.create_prefix,
            memory_on=opts.memory_limit, wine=which("wine"), setup_entries=opts.setup_entries,
            choices=page.picked)
    except Exception as exc:  # noqa: BLE001 - shown; nothing runs
        page.problems.append(f"The plan could not be made: {exc}")
        return
    page.native_plan = plan
    page.problems += [core.native_stop_text(s) for s in stops
                      if s.kind != "no_prefix"]  # PREFIX_MISSING says it with the Library
    xplan = page.choice.extract
    page.summary = approval.native_summary(page.installer.name, short_place(xplan.target),
                                           page.prefix, plan.create_prefix, opts.scan,
                                           opts.cleanup != "none")


def sentence(text: str) -> str:
    """A refusal as a sentence: a capital first letter and a full stop."""
    text = text.strip()
    return (text[:1].upper() + text[1:]).rstrip(".") + "." if text else text


def setup_folder(page: Booklet, opts: Options, now=None):
    """(UnattendedPlan or None, WizardFolder or None) for the Install folder row and the
    unattended switch on the Wine/Proton route, as the classic window makes them
    (planview.setup_plans_for). Raises ValueError with the reason."""
    unattended, wizard, _choices = core.setup_plans_for(
        page.installer, page.prefix, opts.unattended, now, page.picked, opts.destination)
    stop = core.setup_folder_stop(SimpleNamespace(
        prefix=prefixes_root() / page.prefix, unattended=unattended, wizard_folder=wizard))
    if stop:
        raise ValueError(stop)
    return unattended, wizard


def _wine(page: Booklet, opts: Options, which) -> None:
    proton = opts.runtime == "proton"
    try:
        unattended, wizard = setup_folder(page, opts)
    except ValueError as exc:
        page.problems.append(sentence(core.window_words(str(exc))))
    else:
        page.unattended = unattended is not None
        page.setup_target = (unattended or wizard).target if (unattended or wizard) else None
        if page.unattended:
            page.how = (f"Setup runs under {'Proton' if proton else 'Wine'} without its own "
                        "windows; gitfurl shows you any message box it opens.")
    if not which("umu-run" if proton else "wine"):
        page.problems.append(f"{'umu-run (for Proton)' if proton else 'Wine'} is not "
                             "installed; this installer needs it to run Setup.")
    problem = core.memory_limit_problem(opts.memory_limit)
    if problem:
        page.problems.append(problem)
    page.summary = approval.wine_summary(page.installer.name, opts.runtime, page.prefix,
                                         page.create, page.unattended, opts.scan,
                                         opts.cleanup != "none")


def native_full_text(page: Booklet, opts: Options, scan_plan=None, db_info=None,
                     cleanup_text: str | None = None) -> str:
    """The native approval's full text: the same text the Tk window shows, with the scan
    (scan_plan and its database lines) and the cleanup (cleanup_text) when chosen."""
    from gitfurl.preflight import measure

    xplan = page.choice.extract
    plan, _stops, mem = core.native_plan_for(
        page.installer, page.choice, create_ok=opts.create_prefix,
        memory_on=opts.memory_limit, wine=page.native_plan.wine, scan_plan=scan_plan,
        db_info=db_info,
        cleanup_text=cleanup_text, setup_entries=opts.setup_entries, choices=page.picked)
    page.native_plan = plan
    return core.native_plan_text(plan, page.det, memory_lines=mem,
                                 preflight=measure(page.installer, xplan.prefix).describe(),
                                 wine_addons=opts.wine_addons)


def wine_plan(page: Booklet, opts: Options, now, scan_plan=None,
              cleanup_text: str | None = None, tail: str = ""):
    """(InstallPlan, staging or None, full approval text) for the Wine/Proton route, in the
    classic window's order: with the ClamAV scan (scan_plan, from scan.build_scan_plan) and the
    cleanup (cleanup_text, CleanupPlan.describe()) when chosen, and `tail` (the disc image's
    lines) before the closing warning. Raises ValueError with the reason when it cannot be
    made."""
    from gitfurl.detect import detect
    from gitfurl.namelinks import staged_plan
    from gitfurl.preflight import measure
    from gitfurl.route import setup_unpacked
    from gitfurl.runner import build_plan

    from gitfurl.gamesfolder import plan_lines

    proton = opts.proton_path.strip() or None
    text, err = core.describe_plan(str(page.installer), page.prefix, opts.runtime, proton,
                                   portable=opts.portable, scan=scan_plan is not None,
                                   memory_limit=opts.memory_limit, unattended=opts.unattended,
                                   now=now, wine_addons=opts.wine_addons,
                                   link_names=opts.link_names, choices=page.picked,
                                   dest=opts.destination, mute_setup=opts.mute_setup)
    if err:
        raise ValueError(err)
    # the same folder and switches as in the approved text (same time stamp)
    unattended, wizard = setup_folder(page, opts, now)
    plan = build_plan(page.installer, page.prefix, runtime=opts.runtime, proton_path=proton,
                      portable=opts.portable, scan=scan_plan,
                      memory_limit=opts.memory_limit, unattended=unattended,
                      wizard_folder=wizard, wine_addons=opts.wine_addons,
                      mute_setup=opts.mute_setup)
    staging, _lines, links = core.window_links(page.installer, page.prefix, opts.link_names,
                                               opts.portable, now)
    if staging is not None:
        plan = staged_plan(plan, staging)
    extra = (f"\n\nThe prefix does not exist yet and will be created first:\n{plan.prefix}"
             if not plan.prefix.is_dir() else "")
    extra += "".join(f"\n{ln}" for ln in plan_lines(plan.prefix))
    if cleanup_text is not None:
        extra += "\n\nIf the installer exits with status 0, " + cleanup_text
    extra += "\n\n" + core.window_words(core.describe_detection(page.det, page.choice))
    extra += "\n\nChecks before the run (read-only, advisory):\n" + measure(
        page.installer, plan.prefix,
        unpacked=setup_unpacked(page.installer, detect(page.installer), links)).describe()
    if opts.runtime == "proton":
        extra += core.RUNTIME_DOWNLOAD_NOTE
    extra += "\n\n" + core.STALL_PLAN_LINE
    if plan.unattended is not None:
        extra += "\n\n" + core.PROMPT_PLAN_LINE
    if opts.show_changes:
        extra += "\n\n" + core.CHANGES_PLAN_LINE
        if plan.portable:
            extra += " (checked places only)"
    if opts.find_program:
        extra += "\n\n" + core.FIND_PLAN_LINE
    if scan_plan is not None:  # a bounded version probe for the database date, as doctor
        extra += "\n\n" + core.scan_database_text(scan_plan)
        extra += "\n\n" + core.SCAN_RUNS_FIRST
    return plan, staging, f"{text}{extra}{tail}\n\n{core.WARNING}"
