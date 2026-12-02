"""gitfurl's record of a prefix (gitfurl.prefixrecord): the runtime that built it, the program
the user chose, and the start command (text only). Synthetic prefixes in temporary folders and
fake runners only; no Wine, and no program is started (the quoting test runs /bin/sh with a
stand-in script that only prints its arguments)."""

import contextlib
import io
import os
import shlex
import shutil
import stat
import subprocess
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gitfurl import cli, paths
from gitfurl import prefixrecord as pr
from gitfurl.changes import ChangeReport
from gitfurl.prefix_delete import perform_delete_prefix, plan_delete_prefix
from gitfurl.prefixes import INCOMPLETE_MARKER, MENU_BUILDER_OFF, create_prefix
from gitfurl.runner import InstallPlan, RunOptions, run_with_prefix
from gitfurl.setup_entries import shortcut_text

NONE = {"running": lambda _p: None, "using": lambda _p: None}


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def ok(argv, **_kw):
    return subprocess.CompletedProcess(argv, 0)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(os.path.realpath(tmp.name))
        self.env = {"HOME": str(self.base), "XDG_DATA_HOME": str(self.base / "data"),
                    "XDG_STATE_HOME": str(self.base / "state"),
                    "PATH": os.environ.get("PATH", "")}
        patcher = mock.patch.dict("os.environ", self.env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = self.base / "data" / "gitfurl" / "prefixes"
        self.records = self.base / "state" / "gitfurl" / "prefix-records"

    def prefix(self, name="p1"):
        p = self.root / name
        (p / "drive_c" / "windows" / "system32").mkdir(parents=True, exist_ok=True)
        return p

    def exe(self, prefix, rel, size=10):
        f = prefix / "drive_c" / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"\0" * size)
        return f

    def fake_wine(self, folder="bin", name="wine", mode=0o700):
        """A stand-in wine file (never run here): it must be there and executable."""
        d = self.base / folder
        d.mkdir(parents=True, exist_ok=True)
        tool = d / name
        tool.write_text("#!/bin/sh\nexit 99\n")
        tool.chmod(mode)
        return str(tool)


