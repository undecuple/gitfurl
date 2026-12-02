"""What probably went wrong when Setup under Wine failed: plain hints from logs already kept.

Read-only and advice only. After a Setup run that failed or was stopped, this module looks
for a few well-known failure signs in files gitfurl already wrote, and turns each sign it
finds into one plain line and one next step. It never runs, changes or deletes anything,
and it never changes how a run ends or what it reports otherwise.

Four sources, each a list of lines:
- "wine": the run's own output in gitfurl's log (Wine's messages and Setup's output), that
  is the lines after the log's header that do not start with "--- ";
- "gitfurl": gitfurl's own notes in that log (lines starting with "--- ", without it): the
  Stop, Inno Setup's exit status and the memory diagnostics (runner, memlimit);
- "setup_log": the copy of Setup's own log kept with the run (an unattended Inno Setup run);
- "setup_box": the text of the message boxes Setup logged there ("Message box (...):" and
  "... suppressed message box (...):" entries, as gitfurl.setupprompt reads them).

Each signature is narrow on purpose (a false hint is worse than none): an exact Wine message
prefix, gitfurl's own wording, or a fixed text with a number. docs/failure-hints.md gives
the source of each one. Only the matched line itself is kept from the logs, and it is shown
only on request, with paths made relative to the prefix.
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from gitfurl.detect import clean

MAX_HINTS = 3
READ_MAX = 4 << 20  # bytes read from the end of each log
LINE_MAX = 240  # characters of a matched line kept for Details

TITLE = "What probably went wrong"
REPORT_TITLE = "Likely causes"
SOURCES = ("wine", "gitfurl", "setup_log", "setup_box")
SOURCE_WORDS = {"wine": "the run's log (Wine's output)",
                "gitfurl": "gitfurl's notes in the run's log",
                "setup_log": "Setup's own log",
                "setup_box": "a message box in Setup's own log"}

CHECK_STEP = ("Check the installer's files: compare them with the checksums their source "
              "lists (or the setup's own MD5 list, with --verify-md5-list on the native "
              "route), or copy them again.")
PARTS_STEP = ("Check that every part of the installer (all its archive files) is in the "
              "installer's folder and can be read, then run Setup again.")
SPACE_STEP = ("Free space on the drive that holds the prefix (the plan shows how much is "
              "needed), then run Setup again in a new prefix.")
MEMORY_STEP = ("Close other programs and run Setup again; if the memory limit was on, try "
               "with 'Limit memory' off (or --no-memory-limit).")

# The error codes of the archive library Setup's unpacker calls, from that library's public
# source (its list of error codes; see docs/failure-hints.md). Codes left out there are not
# shown at all. The unpacker DLL itself is closed, so that it passes the library's codes on
# unchanged is an assumption: each hint says "usually".
UNPACK_CODES = {
    -5: ("Setup's unpacker reported error code -5, which usually means it could not get the "
         "memory it needed.", MEMORY_STEP),
    -6: ("Setup's unpacker reported error code -6, which usually means it could not read part "
         "of its archive data: a part may be missing or unreadable.", PARTS_STEP),
    -7: ("Setup's unpacker reported error code -7, which usually means it found data it cannot "
         "decompress: the installer's data is likely damaged.", CHECK_STEP),
    -11: ("Setup's unpacker reported error code -11, which usually means it could not write a "
          "file; the drive may be full.", SPACE_STEP),
    -12: ("Setup's unpacker reported error code -12, which usually means a file failed its "
          "checksum: the installer's data is likely damaged.", CHECK_STEP),
    -14: ("Setup's unpacker reported error code -14, which usually means the archive's own "
          "headers are damaged: a part is likely damaged or incomplete.", CHECK_STEP),
}


@dataclass(frozen=True)
class Hint:
    id: str
    text: str  # one plain line: what probably went wrong
    step: str  # one concrete next step
    source: str  # one of SOURCES
    line: str  # the matched line, cleaned and shortened (Details)

    def as_dict(self) -> dict:
        return {"id": self.id, "text": self.text, "next": self.step, "source": self.source,
                "line": self.line}


@dataclass(frozen=True)
class Signature:
    id: str
    sources: tuple  # where the pattern is looked for
    pattern: re.Pattern
    sign: str  # the sign in words (the user guide's table)
    words: object  # callable(match) -> (text, step) or None (no hint for this match)

    def key(self, m: re.Match) -> str:
        return m.group(1) if m.re.groups else ""


def _fixed(text: str, step: str):
    return lambda _m: (text, step)


def _dll(m: re.Match):
    name = m.group(1).casefold()
    return (f"Wine could not find {name}, which Setup or the program needs; it is usually "
            "part of a Windows runtime library that is not in this prefix.",
            f"Run the installer of the runtime that provides {name} in this prefix (gitfurl "
            "has no step for that), then run Setup again.")


def _unpack(m: re.Match):
    return UNPACK_CODES.get(int(m.group(1)))


def _cancelled(m: re.Match):
    if m.group(1) == "2":
        return ("Setup was cancelled before it started installing (Inno Setup exit status 2).",
                "If you did not press Cancel, read Setup's own log; otherwise run Setup again.")
    return ("Setup was cancelled while it installed: Cancel was pressed, or an error was "
            "answered with Abort (Inno Setup exit status 5).",
            "If you did not cancel, look at Setup's error just before it (Setup's own log), "
            "then run Setup again in a new prefix.")


def _allocation(m: re.Match):
    return (f"Wine could not get memory {m.group(1)} time(s) (out of memory or of address "
            "space); this may be why Setup failed.", MEMORY_STEP)


_WINE = r"^(?:[0-9a-f]{4}:){0,2}"  # Wine's optional process and thread ids
SIGNATURES = (
    Signature("stopped", ("gitfurl",),
              re.compile(r"^cancelled by user \(process exit status -?\d+\)$"),
              "gitfurl's log: \"cancelled by user (process exit status N)\"",
              _fixed("You pressed Stop, so Setup was ended before it finished.",
                     "Run Setup again in a new prefix when you are ready; partly installed "
                     "files can remain in this one.")),
    Signature("setup-cancelled", ("gitfurl",),
              re.compile(r"^Inno Setup exit status ([25]): "),
              "gitfurl's log: Inno Setup exit status 2 or 5",
              _cancelled),
    Signature("disk-full", ("setup_box", "setup_log"),
              re.compile(r"\bfailed; code (112|39)\.(?:\s|$)"),
              "Setup: \"... failed; code 112.\" (or code 39), Windows' disk-full errors",
              _fixed("Setup could not write a file because the drive is full.", SPACE_STEP)),
    Signature("disk-space-warning", ("setup_box", "setup_log"),
              re.compile(r"^Setup requires at least \d+ KB of free space to install, but the "
                         r"selected drive only has \d+ KB available\."),
              "Setup: \"Setup requires at least N KB of free space ...\"",
              _fixed("Setup found too little free space on the drive for the install.",
                     SPACE_STEP)),
    Signature("unpack-error", ("setup_box", "setup_log"),
              re.compile(r"\.dll returned an error code: (-\d{1,3})(?!\d)", re.I),
              "Setup: \"<name>.dll returned an error code: -N\" (codes in the table)",
              _unpack),
    Signature("memory-limit", ("gitfurl",),
              re.compile(r"^Memory limit: the run hit its hard memory limit\b"),
              "gitfurl's log: the memory limit's report of a stop by the kernel",
              _fixed("The run used more memory than its memory limit allowed, so the kernel "
                     "stopped it.",
                     "Close other programs, then run Setup again with 'Limit memory' off "
                     "(or --no-memory-limit).")),
    Signature("wine-memory", ("gitfurl",),
              re.compile(r"^Wine reported (\d+) virtual memory allocation failure\(s\)"),
              "gitfurl's log: its count of Wine's \"err:virtual:allocate_virtual_memory out "
              "of memory\" messages",
              _allocation),
    Signature("missing-dll", ("wine",),
              re.compile(_WINE + r"err:module:import_dll Library ([A-Za-z0-9_.+\-]{1,64}\.dll) "
                         r"(?:\(which is needed by [^\n]{1,1024}\) )?not found$", re.I),
              "Wine: \"err:module:import_dll Library X.dll (which is needed by ...) not found\"",
              _dll),
)

_INNO_STAMP = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3} +")
_BOX_HEAD = re.compile(r"(?:^Message box|suppressed message box) \([^)]{1,40}\):$")


def split_sources(run_log: str | None, setup_log: str | None) -> dict[str, list[str]]:
    """The four sources' lines from the run's log text and Setup's own log text."""
    out: dict[str, list[str]] = {k: [] for k in SOURCES}
    if run_log:
        lines = run_log.splitlines()
        try:  # the header ends at the first "---" line; the run's output follows it
            lines = lines[lines.index("---") + 1:]
        except ValueError:
            pass
        for ln in lines:
            if ln.startswith("--- "):
                out["gitfurl"].append(ln[4:])
            else:
                out["wine"].append(ln)
    if setup_log:
        in_box = False
        for ln in setup_log.splitlines():
            m = _INNO_STAMP.match(ln)
            if m:
                head = ln[m.end():].strip()
                out["setup_log"].append(head)
                in_box = bool(_BOX_HEAD.search(head))
            else:
                text = ln.strip()
                out["setup_log"].append(text)
                if in_box and text:
                    out["setup_box"].append(text)
    return out


