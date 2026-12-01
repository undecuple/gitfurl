"""Past runs, read back from gitfurl's log folder for the History page. No toolkit here.

Each run is its saved timeline (`<prefix>-<stamp>.timeline.txt`, see gitfurl.timeline) and,
when there is one, the run's own log beside it. Files are read only through timeline.kept,
timeline.read_text and timeline.log_for (regular files only, never through a link, at most
timeline.READ_MAX bytes). Nothing is written, moved or deleted.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from gitfurl import timeline as tlmod
from gitfurl.planview import window_words
from gitfurl.prefixes import prefixes_root

MOST = 100  # the newest runs listed
_ROW = re.compile(r"^(?P<t>\d\d:\d\d:\d\d)  (?P<what>.*?)(?:" + re.escape(tlmod.SEP)
                  + r"(?P<why>.*))?$")
_NAME = re.compile(r"(?P<p>.+)-(?P<s>\d{8}-\d{6})(?:-\d)?" + re.escape(tlmod.SUFFIX))
_DEST = re.compile(r"a new folder in the prefix \((?P<d>/[^;]*)\)")

BUILT = ("The game files are unpacked", "Unpacked", "Setup finished normally",
         "Setup exited normally")
STATE_WORDS = {"built": "Built", "stopped": "Stopped", "failed": "Failed",
               "ended": "Ended", "unfinished": "No end recorded"}
ROUTE_WORDS = {"native": "Native unpack", "wine": "Setup under Wine",
               "proton": "Setup under Proton", "": "Other"}


@dataclass(frozen=True)
class Row:
    time: str
    what: str
    why: str = ""


@dataclass(frozen=True)
class PastRun:
    path: Path  # the timeline file
    prefix: str
    when: datetime | None
    route: str  # "native", "wine", "proton" or ""
    state: str  # one of STATE_WORDS
    stage: int  # how far the house got: 1 (prefix), 2 (unpack or Setup), 3 (built)
    outcome: str  # one plain sentence
    log: Path | None  # the run's own log, when there is one
    folder: Path | None  # where the files went, when the timeline says so
    rows: tuple[Row, ...] = ()

    @property
    def route_words(self) -> str:
        return ROUTE_WORDS[self.route]

    @property
    def state_words(self) -> str:
        return STATE_WORDS[self.state]

    @property
    def date_words(self) -> str:
        return f"{self.when:%d %b %Y, %H:%M}" if self.when else "date unknown"

    def plain_rows(self) -> list[str]:
        """The timeline in plain words: the time and what happened, one row per step."""
        return [f"{r.time[:5]}  {window_words(r.what)}" for r in self.rows]

    def log_path(self) -> Path:
        """The path to copy: the run's own log, else its timeline."""
        return self.log or self.path


def rows(text: str) -> list[Row]:
    out = []
    for line in text.splitlines():
        m = _ROW.match(line)
        if m:
            out.append(Row(m["t"], m["what"].strip(), (m["why"] or "").strip()))
    return out


def state_of(end: str | None) -> str:
    """built, stopped, failed, ended (an end row of another kind) or unfinished (no end
    row), from the timeline's end row."""
    if end is None:
        return "unfinished"
    low = end.lower()
    if end.startswith(BUILT):
        return "built"
    if "error" in low or "failed" in low or "did not start" in low or low.startswith(
            ("nothing was unpacked", "not unpacked")):
        return "failed"
    if "you stopped" in low or low.startswith(("stopped", "cancelled")):
        return "stopped"
    return "ended"


def read_run(path: Path) -> PastRun | None:
    """One run from its timeline file, or None when it cannot be read."""
    path = Path(path)
    try:
        text = tlmod.read_text(path)
    except OSError:
        return None
    found = rows(text)
    m = _NAME.fullmatch(path.name)
    prefix = m["p"] if m else path.name
    try:
        when = datetime.strptime(m["s"], "%Y%m%d-%H%M%S") if m else None
    except ValueError:
        when = None
    route = ""
    stage = 1
    folder = None
    for r in found:
        if r.what.startswith("Route: native"):
            route = "native"
        elif r.what.startswith("Route: wine"):
            route = route or "wine"
        if r.what.startswith("Started Setup"):
            route = "proton" if "under Proton" in r.what else "wine"
        if r.what.startswith(("Started the unpack", "Started Setup")):
            stage = 2
        d = _DEST.search(r.why)
        if r.what.startswith("Destination:") and d:
            folder = Path(d["d"])
    end = found[-1] if found and _is_end(found[-1]) else None
    state = state_of(end.what if end else None)
    if state == "built":
        stage = 3
    if end is not None:
        outcome = window_words(end.what)
        outcome = outcome if outcome.endswith((".", "!", "?")) else outcome + "."
    else:
        outcome = "The run left no end row; gitfurl may have been closed during it."
    if folder is None or not folder.is_dir():
        folder = prefixes_root() / prefix  # Open folder checks that it is there
    return PastRun(path, prefix, when, route, state, stage, outcome, tlmod.log_for(path),
                   folder, tuple(found))


def _is_end(row: Row) -> bool:
    """The last row is the end row unless it is a step that never ends a run."""
    return not row.what.startswith((
        "Started ", "Route:", "Prefix ", "Creating the prefix", "Destination:", "Opened ",
        "Data block", "You approved", "Detected ", "Reason for the route", "Warning:"))


def past_runs(log_dir: Path | None = None, most: int = MOST) -> list[PastRun]:
    """The newest `most` runs in the log folder, newest first."""
    from gitfurl.runner import logs_root

    log_dir = logs_root() if log_dir is None else Path(log_dir)
    found = []
    for path in reversed(tlmod.kept(log_dir)[-most:]):
        run = read_run(path)
        if run is not None:
            found.append(run)
    return found