class RuntimeRecordTests(Base):
    def test_creating_a_prefix_records_the_wine_runtime_0600(self):
        wine = self.fake_wine()
        self.assertEqual(create_prefix("p1", wine, run=ok), 0)
        path = self.records / "p1.json"
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        rt = pr.load("p1").runtime
        self.assertEqual((rt.kind, rt.tool, rt.version, rt.how),
                         ("wine", wine, None, "prefix creation"))
        self.assertEqual(pr.runtime_line("p1"),
                         f"runtime: Wine ({wine}, version not recorded); recorded at "
                         "prefix creation")

    def test_a_failed_wineboot_records_nothing(self):
        create_prefix("p1", "/x/wine", run=lambda argv, **kw: subprocess.CompletedProcess(argv, 1))
        self.assertFalse((self.records / "p1.json").exists())
        self.assertTrue((self.root / "p1" / INCOMPLETE_MARKER).exists())

    def test_proton_prefix_is_recorded_as_proton(self):
        create_prefix("p1", "/x/umu-run", run=ok,
                      extra_env={"PROTONPATH": "/x/proton", "GAMEID": "umu-0"})
        rt = pr.load("p1").runtime
        self.assertEqual((rt.kind, rt.proton_path), ("proton", "/x/proton"))

    def test_running_setup_records_the_runtime(self):
        prefix = self.prefix()
        setup = self.base / "setup.exe"
        setup.write_bytes(b"MZ")
        plan = InstallPlan(argv=["wine", str(setup)], prefix=prefix, cwd=self.base,
                           env_overrides={"WINEPREFIX": str(prefix)})
        run_with_prefix(plan, "/x/bin/wine", False, None, ok, options=RunOptions())
        rt = pr.load("p1").runtime
        self.assertEqual((rt.kind, rt.tool, rt.how), ("wine", "/x/bin/wine", "Setup run"))

    def test_older_prefix_without_a_record(self):
        self.prefix()
        self.assertIsNone(pr.load("p1").runtime)
        self.assertEqual(pr.runtime_line("p1"), pr.NOT_RECORDED)

    def test_a_record_of_another_games_folder_is_not_used(self):
        create_prefix("p1", "/x/wine", run=ok)
        raw = (self.records / "p1.json").read_text().replace(str(self.root), "/elsewhere")
        (self.records / "p1.json").write_text(raw)
        self.assertIsNone(pr.load("p1").runtime)
        self.assertIsNone(pr.existing("p1"))

    def test_a_link_in_place_of_the_record_is_not_written_through(self):
        self.records.mkdir(parents=True)
        target = self.base / "elsewhere.json"
        target.write_text("{}")
        os.symlink(target, self.records / "p1.json")
        self.assertIn("not written", pr.record_runtime("p1", "/x/wine", "Setup run"))
        self.assertEqual(target.read_text(), "{}")

    def test_a_run_in_another_folder_of_that_name_records_nothing(self):
        other = self.base / "other games" / "p1"
        (other / "drive_c").mkdir(parents=True)
        why = pr.record_runtime("p1", "/x/wine", "Setup run", prefix=other)
        self.assertIn("is not the prefix p1 of the current games folder", why)
        self.assertFalse((self.records / "p1.json").exists())
        self.assertIsNone(pr.record_runtime("p1", "/x/wine", "Setup run",
                                            prefix=self.root / "p1"))
        self.assertEqual(pr.load("p1").runtime.tool, "/x/wine")

    def test_a_linked_records_folder_is_refused(self):
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        (self.base / "state" / "gitfurl").mkdir(parents=True)
        os.symlink(elsewhere, self.records)
        self.assertIn("is a link", pr.record_runtime("p1", "/x/wine", "Setup run"))
        self.assertEqual(os.listdir(elsewhere), [])
        (elsewhere / "p1.json").write_text("{}")
        with self.assertRaises(OSError):
            pr.forget("p1")
        self.assertTrue((elsewhere / "p1.json").exists())

    def test_a_linked_state_folder_is_refused(self):
        elsewhere = self.base / "elsewhere"
        elsewhere.mkdir()
        (self.base / "state").mkdir()
        os.symlink(elsewhere, self.base / "state" / "gitfurl")
        self.assertIn("is a link", pr.record_runtime("p1", "/x/wine", "Setup run"))
        self.assertEqual(os.listdir(elsewhere), [])

    def test_the_plans_say_so(self):
        with mock.patch("shutil.which", return_value="/x/wine"), \
                mock.patch("gitfurl.prefixes.run_in_group", return_value=ok([])):
            code, out, _ = run_cli("prefix", "create", "p1", "--yes")
        self.assertEqual(code, 0)
        self.assertIn(pr.RECORD_LINE, out)
        self.assertEqual(pr.load("p1").runtime.tool, "/x/wine")


class PortableTests(Base):
    def test_portable_mode_keeps_the_record_in_the_portable_folder(self):
        data = self.base / "stick" / "gitfurl-data"
        data.mkdir(parents=True, mode=0o700)
        with mock.patch.dict("os.environ", {paths.ENV: str(data)}), \
                mock.patch.object(paths, "program_dir", lambda: None):
            create_prefix("p1", "/x/wine", run=ok)
            self.assertEqual(pr.records_dir(), data / "prefix-records")
            self.assertEqual(pr.load("p1").runtime.tool, "/x/wine")
        path = data / "prefix-records" / "p1.json"
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertFalse(self.records.exists())


