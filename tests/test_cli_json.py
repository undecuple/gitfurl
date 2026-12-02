"""`--json` on doctor, prefix list and the dry runs of install, extract and extract-inno.

Each JSON object parses, carries its schema, has the pinned keys, and says the same facts as
the text output of the same command. A dry run with --json starts no process, and a real run
with --json is refused before anything is read. Synthetic installers and temp folders only."""
from __future__ import annotations

import io
import json
import subprocess
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import pytest

try:  # pytest puts tests/ on sys.path
    import inno_writer as w
    from farc_writer import F, make_archive
    from test_setup_choices import spec
except ImportError:
    from tests import inno_writer as w
    from tests.farc_writer import F, make_archive
    from tests.test_setup_choices import spec

from gitfurl import cli, gamesfolder, jsonout, paths
from gitfurl.doctor import ToolReport, format_report


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def no_process():
    """subprocess.run and Popen raise: nothing may be started."""
    boom = mock.Mock(side_effect=AssertionError("a process was started"))
    return mock.patch.multiple(subprocess, run=boom, Popen=boom)


@pytest.fixture
def home(tmp_path, monkeypatch):
    for key in ("XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME",
                paths.ENV):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(paths, "program_dir", lambda: None)
    gamesfolder.clear_run()
    return tmp_path


def text_and_json(*argv):
    """(text stdout, the JSON object) of the same command, both with status 0; the JSON run
    starts no process. Free memory and space are fixed, so both runs measure the same."""
    usage = mock.Mock(total=100 * 2**30, used=50 * 2**30, free=50 * 2**30)
    with mock.patch("gitfurl.preflight.memory_available", return_value=8 * 2**30), \
            mock.patch("gitfurl.preflight.shutil.disk_usage", return_value=usage):
        code, text, err = run_cli(*argv)
        assert code == 0, err
        with no_process():
            code, raw, err = run_cli(*argv, "--json")
    assert code == 0, err
    data = json.loads(raw)
    assert raw.lstrip().startswith("{") and raw.rstrip().endswith("}")
    return text, data


def assert_plan_agrees(text: str, data: dict) -> None:
    assert data["schema"] == "gitfurl.plan/1"
    assert tuple(data) == jsonout.PLAN_KEYS
    assert data["dry_run"] is True
    for lines in data["sections"].values():
        for line in lines:
            assert line in text, line
    for note in data["notes"]:
        assert note in text, note
    for stop in data["stops"]:
        assert f"would stop now: {stop}" in text, stop
    assert str(data["prefix_path"]) in text or data["route"] != "wine"
    shown = sum(len(v) for v in data["sections"].values()) + len(data["notes"]) \
        + len(data["stops"])
    assert shown >= 5


# ---- the plan ------------------------------------------------------------------------------

def test_install_dry_run_wine_route(home):
    setup = home / "inst" / "setup.exe"
    setup.parent.mkdir()
    setup.write_bytes(b"MZ\0\0not a known format")
    text, data = text_and_json("install", str(setup), "--dry-run", "--no-memory-limit")
    assert_plan_agrees(text, data)
    assert (data["command"], data["route"], data["prefix"]) == ("install", "wine", "default")
    assert data["installer"] == str(setup)
    assert f"command:     {data['preview']}" in text
    assert data["argv"][-1] == str(setup) and str(setup) in data["preview"]
    assert f"working dir: {data['working_dir']}" in text
    for k, v in data["env"].items():
        assert f"env:         {k}={v}" in text
    assert data["env"]["WINEPREFIX"] == data["prefix_path"]
    assert {"desktop", "prerequisites", "detection", "preflight"} <= set(data["sections"])
    assert "route: wine (chosen by gitfurl)" in "\n".join(data["sections"]["detection"])


class InnoSetup:
    def __init__(self, base: Path):
        self.src = base / "src"
        self.src.mkdir()
        self.setup = self.src / "setup.exe"
        self.prefix = base / ".local/share/gitfurl/prefixes/p1"

    def write(self, sp=None):
        data, _ = w.build(sp or spec())
        self.setup.write_bytes(data)


