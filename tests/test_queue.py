"""The install queue (gitfurl.batch and `gitfurl cli queue`): synthetic Inno Setup headers with
synthetic FreeArc archives for the native route, a fake run_tracked for the Wine route. No
Wine, no real installer; nothing is started except the native unpack of synthetic archives."""

import json
import os
import shutil
import unittest
from pathlib import Path
from unittest import mock

try:
    from test_route import INNO, Base, chain_blocks, lzma_blocks, no_process, run_cli
except ImportError:  # python -m unittest tests.test_queue
    from tests.test_route import INNO, Base, chain_blocks, lzma_blocks, no_process, run_cli

from gitfurl import batch, cli
from gitfurl.runner import TrackedResult


def fake_which(name):
    return f"/nonexistent/{name}" if name in ("wine", "umu-run") else None


class QueueBase(Base):
    """Three installer folders (a, b, c), each an Inno Setup header with two synthetic
    FreeArc archives beside it, and the prefixes p1, p2, p3 made already (no wineboot)."""

    def setUp(self):
        super().setUp()
        self.setups = []
        for name in ("a", "b", "c"):
            self.src = self.base / name / "NAME game"
            self.src.mkdir(parents=True)
            (self.src / "setup.exe").write_bytes(INNO)
            self.arc("NAME-01.bin", lzma_blocks())
            self.arc("NAME-02.bin", chain_blocks())
            self.setups.append(self.src / "setup.exe")
        self.root = self.data / "gitfurl" / "prefixes"
        for p in ("p1", "p2", "p3"):
            (self.root / p / "drive_c").mkdir(parents=True)

    def queue(self, *extra, prefixes=("p1", "p2", "p3"), setups=None):
        argv = ["queue", *[str(s) for s in (setups or self.setups)]]
        for p in prefixes:
            argv += ["--prefix", p]
        return run_cli(*argv, "--no-memory-limit", *extra)

    def dest(self, prefix):
        return self.root / prefix / "drive_c" / "Games" / prefix