class ListingTests(Base):
    def test_lists_exe_names_skips_links_and_windows_and_reads_nothing(self):
        p = self.prefix()
        self.exe(p, "windows/system32/notepad.exe")
        self.exe(p, "Games/G/Game.exe", 500)
        self.exe(p, "Games/G/unins000.exe", 900)
        self.exe(p, "Games/G/readme.txt")
        secret = self.exe(p, "Games/G/locked.exe", 5)
        os.chmod(secret, 0)  # listed by name although it cannot be read
        self.addCleanup(os.chmod, secret, 0o600)
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "Other.exe").write_bytes(b"x")
        os.symlink(outside / "Other.exe", p / "drive_c" / "Games" / "G" / "Linked.exe")
        os.symlink(outside, p / "drive_c" / "Games" / "linked-dir")
        with mock.patch("builtins.open", side_effect=AssertionError("read")), \
                mock.patch("os.open", side_effect=AssertionError("opened")):
            found = pr.list_programs(p)
        self.assertEqual(found, [("Games/G/Game.exe", 500), ("Games/G/locked.exe", 5),
                                 ("Games/G/unins000.exe", 900)])

    def test_the_guess_is_never_chosen(self):
        p = self.prefix()
        self.exe(p, "Games/G/Game.exe", 500)
        self.exe(p, "Games/G/setup.exe", 900)
        found = pr.list_programs(p)
        self.assertEqual(pr.guess(found), "Games/G/Game.exe")
        self.assertIsNone(pr.load("p1").program)
        code, _, err = run_cli("prefix", "start-command", "p1")
        self.assertEqual(code, 2, err)

    def test_a_cut_short_listing_says_so(self):
        p = self.prefix()
        for i in range(5):
            self.exe(p, f"G{i}/g{i}.exe")
        full = pr.list_programs(p)
        self.assertEqual((len(full), full.truncated), (5, False))
        short = pr.list_programs(p, limit=3)
        self.assertEqual((len(short), short.truncated), (3, True))
        few = pr.list_programs(p, max_entries=2)
        self.assertTrue(few.truncated)
        self.assertEqual(few, [])
        shallow = self.exe(p, "Top.exe")
        self.assertIn(("Top.exe", shallow.stat().st_size), pr.list_programs(p, limit=1))

    def test_listing_stops_after_the_time_cap(self):
        p = self.prefix()
        for i in range(5):
            self.exe(p, f"G{i}/g{i}.exe")
        self.exe(p, "Top.exe")
        ticks = iter(range(100))
        # the clock moves 1 s per look; 2.5 s allow drive_c and one more folder
        short = pr.list_programs(p, max_seconds=2.5, clock=lambda: next(ticks))
        self.assertTrue(short.truncated)
        self.assertIn(("Top.exe", 10), short)
        self.assertLess(len(short), 6)
        full = pr.list_programs(p, max_seconds=1000, clock=iter(range(100)).__next__)
        self.assertEqual((len(full), full.truncated), (6, False))
        self.assertEqual(pr.MAX_SECONDS, 2.0)

    def test_no_drive_c(self):
        (self.root / "p1").mkdir(parents=True)
        self.assertEqual(pr.list_programs(self.root / "p1"), [])


class ChoiceTests(Base):
    def test_choose_saves_the_windows_path(self):
        p = self.prefix()
        self.exe(p, "Games/G/Game.exe")
        prog = pr.choose_program("p1", "Games/G/Game.exe")
        self.assertEqual(prog.windows(), "C:\\Games\\G\\Game.exe")
        self.assertEqual(pr.load("p1").program.path, "Games/G/Game.exe")
        self.assertEqual(stat.S_IMODE((self.records / "p1.json").stat().st_mode), 0o600)

    def test_refusals(self):
        p = self.prefix()
        self.exe(p, "Games/G/Game.exe")
        self.exe(p, "Games/G/notes.txt")
        outside = self.base / "outside"
        outside.mkdir()
        (outside / "x.exe").write_bytes(b"x")
        os.symlink(outside / "x.exe", p / "drive_c" / "Games" / "G" / "Link.exe")
        os.symlink(outside, p / "drive_c" / "Linked")
        (p / "drive_c" / "Dir.exe").mkdir()
        for rel in ("Games/G/notes.txt", "Games/G/Link.exe", "Linked/x.exe", "Dir.exe",
                    "../outside/x.exe", "/etc/x.exe", "Games/G/Missing.exe",
                    "Games\\G\\Game.exe"):
            with self.subTest(rel=rel), self.assertRaises(pr.RecordRefused):
                pr.choose_program("p1", rel)
        (p / INCOMPLETE_MARKER).write_bytes(b"")
        with self.assertRaises(pr.RecordRefused):
            pr.choose_program("p1", "Games/G/Game.exe")
        self.assertIsNone(pr.load("p1").program)