def test_install_dry_run_with_setup_choices_and_notes(home):
    s = InnoSetup(home)
    s.write()
    text, data = text_and_json("install", str(s.setup), "--prefix", "p1", "--dry-run",
                               "--unattended", "--no-memory-limit", "--keep-bad-file-crc")
    assert_plan_agrees(text, data)
    choices = data["sections"]["setup_choices"]
    assert choices[0] == "Setup's choices: the questions, with the script's defaults:"
    assert any("/TYPE=full" in ln for ln in data["sections"]["setup_folder"] + choices)
    assert "setup_prompts" in data["sections"]
    assert any(n.startswith("--keep-bad-file-crc does not apply") for n in data["notes"])


def _native(s: InnoSetup) -> None:
    s.write(spec(files=[]))
    (s.src / "music-01.bin").write_bytes(make_archive(
        [("storing", [F("Game.exe", b"MZ" + bytes(300))])], ("",)))
    (s.prefix / "drive_c" / "users" / "tester").mkdir(parents=True)


def test_install_dry_run_native_route_with_a_stop(home):
    s = InnoSetup(home)
    _native(s)
    (s.prefix / "drive_c" / "Games" / "p1").mkdir(parents=True)  # the target exists already
    text, data = text_and_json("install", str(s.setup), "--prefix", "p1", "--dry-run",
                               "--route", "native", "--wine-addons")
    assert_plan_agrees(text, data)
    assert data["route"] == "native"
    assert data["preview"] is None and data["argv"] is None and data["env"] is None
    assert data["prefix_path"] == str(s.prefix)
    assert "plan" in data["sections"]
    assert any(n.startswith("--wine-addons does not apply") for n in data["notes"])
    assert data["stops"], text


def test_extract_dry_run(home):
    s = InnoSetup(home)
    _native(s)
    text, data = text_and_json("extract", str(s.setup), "--prefix", "p1", "--dry-run")
    assert_plan_agrees(text, data)
    assert (data["command"], data["route"]) == ("extract", "native")
    assert list(data["sections"]) == ["plan"]


def test_extract_inno_dry_run(home):
    s = InnoSetup(home)
    s.write()
    (s.prefix / "drive_c").mkdir(parents=True)
    text, data = text_and_json("extract-inno", str(s.setup), "--prefix", "p1", "--dry-run",
                               "--type", "custom", "--components", "voices\\de")
    assert_plan_agrees(text, data)
    assert (data["command"], data["route"]) == ("extract-inno", "inno-files")
    assert any("[Files] 5 (2 kept, 3 left out)" in ln for ln in data["sections"]["setup_choices"])
    assert data["sections"]["setup_choices"][0].endswith("your answers:")


@pytest.mark.parametrize("command", ["install", "extract", "extract-inno"])
def test_a_real_run_with_json_is_refused(home, command):
    setup = home / "setup.exe"
    setup.write_bytes(b"MZ\0\0")
    with no_process():
        code, out, err = run_cli(command, str(setup), "--prefix", "p1", "--yes", "--json")
    assert (code, out) == (1, "")
    assert "--json works only with --dry-run" in err and "Nothing was run" in err
    assert not (home / ".local").exists()


def test_an_error_writes_no_json(home):
    code, out, err = run_cli("install", str(home / "missing.exe"), "--dry-run", "--json")
    assert (code, out) == (1, "")
    assert "not found" in err


def test_a_disc_image_with_json_is_refused(home):
    image = home / "disc.iso"
    image.write_bytes(b"x")
    with mock.patch.object(cli, "probe_disc", return_value=object()), no_process():
        code, out, err = run_cli("install", str(image), "--dry-run", "--json")
    assert (code, out) == (1, "")
    assert "disc image" in err


# ---- doctor --------------------------------------------------------------------------------

def _report():
    return {
        "resources": "4 CPU threads, 8.0 GB memory available",
        "platform": "Linux 6.1 (x86_64)",
        "wine": ToolReport("wine", "/usr/bin/wine", "wine-9.0", None),
        "bwrap": ToolReport("bwrap", None, None, "not found on PATH"),
        "umu": ToolReport("umu-run", None, None, "not found on PATH"),
        "innoextract": ToolReport("innoextract", None, None, "not found on PATH"),
        "clamscan": ToolReport("clamscan", "/usr/bin/clamscan",
                               "ClamAV 1.4.1/27400/Mon Nov 30 09:00:00 2026", None),
        "xdotool": ToolReport("xdotool", None, None, "not found on PATH"),
        "tkinter": ToolReport("tkinter", None, "available (importable)", None),
        "memory_limit": "unavailable (no user manager); runs need --no-memory-limit",
        "native": "cm, rolz, tor, grzip, mpz, bz3",
        "games_folder": "/home/u/.local/share/gitfurl/prefixes (default)",
        "portable": [],
    }