def shorten(line: str, prefix: Path | str | None = None) -> str:
    """The matched line for Details: printable only, paths relative to the prefix (C:\\ is the
    prefix's drive_c), other absolute paths cut to their last part, at most LINE_MAX
    characters."""
    text = line
    if prefix:
        p = str(prefix).rstrip("/")
        text = text.replace(p + "/", "").replace(p, "<prefix>")

    def win(m: re.Match) -> str:
        rest = re.sub(r"\\+", "/", m.group(2))
        if m.group(1).upper() == "C":
            return "drive_c/" + rest
        return f"{m.group(1).upper()}:/.../{rest.rstrip('/').rsplit('/', 1)[-1]}"

    text = re.sub(r"(?<![\w.~<>:])/(?:[^\s\"'()/]+/)+([^\s\"'()/]+)", r".../\1", text)
    text = re.sub(r"\b([A-Za-z]):\\+([^\s\"'()]*)", win, text)
    return clean(text, LINE_MAX)


def find(run_log: str | None, setup_log: str | None, prefix=None,
         limit: int = MAX_HINTS) -> list[Hint]:
    """At most `limit` hints, in the table's order, one per sign and value (a DLL's name,
    an error code). Never raises on odd text."""
    src = split_sources(run_log, setup_log)
    found: list[Hint] = []
    seen: set = set()
    for sig in SIGNATURES:
        for source in sig.sources:
            for ln in src[source]:
                m = sig.pattern.search(ln)
                if m is None:
                    continue
                key = (sig.id, sig.key(m).casefold())
                if key in seen:
                    continue
                words = sig.words(m)
                if words is None:
                    continue
                seen.add(key)
                found.append(Hint(sig.id, words[0], words[1], source, shorten(ln, prefix)))
                if len(found) >= limit:
                    return found
    return found


