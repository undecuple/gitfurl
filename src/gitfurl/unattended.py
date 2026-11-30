"""Unattended runs of Inno Setup installers: no wizard, no installer windows.

Off by default. Only offered when the read-only detection found an Inno Setup ID string
("likely"). The installer still does all the work (its own code unpacks its own files, in the
prefix, under Wine); gitfurl only passes Inno Setup's documented command-line switches, picks
the folder inside the prefix, and reads the log Inno Setup writes there afterwards.

Switches used (Inno Setup's "Setup Command Line Parameters"):
  /SP-               no "This will install..." question at the start
  /VERYSILENT        no wizard and no progress window
  /SUPPRESSMSGBOXES  message boxes take their default answer
  /NORESTART         never restart, even if the installer asks for it
  /DIR="x:\\dir"     the install folder
  /LOG="file"        a log of what Setup did
  /LANG=, /TYPE=, /COMPONENTS=, /TASKS=  the user's answers to Setup's questions, when
                     gitfurl asked them (gitfurl.setup_choices); !name leaves a task unchecked

A setup script can still show its own windows or ignore these switches; that is not known
until it runs. Nothing here runs anything: it builds arguments and reads one file afterwards.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from gitfurl.detect import CONF_LIKELY, Detection, clean
from gitfurl.prefixes import validate_prefix_name

INNO_SWITCHES = ("/SP-", "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART")
LOG_READ_LIMIT = 4 * 1024 * 1024  # only the end of a very long Inno log is read
MAX_ERROR_LINES = 5

# Inno Setup's documented exit codes ("Setup Exit Codes").
EXIT_MEANINGS = {
    0: "Setup finished",
    1: "Setup failed to initialize",
    2: "Setup was cancelled before the installation started",
    3: "a fatal error happened while Setup prepared the next step",
    4: "a fatal error happened during the installation",
    5: "the installation was cancelled while it ran (or an error was answered with Abort)",
    6: "Setup was forced to end",
    7: "Setup's preparing step decided it cannot go on",
    8: "Setup's preparing step decided it cannot go on until the computer restarts",
}

_ERROR_RE = re.compile(r"(?i)(exception|error|failed|abort)")
_SUCCESS = "Installation process succeeded."
_DEST_RE = re.compile(r"Dest filename: ")
UTF8_BOM = b"\xef\xbb\xbf"
# Wine's ANSI code page for English, German and the other Western European locales: what a
# non-Unicode Inno Setup build writes its log in there. Other locales use other code pages;
# their bytes above 0x7f then show as the wrong letters, never as an error.
ANSI_CODEPAGE = "cp1252"


def log_text(raw: bytes) -> str:
    """Text of (part of) Inno Setup's log: Unicode builds write UTF-8 with a byte order mark,
    older ANSI builds the ANSI code page. A leading BOM is dropped; bytes that are not UTF-8
    are read as ANSI_CODEPAGE (one undecodable byte becomes U+FFFD). Line ends are Windows'
    CRLF: a CR before LF, or alone, becomes LF. Never raises."""
    if raw.startswith(UTF8_BOM):
        raw = raw[len(UTF8_BOM):]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode(ANSI_CODEPAGE, errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


class UnattendedRefused(ValueError):
    """The unattended route was asked for but cannot be used for this installer."""


@dataclass(frozen=True)
class UnattendedPlan:
    target: str  # a Windows path inside the prefix, e.g. C:\Games\my-game
    log_name: str  # file name of Inno Setup's log, directly in the prefix's drive_c
    # Inno's own /LANG=, /TYPE=, /COMPONENTS=, /TASKS= for the user's answers to Setup's
    # questions (gitfurl.setup_choices), and their one-line record; empty: the defaults
    choice_args: tuple[str, ...] = ()
    choices_line: str = ""

    def args(self) -> list[str]:
        return [*INNO_SWITCHES, *self.choice_args, f"/DIR={self.target}",
                f"/LOG=C:\\{self.log_name}"]

    def log_path(self, prefix: Path) -> Path:
        return prefix / "drive_c" / self.log_name

    def folder(self, prefix: Path) -> Path:
        """The Linux path of the install folder (C: is the prefix's drive_c)."""
        return prefix / "drive_c" / Path(*self.target[3:].split("\\"))

    def describe(self, prefix: Path) -> list[str]:
        return [
            "unattended install (Inno Setup): on",
            "  the installer runs without its wizard or windows; it does the unpacking itself",
            f"  switches: {' '.join(self.args())}",
            f"  install folder: {self.target} (in the prefix: {self.folder(prefix)})",
            f"  Inno Setup's log: {self.log_path(prefix)} (read after the run)",
            ("  your answers to Setup's choices are passed with Inno's own switches (above); "
             "a script can still show its own windows or ignore these switches"
             if self.choices_line else
             "  the setup script picks every other choice (components, tasks) with its "
             "defaults; a script can still show its own windows or ignore these switches"),
        ]


def plan_unattended(prefix_name: str, detection: Detection,
                    now: datetime | None = None) -> UnattendedPlan:
    """The unattended plan, or UnattendedRefused when the installer is not Inno Setup."""
    validate_prefix_name(prefix_name)
    inno = [ev for ev in detection.evidence
            if ev.format == "Inno Setup" and ev.confidence == CONF_LIKELY]
    if not inno:
        raise UnattendedRefused(
            "unattended install only works with Inno Setup installers, and no Inno Setup ID "
            "was found in this file (run without the unattended option to use the "
            "installer's own windows)")
    stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
    return UnattendedPlan(target=f"C:\\Games\\{prefix_name}",
                          log_name=f"gitfurl-setup-{stamp}.log")


@dataclass
class UnattendedReport:
    exit_status: int | None
    log_found: bool = False
    file_list_success_marker: bool = False  # observed in the bounded log read
    files: int = 0  # "Dest filename:" lines in the log
    errors: list[str] = field(default_factory=list)
    log_path: Path | None = None
    folder: Path | None = None
    folder_exists: bool = False
    cancelled: bool = False  # the run was stopped (Stop or Ctrl-C) before Setup ended

    @property
    def outcome(self) -> str:
        """Process outcome only: neither the marker nor exit 0 verifies the payload."""
        if self.cancelled:
            return "cancelled"
        if self.exit_status is None:
            return "unknown_exit"
        return "zero_exit" if self.exit_status == 0 else "nonzero_exit"

    def lines(self) -> list[str]:
        """The report. Inno Setup writes its success line after its own file list; steps the
        setup script runs after that line (on some installers the whole payload) are not
        covered by it, so the text never calls the installation as a whole a success."""
        out = []
        if self.cancelled:
            out.append("The run was cancelled, so Setup did not finish.")
        if self.exit_status is not None:
            meaning = EXIT_MEANINGS.get(self.exit_status)
            if meaning:
                out.append(f"Inno Setup exit status {self.exit_status}: {meaning}.")
        if not self.log_found:
            out.append(f"Inno Setup's log was not found ({self.log_path}); Setup may not have "
                       "started, or the script did not honour /LOG.")
            return out
        if self.file_list_success_marker and self.cancelled:
            out.append("Inno Setup's log reached its own 'Installation process succeeded.' line "
                       f"(written after Setup's own file list, {self.files} file(s)) before the "
                       "cancel; steps the setup script runs after that line did not finish. "
                       f"Log: {self.log_path}")
        elif self.file_list_success_marker:
            out.append("Inno Setup's log has its 'Installation process succeeded.' line; it "
                       f"covers Setup's own file list ({self.files} file(s)), not steps the "
                       f"setup script runs after it. Log: {self.log_path}")
        else:
            out.append("Inno Setup's log has no 'Installation process succeeded.' line; it "
                       f"lists {self.files} file(s) written. Log: {self.log_path}")
        if self.file_list_success_marker and self.outcome == "nonzero_exit":
            out.append("Setup exited unsuccessfully despite its file-list success marker.")
        out.extend(f"  from the log: {e}" for e in self.errors)
        if self.folder is not None:
            where = "exists" if self.folder_exists else "does not exist"
            out.append(f"Install folder {self.folder} {where}.")
        return out


KEEP_LIMIT = LOG_READ_LIMIT  # the most of Setup's log kept with the run (its end)


def keep_log(source: Path, dest: Path, limit: int = KEEP_LIMIT) -> Path | None:
    """Copy Setup's own log out of the prefix to `dest` (next to the run's log), so it is
    still there after the prefix is deleted. The source is read without following a link,
    must be a regular file of this user, and only its last `limit` bytes are kept (a clipped
    first line left out, with a note). `dest` is new (O_EXCL, never through a link), mode
    0600. Returns `dest`, or None when nothing was copied. Never raises."""
    import os
    import stat

    try:
        fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
            return None
        start = max(0, st.st_size - limit)
        os.lseek(fd, start, os.SEEK_SET)
        data = b""
        while len(data) < st.st_size - start:
            chunk = os.read(fd, st.st_size - start - len(data))
            if not chunk:
                break
            data += chunk
    except OSError:
        return None
    finally:
        os.close(fd)
    if start:
        data = (f"--- (only the last {limit >> 20} MiB of Setup's log were kept)\n".encode()
                + data.partition(b"\n")[2])
    try:
        out = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                      0o600)
    except OSError:
        return None
    try:
        os.fchmod(out, 0o600)
        view = memoryview(data)
        while view:
            view = view[os.write(out, view):]
    except OSError:
        return None
    finally:
        os.close(out)
    return Path(dest)


def read_report(plan: UnattendedPlan, prefix: Path, exit_status: int | None,
                cancelled: bool = False) -> UnattendedReport:
    """Read Inno Setup's log after the run. Reads one file, bounded; never raises on its text."""
    path = plan.log_path(prefix)
    folder = plan.folder(prefix)
    rep = UnattendedReport(exit_status, log_path=path, folder=folder,
                           folder_exists=folder.is_dir(), cancelled=cancelled)
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - LOG_READ_LIMIT))
            raw = fh.read(LOG_READ_LIMIT)
    except OSError:
        return rep
    rep.log_found = True
    text = log_text(raw)
    for line in text.splitlines():
        if _SUCCESS in line:
            rep.file_list_success_marker = True
        if _DEST_RE.search(line):
            rep.files += 1
        elif _ERROR_RE.search(line) and len(rep.errors) < MAX_ERROR_LINES:
            rep.errors.append(clean(line.strip(), 200))
    return rep