def test_doctor_json_agrees_with_the_text(home):
    with mock.patch.object(cli, "run_doctor", side_effect=_report):
        code, text, _ = run_cli("doctor")
        assert code == 0
        code, raw, _ = run_cli("doctor", "--json")
    assert code == 0
    data = json.loads(raw)
    assert data["schema"] == "gitfurl.doctor/1"
    assert tuple(data) == jsonout.DOCTOR_KEYS
    assert text == format_report(_report()) + "\n"
    assert set(data["tools"]) == {"wine", "bwrap", "umu-run", "innoextract", "clamscan",
                                  "xdotool", "tkinter"}
    for name, t in data["tools"].items():
        assert set(t) == {"path", "version", "problem"}
        if name == "clamscan":
            continue
        assert (t["problem"] or t["version"]) in text, name
        if t["path"]:
            assert f"at {t['path']}" in text
    assert data["clamscan"]["engine"] == "ClamAV 1.4.1"
    assert f"clamscan: {data['clamscan']['engine']} at /usr/bin/clamscan" in text
    for line in data["clamscan"]["database"]:
        assert f"  {line}" in text
    for key, label in (("machine", "machine"), ("native_decoders", "native decoders"),
                       ("memory_limit", "memory limit"), ("games_folder", "games folder")):
        assert f"{label}: {data[key]}" in text
    assert data["notes"] == ["Nothing was installed or changed."]
    assert text.rstrip().endswith(data["notes"][-1])


def test_doctor_json_lists_the_package_previews(home):
    with mock.patch.object(cli, "run_doctor", side_effect=_report), \
            mock.patch("gitfurl.doctor.shutil.which", return_value="/usr/bin/apt-get"), \
            mock.patch("platform.freedesktop_os_release", return_value={"ID": "debian"}):
        _, text, _ = run_cli("doctor")
        _, raw, _ = run_cli("doctor", "--json")
    previews = json.loads(raw)["package_previews"]
    assert previews and all(set(p) == {"purpose", "command"} for p in previews)
    for p in previews:
        assert f"    {p['command']}" in text and f"  {p['purpose']}:" in text


# ---- prefix list ---------------------------------------------------------------------------

def test_prefix_list_json_agrees_with_the_text(home):
    root = home / ".local/share/gitfurl/prefixes"
    for name in ("two", "one"):
        (root / name).mkdir(parents=True)
    text, data = text_and_json("prefix", "list")
    assert data["schema"] == "gitfurl.prefixes/1"
    assert tuple(data) == jsonout.PREFIXES_KEYS
    assert data["prefixes"] == ["one", "two"]
    assert data["prefix_root"] == str(root)
    assert text.splitlines() == [f"prefix root: {data['prefix_root']}",
                                 f"games folder: {data['games_folder']}", "one", "two"]
    assert data["notes"] == []


def test_prefix_list_json_without_prefixes(home):
    text, data = text_and_json("prefix", "list")
    assert data["prefixes"] == [] and "(no prefixes)" in text


# ---- the Out object ------------------------------------------------------------------------

def test_stray_text_goes_into_the_notes_not_around_the_json():
    out = jsonout.Out(True, jsonout.PLAN, jsonout.PLAN_KEYS)
    buf = io.StringIO()
    with redirect_stdout(buf):
        with jsonout.held(out) as held:
            print("something printed directly")
            out.note("a note")
        out.finish(held.getvalue())
    data = json.loads(buf.getvalue())
    assert data["notes"] == ["a note", "something printed directly"]


def test_text_mode_prints_at_once_in_order():
    out = jsonout.Out(False, jsonout.PLAN, jsonout.PLAN_KEYS)
    buf = io.StringIO()
    with redirect_stdout(buf):
        out.note("first")
        out.section("x", ["a", "b"], indent="  ", heading="head:")
        out.field("preview", "cmd", "command: cmd")
        out.field("argv", ["cmd"])
        out.stop("full", "would stop: full")
        out.finish()
    assert buf.getvalue() == "first\nhead:\n  a\n  b\ncommand: cmd\nwould stop: full\n"