class PlanningTests(QueueBase):
    def test_dry_run_prints_every_plan_and_runs_nothing(self):
        def snapshot():
            return {p: p.read_bytes() if p.is_file() else None for p in self.base.rglob("*")}

        before = snapshot()
        with no_process():
            code, out, err = self.queue("--dry-run")
        self.assertEqual(code, 0, err)
        self.assertEqual(snapshot(), before)
        for i, p in enumerate(("p1", "p2", "p3"), 1):
            self.assertIn(f'{i}. setup.exe: native unpack, ', out)
            self.assertIn(f'prefix "{p}" (exists)', out)
            self.assertIn(f"==== entry {i} of 3: setup.exe ====", out)
        self.assertEqual(out.count("unpack the archives"), 3, out)
        self.assertIn(batch.RECHECK_LINE, out)
        self.assertIn("The queue stops at the first failure.", out)
        self.assertIn("DRY RUN: nothing was executed", out)

    def test_dry_run_refuses_missing_runtime(self):
        with no_process(), mock.patch("shutil.which", return_value=None):
            code, out, _ = self.queue("--route", "wine", "--dry-run", "--json")
        self.assertEqual(code, 2)
        self.assertIn("wine not found", out)

    def test_approval_shows_scan_override_for_each_entry(self):
        with no_process(), mock.patch("gitfurl.scan.find_clamscan",
                                      return_value="/nonexistent/clamscan"):
            code, out, err = self.queue("--scan", "--allow-scan-hit", "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertEqual(out.count("--allow-scan-hit"), 3)

    def test_interrupt_at_approval_returns_130(self):
        with no_process(), mock.patch.object(cli, "_confirm", side_effect=KeyboardInterrupt):
            try:
                code, _, _ = self.queue()
            except KeyboardInterrupt:
                self.fail("Ctrl-C escaped the approval prompt")
        self.assertEqual(code, 130)
        self.assertFalse(self.dest("p1").exists())

    def test_same_prefix_is_refused_at_planning(self):
        with no_process():
            code, out, err = self.queue("--dry-run", prefixes=("p1", "p2", "p1"))
        self.assertEqual(code, 2)
        self.assertIn('entries 1 and 3 both use the prefix "p1"', err)
        self.assertIn("The queue was refused. Nothing was run.", err)
        self.assertEqual(out, "")

    def test_derived_prefixes_collide_and_are_refused(self):
        # the three setups carry the same name, so the window's naming gives one prefix
        with no_process():
            code, _out, err = self.queue("--dry-run", prefixes=())
        self.assertEqual(code, 2)
        self.assertIn('entries 1 and 2 both use the prefix "name-game"', err)

    def test_derived_prefix_follows_the_window(self):
        with no_process(), mock.patch("shutil.which", fake_which):
            code, out, err = self.queue("--dry-run", "--create-prefix", prefixes=(),
                                        setups=self.setups[:1])
        self.assertEqual(code, 0, err)
        self.assertIn('prefix "name-game" (new)', out)

    def test_prefix_count_must_match(self):
        code, _out, err = self.queue("--dry-run", prefixes=("p1",))
        self.assertEqual(code, 2)
        self.assertIn("--prefix was given 1 time(s) for 3 installer(s)", err)

    def test_an_entry_that_would_stop_refuses_the_queue(self):
        with no_process():
            code, out, err = self.queue("--dry-run", prefixes=("p1", "p2", "nope"))
        self.assertEqual(code, 2)
        self.assertIn("entry 3 (setup.exe): a real run would stop now: the prefix does not "
                      "exist", err)
        self.assertIn("==== entry 3 of 3", out)  # every plan is still shown

    def test_disc_image_is_refused(self):
        iso = self.base / "disc.iso"
        iso.write_bytes(b"\0" * 40000)
        code, _out, err = run_cli("queue", str(iso), "--dry-run")
        self.assertEqual(code, 2)
        self.assertIn("The queue was refused", err)

    def test_json_shape(self):
        with no_process():
            code, out, err = self.queue("--dry-run", "--json", "--keep-going")
        self.assertEqual(code, 0, err)
        data = json.loads(out)
        self.assertEqual(tuple(data), cli.QUEUE_KEYS)
        self.assertEqual(data["schema"], "gitfurl.queue/1")
        self.assertTrue(data["dry_run"])
        self.assertTrue(data["keep_going"])
        self.assertEqual(data["refused"], [])
        self.assertEqual([e["index"] for e in data["entries"]], [1, 2, 3])
        for e, p in zip(data["entries"], ("p1", "p2", "p3")):
            self.assertEqual(tuple(e), cli.QUEUE_ENTRY_KEYS)
            self.assertEqual(e["prefix"], p)
            self.assertEqual(e["route"], "native")
            self.assertEqual(e["plan"]["schema"], "gitfurl.plan/1")
            self.assertEqual(e["plan"]["prefix"], p)

    def test_json_refusal_lists_the_reasons(self):
        with no_process():
            code, out, _err = self.queue("--dry-run", "--json", prefixes=("p1", "p2", "nope"))
        self.assertEqual(code, 2)
        data = json.loads(out)
        self.assertEqual(len(data["refused"]), 1)
        self.assertEqual(data["entries"][2]["plan"]["stops"][0][:24], "the prefix does not exis")

    def test_json_needs_dry_run(self):
        code, out, err = self.queue("--json", "--yes")
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("--json works only with --dry-run", err)

    def test_no_terminal_no_approval(self):
        with no_process(), mock.patch("sys.stdin.isatty", return_value=False):
            code, out, _err = self.queue()
        self.assertEqual(code, 2)
        self.assertIn("Not approved", out)
        self.assertFalse(self.dest("p1").exists())


class ApprovalTextTests(unittest.TestCase):
    def test_text_has_every_entry(self):
        planned = []
        for i in range(1, 4):
            check = batch.Check("native", f"/p/q{i}", f"C:\\Games\\q{i}", batch.MISSING, 1, 2,
                                size=3 * 10**9)
            entry = batch.Entry(Path(f"/x/{i}/setup.exe"), f"q{i}", title=f"Game {i}")
            planned.append(batch.Planned(entry, check, check.line(i, entry.name, entry.prefix),
                                         f"the full plan of entry {i}"))
        text = batch.approval_text(planned, keep_going=True)
        for i in range(1, 4):
            self.assertIn(f'{i}. Game {i}: native unpack, 3.00 GB to unpack, prefix "q{i}" '
                          "(new)", text)
            self.assertIn(f"==== entry {i} of 3: Game {i} ====\nthe full plan of entry {i}",
                          text)
        self.assertIn("keep going", text)


class RunTests(QueueBase):
    def test_runs_every_entry_in_turn(self):
        with no_process():
            code, out, err = self.queue("--yes")
        self.assertEqual(code, 0, err)
        for p in ("p1", "p2", "p3"):
            self.assertTrue((self.dest(p) / "readme.txt").is_file())
        self.assertIn("Queue ended: 3 done.", out)
        tail = out[out.index("Queue ended"):]
        self.assertEqual(tail.count(": Done"), 3)
        self.assertEqual(tail.count("   log: "), 3)
        logs = [ln.split("log: ", 1)[1] for ln in tail.splitlines() if "   log: " in ln]
        self.assertTrue(all(Path(x).is_file() for x in logs), logs)
        timelines = sorted(self.state.rglob("p2-*.timeline.txt"))
        self.assertEqual(len(timelines), 1)
        self.assertIn("Approved with the queue", timelines[0].read_text())

    def test_changed_installer_before_entry_2_skips_it_and_entry_3_runs(self):
        real = cli._queue_run_entry
        calls = []

        def run_entry(ns):
            calls.append(ns.installer)
            result = real(ns)
            if len(calls) == 1:  # after entry 1: entry 2's installer changes
                st = os.stat(self.setups[1])
                os.utime(self.setups[1], ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
            return result

        with no_process(), mock.patch.object(cli, "_queue_run_entry", run_entry):
            code, out, _err = self.queue("--yes")
        self.assertEqual(code, 1)
        self.assertEqual(calls, [str(self.setups[0]), str(self.setups[2])])
        self.assertFalse(self.dest("p2").exists())
        self.assertTrue((self.dest("p3") / "readme.txt").is_file())
        self.assertIn("2. setup.exe: Skipped: the installer changed", out)
        self.assertIn("Queue ended: 2 done, 1 skipped.", out)

    def test_changed_archive_contents_skip_entry(self):
        real = cli._queue_run_entry

        def run_entry(ns):
            result = real(ns)
            if ns.prefix == "p1":
                archive = self.setups[1].with_name("NAME-01.bin")
                data = archive.read_bytes()
                st = archive.stat()
                archive.write_bytes(data[:8] + bytes([data[8] ^ 1]) + data[9:])
                os.utime(archive, ns=(st.st_atime_ns, st.st_mtime_ns))
            return result

        with no_process(), mock.patch.object(cli, "_queue_run_entry", run_entry):
            code, out, _ = self.queue("--yes")
        self.assertEqual(code, 1)
        self.assertIn("Queue ended: 2 done, 1 skipped.", out)
        self.assertFalse(self.dest("p2").exists())

    def test_entry_io_error_keeps_summary_and_runs_next(self):
        real = cli._queue_run_entry

        def run_entry(ns):
            if ns.prefix == "p2":
                raise FileExistsError("the log directory is a file")
            return real(ns)

        with no_process(), mock.patch.object(cli, "_queue_run_entry", run_entry):
            code, out, _ = self.queue("--yes", "--keep-going")
        self.assertEqual(code, 1)
        self.assertIn("Queue ended: 2 done, 1 failed.", out)
        self.assertIn("Failed: the log directory is a file", out)

    def test_interrupt_at_entry_banner_prints_summary(self):
        def print_line(*args, **kwargs):
            if kwargs.get("flush") and str(args[0]).startswith("\n==== entry 1"):
                raise KeyboardInterrupt
            return print(*args, **kwargs)

        with no_process(), mock.patch.object(cli, "print", print_line, create=True):
            try:
                code, out, _ = self.queue("--yes")
            except KeyboardInterrupt:
                self.fail("Ctrl-C escaped the entry banner")
        self.assertEqual(code, 130)
        self.assertIn("Queue ended: 1 stopped, 2 not started.", out)

    def test_prefix_made_meanwhile_skips_the_entry(self):
        shutil.rmtree(self.root / "p2")
        real = cli._queue_run_entry

        def run_entry(ns):
            result = real(ns)
            if ns.prefix == "p1":
                (self.root / "p2" / "drive_c").mkdir(parents=True)
            return result

        with no_process(), mock.patch.object(cli, "_queue_run_entry", run_entry), \
                mock.patch("shutil.which", fake_which):
            code, out, err = self.queue("--yes", "--create-prefix")
        self.assertEqual(code, 1, err)
        self.assertIn("2. setup.exe: Skipped: the prefix was new at the approval and is "
                      "exists now", out)

    def fake_runs(self, statuses):
        calls = []

        def run_entry(ns):
            calls.append(ns.prefix)
            return statuses[len(calls) - 1], f"/logs/{ns.prefix}.log"
        return calls, run_entry

    def test_stops_at_the_first_failure(self):
        calls, fake = self.fake_runs([1, 0, 0])
        with no_process(), mock.patch.object(cli, "_queue_run_entry", fake):
            code, out, _err = self.queue("--yes")
        self.assertEqual(code, 1)
        self.assertEqual(calls, ["p1"])
        self.assertIn("1. setup.exe: Failed: exit status 1; see its log\n   log: /logs/p1.log",
                      out)
        self.assertIn(f"2. setup.exe: Not started: {batch.HALT_FAILED}", out)
        self.assertIn(f"3. setup.exe: Not started: {batch.HALT_FAILED}", out)

    def test_keep_going_runs_the_rest(self):
        calls, fake = self.fake_runs([1, 0, 0])
        with no_process(), mock.patch.object(cli, "_queue_run_entry", fake):
            code, out, _err = self.queue("--yes", "--keep-going")
        self.assertEqual(code, 1)
        self.assertEqual(calls, ["p1", "p2", "p3"])
        self.assertIn("Queue ended: 2 done, 1 failed.", out)

    def test_stop_mid_queue_starts_nothing_more(self):
        calls, fake = self.fake_runs([0, 130, 0])
        with no_process(), mock.patch.object(cli, "_queue_run_entry", fake):
            code, out, _err = self.queue("--yes", "--keep-going")
        self.assertEqual(code, 130)
        self.assertEqual(calls, ["p1", "p2"])
        self.assertIn("2. setup.exe: Stopped: you stopped it (Ctrl-C)", out)
        self.assertIn(f"3. setup.exe: Not started: {batch.HALT_STOPPED}", out)

    def test_interrupt_inside_an_entry_is_a_stop(self):
        with mock.patch.object(cli, "_command", side_effect=KeyboardInterrupt):
            self.assertEqual(cli._queue_run_entry(object()), (130, None))


class WineQueueTests(QueueBase):
    def test_wine_entries_run_through_run_tracked(self):
        seen = []

        def fake_run_tracked(plan, tool, create, track, env=None, run=None, options=None):
            seen.append(plan.prefix.name)
            log = self.base / f"{plan.prefix.name}.log"
            log.write_text("fake\n")
            return TrackedResult(0, log, exit_status=0)

        with mock.patch("shutil.which", fake_which), \
                mock.patch.object(cli, "run_tracked", fake_run_tracked):
            code, out, err = self.queue("--yes", "--route", "wine",
                                        prefixes=("p1", "p2"), setups=self.setups[:2])
        self.assertEqual(code, 0, err)
        self.assertEqual(seen, ["p1", "p2"])
        self.assertIn('1. setup.exe: Setup through a runtime, ', out)
        self.assertIn("Queue ended: 2 done.", out)
        self.assertIn(f"   log: {self.base / 'p2.log'}", out)


class QueueRunTests(unittest.TestCase):
    """batch.QueueRun on its own, with made-up checks."""

    def planned(self, n=3):
        check = batch.Check("native", "/p", "C:\\Games\\p", batch.READY, 1, 2)
        return [batch.Planned(batch.Entry(Path(f"/x/{i}.exe"), f"p{i}"), check, "", "")
                for i in range(n)]

    def test_new_space_shortfall_skips(self):
        planned = self.planned()
        run = batch.QueueRun(planned)
        short = batch.Check("native", "/p", "C:\\Games\\p", batch.READY, 1, 2,
                            space="not enough")

        def recheck(i):
            return short if i == 1 else planned[i].check

        self.assertEqual(run.next(recheck), 0)
        run.record(0, batch.DONE)
        self.assertEqual(run.next(recheck), 2)
        self.assertEqual(run.outcomes[1].state, batch.SKIPPED)
        self.assertIn("not enough free space now", run.outcomes[1].reason)
        run.record(2, batch.DONE)
        self.assertIsNone(run.next(recheck))
        self.assertTrue(run.over)
        self.assertEqual(run.exit_status(), 1)

    def test_route_and_destination_changes_skip(self):
        a = batch.Check("native", "/p", "C:\\Games\\p", batch.READY, 1, 2)
        b = batch.Check("wine", "/p", "", batch.READY, 1, 2)
        why = batch.differences(a, b)
        self.assertEqual(len(why), 2)
        self.assertIn("the route changed from native to wine", why[0])

    def test_recheck_error_skips(self):
        run = batch.QueueRun(self.planned(1))

        def recheck(i):
            raise ValueError("the file is gone")

        self.assertIsNone(run.next(recheck))
        self.assertEqual(run.outcomes[0].reason, "no plan can be made now: the file is gone")

    def test_data(self):
        run = batch.QueueRun(self.planned(2))
        run.next(lambda i: run.planned[i].check)
        run.record(0, batch.FAILED, "x", "/l.log")
        self.assertIsNone(run.next(lambda i: run.planned[i].check))
        self.assertEqual([d["state"] for d in run.data()], ["failed", "not run"])
        self.assertEqual(run.data()[0]["log"], "/l.log")


if __name__ == "__main__":
    unittest.main()