class StartCommandTests(Base):
    def test_quoting_spaces_quotes_and_dollar(self):
        if shutil.which("sh") is None:
            self.skipTest("no sh")
        name = "odd"
        weird = self.base / "data dir 'q' $HOME"
        root = weird / "gitfurl" / "prefixes"
        (root / name / "drive_c").mkdir(parents=True)
        rel = "Game's $X `y`/Run \"me\".exe"
        self.exe(root / name, rel)
        tool_dir = self.base / "my tools $PATH"
        tool_dir.mkdir()
        tool = tool_dir / "wine"
        tool.write_text('#!/bin/sh\nprintf "%s\\n" "$WINEPREFIX" "$WINEDLLOVERRIDES" "$@"\n')
        tool.chmod(0o700)
        with mock.patch.dict("os.environ", {"XDG_DATA_HOME": str(weird)}):
            create_prefix_record = pr.record_runtime(name, str(tool), "prefix creation")
            self.assertIsNone(create_prefix_record)
            pr.choose_program(name, rel)
            cmd = pr.start_command(name)
        text = cmd.text()
        self.assertTrue(text.startswith("WINEPREFIX="), text)
        self.assertEqual(shlex.split(text)[-1], "C:\\Game's $X `y`\\Run \"me\".exe")
        done = subprocess.run(["sh", "-c", text], capture_output=True, text=True, timeout=10,
                              env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(done.stdout.splitlines(),
                         [str(root / name), MENU_BUILDER_OFF, "C:\\Game's $X `y`\\Run \"me\".exe"])

    def logs(self):
        d = self.base / "state" / "gitfurl" / "logs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def test_without_a_runtime_record_no_wine_is_guessed(self):
        p = self.prefix()
        self.exe(p, "G/g.exe")
        pr.choose_program("p1", "G/g.exe")
        with self.assertRaises(pr.RecordRefused) as ctx:
            pr.start_command("p1")
        self.assertIn(pr.NOT_RECORDED, str(ctx.exception))
        code, out, err = run_cli("prefix", "start-command", "p1")
        self.assertEqual((code, out), (1, ""))
        self.assertIn(pr.NOT_RECORDED, err)

    def test_an_older_proton_prefix_is_found_in_the_log_and_refused(self):
        p = self.prefix()
        self.exe(p, "G/g.exe")
        pr.choose_program("p1", "G/g.exe")
        (self.logs() / "p1-20261101-100000.log").write_text(
            f"command: /usr/bin/umu-run /in/setup.exe\ncwd: /in\nprefix: {p}\n---\nwine=x\n")
        self.assertEqual(pr.known_runtime("p1").kind, "proton")
        with self.assertRaises(pr.RecordRefused) as ctx:
            pr.start_command("p1")
        self.assertIn(pr.PROTON_NOT_YET, str(ctx.exception))
        code, out, err = run_cli("prefix", "start-command", "p1")
        self.assertEqual((code, out), (1, ""))
        self.assertNotIn("wine", out)

    def test_an_older_proton_prefix_is_found_in_the_event_log(self):
        p = self.prefix()
        self.exe(p, "G/g.exe")
        pr.choose_program("p1", "G/g.exe")
        line = ('{"t": "x", "event": "start", "command": "c", "prefix": "%s", '
                '"wine": "/opt/umu/umu-run"}\n' % p)
        (self.logs() / "p1-20261101-100000.events.jsonl").write_text(line)
        with self.assertRaises(pr.RecordRefused):
            pr.start_command("p1")

    def test_an_older_wine_prefix_uses_the_logged_wine_and_says_so(self):
        p = self.prefix()
        self.exe(p, "G/g.exe")
        pr.choose_program("p1", "G/g.exe")
        logs = self.logs()
        old = self.fake_wine("old/bin")
        (logs / "p1-20261101-100000.log").write_text(
            f"command: /run/systemd-run --scope -- {old} /in/setup.exe\n"
            f"prefix: {p}\n---\n")
        (logs / "p1-20261102-100000.log").write_text(  # newer, but another folder
            "command: /usr/bin/umu-run /in/setup.exe\nprefix: /elsewhere/p1\n---\n")
        (logs / "p1-two-20261103-100000.log").write_text(  # another prefix
            f"command: /usr/bin/umu-run /in/setup.exe\nprefix: {p}\n---\n")
        cmd = pr.start_command("p1")
        self.assertEqual(cmd.argv, [old, "C:\\G\\g.exe"])
        self.assertIn("p1-20261101-100000.log", cmd.notes[0])
        self.assertIn(pr.NOT_RECORDED, pr.runtime_line("p1"))

    def test_proton_prefix_is_refused(self):
        p = self.prefix()
        self.exe(p, "G/g.exe")
        pr.record_runtime("p1", "/x/umu-run", "Setup run", proton_path="/x/proton")
        pr.choose_program("p1", "G/g.exe")
        with self.assertRaises(pr.RecordRefused) as ctx:
            pr.start_command("p1")
        self.assertIn(pr.PROTON_NOT_YET, str(ctx.exception))


class UsableRuntimeTests(Base):
    """The recorded tool and a tool taken from a log must be absolute paths to wine or
    wine64 (the bare word `wine` from the native route too), there and executable."""

    def chosen(self):
        p = self.prefix()
        self.exe(p, "G/g.exe")
        pr.choose_program("p1", "G/g.exe")
        return p

    def set_tool(self, tool, kind="wine"):
        path = self.records / "p1.json"
        raw = json.loads(path.read_text()) if path.exists() else {}
        raw.update(prefix=str(self.root / "p1"), runtime={"kind": kind, "tool": tool})
        self.records.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(raw))

    def refused(self, part):
        with self.assertRaises(pr.RecordRefused) as ctx:
            pr.start_command("p1")
        self.assertIn(part, str(ctx.exception))
        code, out, err = run_cli("prefix", "start-command", "p1")
        self.assertEqual((code, out), (1, ""))
        self.assertIn(part, err)
        return str(ctx.exception)

    def test_a_bad_recorded_tool_is_refused(self):
        self.chosen()
        logs = self.base / "state" / "gitfurl" / "logs"
        logs.mkdir(parents=True)
        good = self.fake_wine()
        (logs / "p1-20261101-100000.log").write_text(  # not used for a bad record
            f"command: {good} /in/setup.exe\nprefix: {self.root / 'p1'}\n---\n")
        for tool in ("bin/wine", "wine64", "/usr/bin/sh", "/x/bin/wine\n/bin/sh",
                     "/x/bin/wine\r", "", None, 7, "/x/" + "a" * 5000 + "/wine"):
            with self.subTest(tool=tool):
                self.set_tool(tool)
                rec = pr.load("p1")
                self.assertIsNone(rec.runtime)
                self.assertTrue(rec.problem.startswith(pr.UNUSABLE), rec.problem)
                self.assertIsNotNone(rec.program)
                self.assertIsNone(pr.known_runtime("p1"))
                self.assertTrue(pr.runtime_line("p1").startswith(pr.UNUSABLE))
                self.assertIn("so no start command is given", self.refused(pr.UNUSABLE))
        self.set_tool("/x/bin/wine", kind="proton")  # a Proton record needs umu-run
        self.assertTrue(pr.load("p1").problem.startswith(pr.UNUSABLE))
        raw = json.loads((self.records / "p1.json").read_text())
        raw["runtime"] = "wine"
        (self.records / "p1.json").write_text(json.dumps(raw))
        self.assertIn("malformed", pr.load("p1").problem)

    def test_wine64_and_the_bare_word_wine_are_accepted(self):
        self.chosen()
        self.set_tool(self.fake_wine(name="wine64"))
        self.assertTrue(pr.start_command("p1").argv[0].endswith("/bin/wine64"))
        self.set_tool("wine")  # the native route records this when it had no wine path
        self.assertEqual(pr.load("p1").runtime.tool, "wine")
        with mock.patch.dict("os.environ", {"PATH": str(self.base / "empty")}):
            self.refused("wine is not there on PATH or not executable")
        self.fake_wine()
        with mock.patch.dict("os.environ", {"PATH": str(self.base / "bin")}):
            self.assertEqual(pr.start_command("p1").argv[0], "wine")

    def test_a_missing_or_non_executable_tool_is_refused(self):
        self.chosen()
        self.set_tool(str(self.base / "gone" / "wine"))
        self.assertIsNotNone(pr.load("p1").runtime)  # the shape is right
        why = self.refused(f"{pr.UNUSABLE}: {self.base / 'gone' / 'wine'} is not there or "
                           "not executable")
        self.assertIn("so no start command is given", why)
        self.assertIn("not executable", pr.runtime_line("p1"))
        self.set_tool(self.fake_wine(name="wine", mode=0o600))
        self.refused("is not there or not executable")
        folder = self.base / "dir" / "wine"
        folder.mkdir(parents=True)
        self.set_tool(str(folder))
        self.refused("is not there or not executable")

    def test_a_missing_tool_from_the_log_is_refused(self):
        p = self.chosen()
        logs = self.base / "state" / "gitfurl" / "logs"
        logs.mkdir(parents=True)
        (logs / "p1-20261101-100000.log").write_text(
            f"command: /gone/bin/wine /in/setup.exe\nprefix: {p}\n---\n")
        self.refused("the wine path taken from gitfurl's log p1-20261101-100000.log: "
                     "/gone/bin/wine is not there or not executable")

    def test_bad_tools_in_a_log_are_not_used(self):
        p = self.chosen()
        logs = self.base / "state" / "gitfurl" / "logs"
        logs.mkdir(parents=True)
        for i, tool in enumerate(("bin/wine", "/usr/bin/sh", "")):
            (logs / f"p1-2026110{i + 1}-100000.events.jsonl").write_text(json.dumps(
                {"event": "start", "prefix": str(p), "wine": tool}) + "\n")
        (logs / "p1-20261105-100000.events.jsonl").write_text(json.dumps(
            {"event": "start", "prefix": str(p), "wine": "/x/bin/wine\n/bin/sh"}) + "\n")
        self.assertIsNone(pr.runtime_from_logs("p1"))
        self.refused(pr.NOT_RECORDED)

    def test_a_malformed_or_oversized_record_is_refused(self):
        self.chosen()
        path = self.records / "p1.json"
        for data in (b"{not json", b"[1, 2]", b"\xff\xfe",
                     json.dumps({"prefix": str(self.root / "p1"), "pad": "x" * pr.MAX_BYTES,
                                 "runtime": {"kind": "wine", "tool": self.fake_wine()}}
                                ).encode()):
            with self.subTest(data=data[:20]):
                path.write_bytes(data)
                rec = pr.load("p1")
                self.assertIsNone(rec.runtime)
                self.assertIsNone(rec.program)
                self.assertTrue(rec.problem.startswith(pr.UNUSABLE), rec.problem)
                self.refused(pr.UNUSABLE)

    def test_a_linked_record_is_not_read(self):
        self.chosen()
        target = self.base / "elsewhere.json"
        target.write_text(json.dumps({"prefix": str(self.root / "p1"),
                                      "runtime": {"kind": "wine", "tool": self.fake_wine()},
                                      "program": {"path": "G/g.exe"}}))
        (self.records / "p1.json").unlink()
        os.symlink(target, self.records / "p1.json")
        rec = pr.load("p1")
        self.assertEqual((rec.runtime, rec.program), (None, None))
        self.assertTrue(rec.problem.startswith(pr.UNUSABLE))

    def test_a_linked_log_is_not_read(self):
        p = self.chosen()
        logs = self.base / "state" / "gitfurl" / "logs"
        logs.mkdir(parents=True)
        real = self.base / "real.log"
        real.write_text(f"command: {self.fake_wine()} /in/setup.exe\nprefix: {p}\n---\n")
        os.symlink(real, logs / "p1-20261101-100000.log")
        self.assertIsNone(pr.runtime_from_logs("p1"))  # O_NOFOLLOW: the link is not opened
        (logs / "p1-20261101-100000.log").unlink()
        (logs / "p1-20261101-100000.log").write_text(real.read_text())
        self.assertIsNotNone(pr.runtime_from_logs("p1"))  # the same text, not a link

    def test_only_the_newest_50_logs_are_read(self):
        p = self.chosen()
        logs = self.base / "state" / "gitfurl" / "logs"
        logs.mkdir(parents=True)
        wine = self.fake_wine()
        (logs / "p1-20250101-000000.log").write_text(  # the oldest names the wine
            f"command: {wine} /in/setup.exe\nprefix: {p}\n---\n")
        for i in range(pr.MAX_LOGS - 1):
            (logs / f"p1-20260101-{i:06d}.log").write_text("prefix: /elsewhere\n---\n")
        self.assertEqual(pr.runtime_from_logs("p1").tool, wine)  # 50 files: still read
        (logs / "p1-20270101-000000.log").write_text("prefix: /elsewhere\n---\n")
        self.assertIsNone(pr.runtime_from_logs("p1"))  # now the 51st newest

    def test_only_the_first_64_kib_of_a_log_are_read(self):
        p = self.chosen()
        logs = self.base / "state" / "gitfurl" / "logs"
        logs.mkdir(parents=True)
        wine = self.fake_wine()
        tail = f"command: {wine} /in/setup.exe\nprefix: {p}\n---\n"
        log = logs / "p1-20261101-100000.log"
        log.write_text("scan: " + "x" * (pr.LOG_HEAD - 10) + "\n" + tail)
        self.assertIsNone(pr.runtime_from_logs("p1"))
        log.write_text("scan: " + "x" * (pr.LOG_HEAD - 200) + "\n" + tail)
        self.assertEqual(pr.runtime_from_logs("p1").tool, wine)


