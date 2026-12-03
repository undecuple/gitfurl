"""`--json` for the command line: one structure that the text output and the JSON both render.

A command that supports --json writes what it would print through an Out object instead of
print(). Without --json, Out prints each line at once, so the text and its order stay as
they were. With --json, Out keeps the same facts under stable keys and writes one JSON
object at the end ("schema": "gitfurl.<thing>/1"); the text lines of a section are kept as
they would be printed (without their indent). Errors still go to stderr, and on an error no
JSON is written.

The schemas are documented in docs/cli.md ("JSON output"). Nothing here runs a program or
writes a file.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

DOCTOR = "gitfurl.doctor/1"
PLAN = "gitfurl.plan/1"
PREFIXES = "gitfurl.prefixes/1"
CHECK = "gitfurl.check/1"  # built by gitfurl.checkfiles.data
SURVEY = "gitfurl.survey/1"  # built by gitfurl.survey.data

# The keys of each schema, in their order. The tests pin these.
PLAN_KEYS = ("schema", "command", "dry_run", "route", "installer", "prefix", "prefix_path",
             "preview", "argv", "working_dir", "env", "sections", "stops", "notes", "methods")
DOCTOR_KEYS = ("schema", "platform", "machine", "tools", "clamscan", "native_decoders",
               "memory_limit", "games_folder", "portable", "package_previews", "notes")
PREFIXES_KEYS = ("schema", "prefix_root", "games_folder", "prefixes", "notes")
CHECK_KEYS = ("schema", "prefix", "prefix_path", "has_record", "records", "files", "checked",
              "matched", "changed_count", "missing_count", "unreadable", "duplicates",
              "changed", "missing", "stopped",
              "summary", "notes")
SURVEY_KEYS = ("schema", "folder", "depth", "images", "complete", "stopped", "rows", "totals",
               "notes")
SURVEY_ROW_KEYS = ("path", "result", "kind", "route", "why", "write_bytes", "write_bytes_partial",
                   "memory_bytes", "archives", "blocking", "md5_list", "on_disc")


def plain(value):
    """Paths as strings, tuples as lists, for json.dumps."""
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    return value


def methods_data(named, unknown: bool) -> list[dict]:
    """The plan's "methods": each method that keeps the native route out, with its status
    from farc.METHOD_STATUS ("planned" or "needs-setup"); a method gitfurl does not
    recognise is one entry with "name" and "status" null (its name is never shown)."""
    from gitfurl.farc import method_status

    rows = [{"name": n, "status": method_status(n) or None} for n in named]
    if unknown:
        rows.append({"name": None, "status": None})
    return rows


def write(data: dict) -> None:
    """One JSON object on stdout."""
    sys.stdout.write(json.dumps(plain(data), indent=2, ensure_ascii=False) + "\n")


class Out:
    """What a command shows, as text lines (printed at once) or as data (written by finish)."""

    def __init__(self, json_mode: bool, schema: str, keys: tuple[str, ...]):
        self.json = json_mode
        self.data: dict = {k: None for k in keys}
        self.data["schema"] = schema
        for key, empty in (("sections", dict), ("stops", list), ("notes", list),
                           ("prefixes", list), ("methods", list)):
            if key in self.data:
                self.data[key] = empty()

    def text(self, line: str) -> None:
        """A line the text shows that carries no fact of its own (a heading)."""
        if not self.json:
            print(line)

    def field(self, key: str, value, line: str | None = None) -> None:
        """A fact under `key`; `line` is how the text shows it (None: not shown)."""
        assert key in self.data, key
        self.data[key] = plain(value)
        if line is not None and not self.json:
            print(line)

    def section(self, name: str, lines, indent: str = "", heading: str | None = None) -> None:
        """Lines of the text under sections[name] (added to the ones already there)."""
        lines = [str(ln) for ln in lines]
        if self.json:
            if lines or heading is not None:
                self.data["sections"].setdefault(name, []).extend(lines)
            return
        if heading is not None:
            print(heading)
        for line in lines:
            print(f"{indent}{line}")

    def note(self, line: str) -> None:
        if self.json:
            self.data["notes"].append(line)
        else:
            print(line)

    def stop(self, detail: str, line: str) -> None:
        """What would stop a real run (a dry run's "a real run would stop now: ...")."""
        if self.json:
            self.data["stops"].append(detail)
        else:
            print(line)

    def finish(self, stray: str = "") -> None:
        """Write the JSON object (only with --json). `stray` is text something printed
        directly while the command ran; it is kept in the notes, never lost or mixed in."""
        if not self.json:
            return
        if stray.strip() and "notes" in self.data:
            self.data["notes"].extend(ln for ln in stray.splitlines() if ln.strip())
        write(self.data)


@contextlib.contextmanager
def held(out: Out):
    """With --json: anything printed straight to stdout inside the block is held back (and
    later passed to finish); stdout carries only the JSON object."""
    if not out.json:
        yield None
        return
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        yield buf


# ---- gitfurl cli doctor --json ---------------------------------------------------------------

DOCTOR_DONE = "Nothing was installed or changed."


def doctor_data(report: dict) -> dict:
    """gitfurl.doctor/1 from the dict run_doctor() returns, the one doctor.format_report
    prints: the same probes, run once."""
    from gitfurl.doctor import ToolReport, clamscan_facts, dependency_previews

    tools = {t.name: {"path": plain(t.path), "version": t.version, "problem": t.problem}
             for t in report.values() if isinstance(t, ToolReport)}
    scan = report.get("clamscan")
    clam = None
    if isinstance(scan, ToolReport) and not scan.problem:
        engine, database = clamscan_facts(scan)
        clam = {"engine": engine, "database": database}
    return {
        "schema": DOCTOR,
        "platform": report.get("platform"),
        "machine": report.get("resources") or None,
        "tools": tools,
        "clamscan": clam,
        "native_decoders": report.get("native") or None,
        "memory_limit": report.get("memory_limit") or None,
        "games_folder": report.get("games_folder") or None,
        "portable": list(report.get("portable") or ()),
        "package_previews": [{"purpose": p, "command": c}
                             for p, c in dependency_previews(report)],
        "notes": [DOCTOR_DONE],
    }