def read_tail(path, limit: int = READ_MAX) -> bytes | None:
    """The end of one of gitfurl's files, never through a link; None when it cannot be read."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fh.fileno())
            if not stat.S_ISREG(st.st_mode):
                return None
            if st.st_size > limit:
                fh.seek(st.st_size - limit)
                return b"---\n" + fh.read(limit).partition(b"\n")[2]
            return fh.read(limit)
    except OSError:
        return None


def for_files(log_path, setup_log_path=None, prefix=None) -> list[Hint]:
    """Hints from a run's log and the kept copy of Setup's log. Never raises."""
    try:
        from gitfurl.unattended import log_text

        raw = read_tail(log_path) if log_path else None
        run_text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n") if raw else None
        sraw = read_tail(setup_log_path) if setup_log_path else None
        setup_text = log_text(sraw) if sraw else None
        return find(run_text, setup_text, prefix)
    except Exception:  # noqa: BLE001 - hints are advice; they must never break a run's end
        return []


def for_result(result, prefix=None) -> list[Hint]:
    """Hints for a runner.ExecResult whose run failed or was stopped; [] for a run that
    exited with status 0, or anything else. Never raises."""
    status = getattr(result, "status", None)
    log_path = getattr(result, "log_path", None)
    if status in (None, 0) or log_path is None:
        return []
    return for_files(log_path, getattr(result, "setup_log", None), prefix)


def details_lead(hint: Hint) -> str:
    """The Details dialog's lead: where the line was found (paths relative to the prefix)."""
    return (f"The line this hint matched, from {SOURCE_WORDS[hint.source]}. Paths are shown "
            "relative to the prefix. Nothing was changed.")


def lines(hints, details: bool = False) -> list[str]:
    """Plain text lines: each hint, its next step, and with `details` the matched line."""
    out = []
    for h in hints:
        out.append(f"- {h.text}")
        out.append(f"  Next: {h.step}")
        if details:
            out.append(f"  Matched in {SOURCE_WORDS[h.source]}: {h.line}")
    return out