class CliTests(Base):
    def test_exit_codes(self):
        p = self.prefix()
        self.exe(p, "G/g.exe")
        wine = self.fake_wine()
        pr.record_runtime("p1", wine, "prefix creation")
        code, out, err = run_cli("prefix", "start-command", "p1")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("no program chosen", err)
        pr.choose_program("p1", "G/g.exe")
        with mock.patch("subprocess.run") as run, mock.patch("subprocess.Popen") as popen:
            code, out, err = run_cli("prefix", "start-command", "p1")
        run.assert_not_called()
        popen.assert_not_called()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, f"WINEPREFIX={p} WINEDLLOVERRIDES={MENU_BUILDER_OFF} "
                              f"{wine} 'C:\\G\\g.exe'\n")
        self.assertEqual(run_cli("prefix", "start-command", "bad name")[0], 1)
        pr.record_runtime("p1", "/x/umu-run", "Setup run", proton_path="/x/proton")
        code, _, err = run_cli("prefix", "start-command", "p1")
        self.assertEqual(code, 1)
        self.assertIn(pr.PROTON_NOT_YET, err)

    def test_completions_offer_prefix_names_for_it(self):
        from gitfurl import completions

        for shell in completions.SHELLS:
            code, text, _ = run_cli("completions", shell)
            self.assertEqual(code, 0)
            self.assertIn("start-command", text)
        action = next(a for a in _sub(cli.build_parser(), "prefix", "start-command")._actions
                      if a.dest == "name")
        self.assertEqual(action.complete, "prefix")


