"""Environment diagnostics. Read-only: runs only bounded version probes."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from collections.abc import Collection
from dataclasses import dataclass

PROBE_TIMEOUT_S = 5


@dataclass
class ToolReport:
    name: str
    path: str | None
    version: str | None
    problem: str | None  # None when the probe worked


def probe_tool(name: str, version_args: list[str]) -> ToolReport:
    path = shutil.which(name)
    if path is None:
        return ToolReport(name, None, None, "not found on PATH")
    try:
        proc = subprocess.run(
            [path, *version_args],
            capture_output=True,
            text=True,
            errors="replace",  # odd version output must not raise
            timeout=PROBE_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return ToolReport(name, path, None, f"version check timed out after {PROBE_TIMEOUT_S}s")
    except OSError as exc:
        return ToolReport(name, path, None, f"could not run: {exc.strerror or exc}")
    out = (proc.stdout or proc.stderr or "").strip().splitlines()
    if proc.returncode != 0 or not out:
        return ToolReport(name, path, None, f"unexpected result (exit status {proc.returncode})")
    return ToolReport(name, path, out[0][:200], None)


PYSIDE6_HINT = "pip install PySide6-Essentials"


def probe_pyside6() -> ToolReport:
    """The booklet window's Qt (PySide6): the same import check the window makes before it
    starts (gitfurl.qt.load_problem), and PySide6's version. Nothing is started."""
    from gitfurl import qt

    problem = qt.load_problem()
    if problem is not None:
        if library := qt.missing_library(problem):
            hint = f"install {qt.library_hint(library)}"
        elif problem == qt.PYSIDE6_NOT_INSTALLED and getattr(sys, "frozen", False):
            hint = "PySide6 is part of this program; please report this problem"
        else:
            hint = f"try {PYSIDE6_HINT}"
        return ToolReport("PySide6", None, None, f"{problem}; {hint}")
    import PySide6

    return ToolReport("PySide6", None, f"{PySide6.__version__} (importable)", None)


def probe_tkinter() -> ToolReport:
    import importlib.util

    if importlib.util.find_spec("tkinter") is None:
        return ToolReport("tkinter", None, None,
                          "not installed (the classic window needs it; try python3-tk)")
    return ToolReport("tkinter", None, "available (importable)", None)


def machine_resources(meminfo: str = "/proc/meminfo") -> str:
    """Available memory and CPU threads: heavy decompression installers can need both."""
    cpus = os.cpu_count() or 0
    try:
        with open(meminfo, encoding="ascii") as fh:
            kb = next(int(line.split()[1]) for line in fh if line.startswith("MemAvailable:"))
        mem = f"{kb / 1048576:.1f} GB memory available"
    except (OSError, StopIteration, ValueError):
        mem = "memory unknown"
    return f"{cpus} CPU threads, {mem}"


def memory_limit_report(env=None) -> str:
    """Whether the memory limit can be used (file checks, then systemd itself, read-only)."""
    from gitfurl.memlimit import MemoryLimitError, availability, verify

    avail = availability(env)
    if not avail.ok:
        return f"unavailable ({avail.reason}); runs need --no-memory-limit"
    try:
        checked = verify(avail, env)
    except MemoryLimitError as exc:
        return f"unavailable ({str(exc).removeprefix('memory limit: NOT available: ')}); runs " \
               "need --no-memory-limit"
    return (f"available (systemd {checked.version}, memory controller delegated to your user "
            f"manager at {checked.manager_cgroup})")


def native_decoders() -> str:
    """Which stages gitfurl's optional native module (gitfurl._codecs) decodes, as imported."""
    from gitfurl import farc_codecs

    stages = [name for name, there in (("cm", farc_codecs.cm_available()),
                                       ("rolz", farc_codecs.rolz_native()),
                                       ("tor", farc_codecs.tor_native()),
                                       ("grzip", farc_codecs.grzip_native()),
                                       ("mpz", farc_codecs.mpz_native()),
                                       ("bz3", farc_codecs.bz3_native())) if there]
    if not stages:
        return ("not installed (the cm, tor, grzip, mpz and bz3 stages are refused; rolz is decoded "
                "in Python)")
    return ", ".join(stages)


def run_doctor() -> dict:
    return {
        "resources": machine_resources(),
        "platform": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "wine": probe_tool("wine", ["--version"]),
        "bwrap": probe_tool("bwrap", ["--version"]),
        "umu": probe_tool("umu-run", ["--version"]),
        "innoextract": probe_tool("innoextract", ["--version"]),
        "clamscan": probe_tool("clamscan", ["--version"]),
        "xdotool": probe_tool("xdotool", ["--version"]),
        "pyside6": probe_pyside6(),
        "tkinter": probe_tkinter(),
        "memory_limit": memory_limit_report(),
        "native": native_decoders(),
        "games_folder": games_folder_report(),
        "portable": portable_report(),
    }