def _sub(parser, *names):
    import argparse

    for name in names:
        act = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        parser = act.choices[name]
    return parser


class MenuBuilderTests(Base):
    def test_every_wine_command_has_the_menu_builder_off(self):
        captured = []
        create_prefix("p1", self.fake_wine(),
                      run=lambda argv, env, **kw: captured.append(env) or ok(argv))
        self.assertIn(MENU_BUILDER_OFF, captured[0]["WINEDLLOVERRIDES"].split(";"))
        p = self.root / "p1"
        self.exe(p, "G/g.exe")
        pr.choose_program("p1", "G/g.exe")
        self.assertEqual(pr.start_command("p1").env["WINEDLLOVERRIDES"], MENU_BUILDER_OFF)
        text = shortcut_text("G", p, "p1", "C:\\G\\g.exe", [], None)
        self.assertIn(f"Exec=env WINEPREFIX={p} WINEDLLOVERRIDES={MENU_BUILDER_OFF} wine ",
                      text)
        report = ChangeReport(executables=[(str(p / "drive_c/G/g.exe"), 10)])
        self.assertIn(f"WINEDLLOVERRIDES={MENU_BUILDER_OFF} wine",
                      report.describe_executables(p))

    def test_the_run_it_yourself_line_is_quoted(self):
        if shutil.which("sh") is None:
            self.skipTest("no sh")
        p = self.base / "a $HOME \"q\" `x` \\ dir" / "p1"
        exe = p / "drive_c" / "G's $X" / "g \"1\".exe"
        report = ChangeReport(executables=[(str(exe), 10)])
        line = next(ln for ln in report.describe_executables(p).splitlines()
                    if ln.startswith("To run the first one yourself: "))
        text = line[len("To run the first one yourself: "):]
        tool_dir = self.base / "bin"
        tool_dir.mkdir()
        tool = tool_dir / "wine"
        tool.write_text('#!/bin/sh\nprintf "%s\\n" "$WINEPREFIX" "$WINEDLLOVERRIDES" "$@"\n')
        tool.chmod(0o700)
        done = subprocess.run(["sh", "-c", text], capture_output=True, text=True, timeout=10,
                              env={"PATH": f"{tool_dir}:/usr/bin:/bin"})
        self.assertEqual(done.stdout.splitlines(), [str(p), MENU_BUILDER_OFF, str(exe)])


class DeleteTests(Base):
    def test_deleting_the_prefix_removes_its_record(self):
        p = self.prefix()
        self.exe(p, "G/g.exe")
        pr.record_runtime("p1", "/x/wine", "prefix creation")
        plan = plan_delete_prefix("p1", **NONE)
        self.assertIn("remove gitfurl's own record file of this prefix (its runtime and "
                      "chosen program) once the prefix folder is gone: "
                      f"{self.records / 'p1.json'}", "\n".join(plan.describe()))
        res = perform_delete_prefix(plan, **NONE)
        self.assertTrue(res.folder_gone, res.left)
        self.assertFalse((self.records / "p1.json").exists())
        self.assertIn("removed gitfurl's record", "\n".join(res.lines(plan)))


class SetupSoundStaysWithSetupTests(Base):
    """Setup's sound is muted for the Setup run only: the runtime record that run writes, the
    start command, the shortcuts and every printed start line keep only the menu-builder
    override, so the installed program keeps its sound."""

    def test_a_muted_setup_run_leaves_no_audio_override_behind(self):
        from gitfurl.prefixes import AUDIO_DRIVERS_OFF
        from gitfurl.runner import build_plan

        prefix = self.prefix()
        setup = self.base / "setup.exe"
        setup.write_bytes(b"MZ")
        wine = self.fake_wine()
        plan = build_plan(setup, "p1", mute_setup=True)
        seen = []

        def run(argv, **kw):
            seen.append(kw["env"])
            return ok(argv)

        run_with_prefix(plan, wine, False, None, run, options=RunOptions())
        self.assertIn(AUDIO_DRIVERS_OFF, seen[0]["WINEDLLOVERRIDES"])  # Setup itself
        raw = (self.records / "p1.json").read_text()
        self.assertNotIn("winealsa", raw)
        self.exe(prefix, "Game/game.exe")
        pr.choose_program("p1", "Game/game.exe")
        cmd = pr.start_command("p1")
        self.assertEqual(cmd.env["WINEDLLOVERRIDES"], MENU_BUILDER_OFF)
        self.assertNotIn("winealsa", cmd.text())
        text = shortcut_text("Game", prefix, "p1", "C:\\Game\\game.exe", [], None)
        self.assertIn(f"WINEDLLOVERRIDES={MENU_BUILDER_OFF} ", text)
        self.assertNotIn("winealsa", text)
        report = ChangeReport(executables=[("C:\\Game\\game.exe", 10)])
        self.assertNotIn("winealsa", report.describe_executables(prefix))


if __name__ == "__main__":
    unittest.main()