def portable_report() -> list[str]:
    """'portable: <folder> (<fstype>)' and its notes in portable mode, else empty."""
    from gitfurl import paths

    try:
        i = paths.info()
    except paths.PortableRefused as exc:
        return [f"portable: refused ({exc})"]
    if i is None:
        return []
    out = [i.line()]
    for note in (i.prefix_problem(), i.log_note()):
        if note:
            out.append(f"  note: {note}")
    return out


def games_folder_report() -> str:
    """Where new prefixes go, with its file system and free space (read-only)."""
    from gitfurl import gamesfolder

    text = gamesfolder.describe()
    note = gamesfolder.old_note()
    return f"{text}; {note}" if note else text


def dependency_previews(
    report: dict, *, only: Collection[str] | None = None,
) -> tuple[tuple[str, str], ...]:
    """Copyable APT simulations for missing tools on Debian or Ubuntu."""
    packages = {
        "wine": ("wine", "Wine Setup and Wine prefix creation"),
        "bwrap": ("bubblewrap", "optional portable Wine runs"),
        "clamscan": ("clamav", "optional pre-install scan"),
        "xdotool": ("xdotool", "optional: send your answers to Setup's own message boxes"),
        "tkinter": ("python3-tk", "the classic window with the distribution's Python"),
    }
    missing = [package for key, package in packages.items()
               if (only is None or key in only)
               and (tool := report.get(key)) and tool.path is None and tool.problem]
    if not missing or shutil.which("apt-get") is None:
        return ()
    try:
        distro = platform.freedesktop_os_release().get("ID")
    except (OSError, UnicodeError):
        return ()
    if distro not in ("debian", "ubuntu"):
        return ()
    return tuple((purpose, f"apt-get --simulate install {package}")
                 for package, purpose in missing)


def format_report(report: dict) -> str:
    lines = [f"platform: {report['platform']}"]
    if report.get("resources"):
        lines.append(f"machine: {report['resources']}")
    notes = {"bwrap": " (optional, for --portable)",
             "umu": " (optional, for the proton runtime)",
             "innoextract": " (optional; only noted: gitfurl never runs it to extract)",
             "xdotool": " (optional, to send your answer to a message box Setup shows in an "
                        "unattended run)",
             "pyside6": " (the booklet window)",
             "tkinter": " (the classic window)"}
    for key in ("wine", "bwrap", "umu", "innoextract", "xdotool", "pyside6", "tkinter"):
        t: ToolReport | None = report.get(key)
        if t is None:
            continue
        if t.problem:
            text = f"unavailable ({t.problem})"
        else:
            text = t.version + (f" at {t.path}" if t.path else "")
        lines.append(f"{t.name}: {text}{notes.get(key, '')}")
    scan = report.get("clamscan")
    if scan is not None:
        lines.extend(_clamscan_lines(scan))
    if report.get("native"):
        lines.append(f"native decoders: {report['native']}")
    if report.get("memory_limit"):
        lines.append(f"memory limit: {report['memory_limit']}")
    if report.get("games_folder"):
        lines.append(f"games folder: {report['games_folder']}")
    lines.extend(report.get("portable") or ())
    previews = dependency_previews(report)
    if previews:
        lines.append("Package previews (commands for your terminal):")
        for purpose, command in previews:
            lines.extend((f"  {purpose}:", f"    {command}"))
    lines.append("Nothing was installed or changed.")
    return "\n".join(lines)


def _clamscan_lines(t: ToolReport) -> list[str]:
    """clamscan is optional (for --scan). The version probe holds the database date."""
    note = " (optional, for --scan; gitfurl never updates its database)"
    if t.problem:
        return [f"clamscan: unavailable ({t.problem}){note}"]
    engine, database = clamscan_facts(t)
    return [f"clamscan: {engine} at {t.path}{note}", *(f"  {ln}" for ln in database)]


def clamscan_facts(t: ToolReport) -> tuple[str, list[str]]:
    """(the engine, "ClamAV 1.4.1" or "version not recognised"; the database lines) of a
    clamscan that was found."""
    from gitfurl.scan import NO_DATABASE, database_info, describe_database, parse_version

    info = parse_version(t.version or "")
    if info.problem == NO_DATABASE and t.path:  # ClamAV 1.5: --version alone reads no database
        found = database_info(t.path)
        if found.db_version is not None:
            info = found
    engine = f"ClamAV {info.engine}" if info.engine else "version not recognised"
    return engine, list(describe_database(info))
