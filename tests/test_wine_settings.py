"""Wine saves a prefix's settings when its server exits: after Setup (and after wineboot)
gitfurl runs this prefix's `wineserver -w` and waits for it, before anything reads the
registry, and never stops anything to make that happen.

Found in a real run (2026-11-30): gitfurl returned at once, the session ended, and the
prefix's system.reg and user.reg never got Setup's entries. Fakes only: a shell script stands
in for wineserver, the launcher is a stand-in, and no Wine program runs."""

import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from gitfurl import prefixes, procgroup
from gitfurl.runner import RunControl, RunOptions, build_plan, execute, run_tracked
from gitfurl.timeline import Timeline

FAKE = """#!/bin/sh
# a stand-in for wineserver: records its arguments, WINEPREFIX and its process group
set -- "$@"
read -r _pid _comm _state _ppid pgrp _rest < /proc/$$/stat
echo "server $* prefix=$WINEPREFIX own_group=$([ "$pgrp" = "$$" ] && echo yes || echo no)" \\
    >> "{record}"
{sleep_bin} {sleep}
exit {status}
"""


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.record = self.base / "record.txt"
        self.record.write_text("")
        self.env = {"XDG_DATA_HOME": str(self.base / "data"),
                    "XDG_STATE_HOME": str(self.base / "state"), "HOME": str(self.base),
                    "PATH": "/usr/bin:/bin"}

    def fake(self, sleep: float = 0, status: int = 0) -> str:
        path = self.base / "bin" / "wineserver"
        path.parent.mkdir(exist_ok=True)
        path.write_text(FAKE.format(record=self.record, sleep=sleep, status=status,
                                    sleep_bin=shutil.which("sleep")))
        path.chmod(0o755)
        return str(path)

    def recorded(self) -> list[str]:
        return self.record.read_text().splitlines()


class WaitTests(Base):
    def test_waits_with_argv_env_and_its_own_group(self):
        server = self.fake()
        env = {"PATH": "/usr/bin:/bin", "WINEPREFIX": "/p/pfx"}
        done = procgroup.wait_for_server("/x/wine", env, server=server)
        self.assertEqual(self.recorded(), ["server -w prefix=/p/pfx own_group=yes"])
        self.assertTrue(done.saved)
        self.assertEqual(done.what, "Wine saved the prefix's settings")
        self.assertIn("after Setup ended (wineserver -w)", done.why)

    def test_beside_wine_by_default(self):
        self.fake()
        done = procgroup.wait_for_server(str(self.base / "bin" / "wine"),
                                         {"PATH": "/usr/bin:/bin", "WINEPREFIX": "/q"},
                                         after="wineboot ended")
        self.assertTrue(done.saved)
        self.assertIn("after wineboot ended", done.why)
        self.assertEqual(self.recorded(), ["server -w prefix=/q own_group=yes"])

    def test_timeout_leaves_the_server_and_the_waiter_running(self):
        server = self.fake(sleep=3)
        t0 = time.monotonic()
        done = procgroup.wait_for_server("/x/wine", {"PATH": "/usr/bin:/bin"}, server=server,
                                         timeout=0.3)
        self.assertLess(time.monotonic() - t0, 2.5)
        self.assertFalse(done.saved)
        self.assertEqual(done.what, "Wine's server for this prefix is still running (0.3 s)")
        self.assertEqual(done.why, "its settings are saved when it exits; nothing was stopped")
        waiter = procgroup._LEFT_WAITING[-1]
        self.assertIsNone(waiter.poll())  # not killed
        self.assertEqual(waiter.wait(10), 0)  # it ends by itself

    def test_a_failed_wait_is_said(self):
        done = procgroup.wait_for_server("/x/wine", {"PATH": "/usr/bin:/bin"},
                                         server=self.fake(status=3))
        self.assertFalse(done.saved)
        self.assertIn("status 3", done.why)
        done = procgroup.wait_for_server("/x/wine", {}, server=str(self.base / "missing"))
        self.assertIn("did not start", done.why)

    def test_portable_proton_and_no_wineserver_start_nothing(self):
        server = self.fake()
        portable = procgroup.wait_for_server("/x/wine", {}, portable=True, server=server)
        self.assertIn("bwrap owns the run's processes", portable.why)
        self.assertIn("may not have been saved", portable.why)
        proton = procgroup.wait_for_server("umu-run", {}, runtime="proton", server=server)
        self.assertIn("inside the runtime's container", proton.why)
        with mock.patch("shutil.which", return_value=None):
            missing = procgroup.wait_for_server("/x/wine", {})
        self.assertIn("wineserver was not found", missing.why)
        self.assertEqual(self.recorded(), [])  # nothing was started


class RunTests(Base):
    def setUp(self):
        super().setUp()
        self.setup = self.base / "setup.exe"
        self.setup.write_bytes(b"MZ" + b"\0" * 64)
        self.plan = build_plan(self.setup, "p1", env=self.env)
        (self.plan.prefix / "drive_c").mkdir(parents=True)

    def fake_run(self, argv, **kw):
        with open(self.record, "a") as fh:
            fh.write("setup\n")
        return subprocess.CompletedProcess(argv, 0)

    def test_the_wait_comes_before_the_registry_is_read(self):
        from gitfurl import changes

        real = changes.take_snapshot

        def snapshot(*a, **k):
            with open(self.record, "a") as fh:
                fh.write("registry read\n")
            return real(*a, **k)

        tl = Timeline()
        opts = RunOptions(control=RunControl(), wineserver=self.fake(), timeline=tl,
                          detailed_log=True)
        with mock.patch.object(changes, "take_snapshot", snapshot):
            res = run_tracked(self.plan, "wine", False, True, self.env, run=self.fake_run,
                              options=opts)
        self.assertEqual(self.recorded(), [
            "registry read", "setup",
            f"server -w prefix={self.plan.prefix} own_group=yes", "registry read"])
        log = Path(res.log_path).read_text()
        self.assertIn("--- Wine saved the prefix's settings: this prefix's Wine server exited",
                      log)
        self.assertLess(log.index("--- exit status 0"), log.index("Wine saved"))
        self.assertIn("Wine saved the prefix's settings", "\n".join(tl.lines()))
        events = Path(res.log_path).with_suffix(".events.jsonl").read_text()
        self.assertIn('"event": "wine_settings", "saved": true', events)

    def test_timeout_is_recorded(self):
        tl = Timeline()
        opts = RunOptions(control=RunControl(), wineserver=self.fake(sleep=3), timeline=tl,
                          server_wait_s=0.2)
        res = execute(self.plan, "wine", self.env, run=self.fake_run, options=opts)
        text = Path(res.log_path).read_text()
        self.assertIn("--- Wine's server for this prefix is still running (0.2 s): its "
                      "settings are saved when it exits; nothing was stopped", text)
        self.assertIn("Wine's server for this prefix is still running", "\n".join(tl.lines()))
        procgroup._LEFT_WAITING[-1].wait(10)

    def test_no_wait_for_a_cancelled_run_or_a_stand_in(self):
        control = RunControl()
        control.cancelled = True
        execute(self.plan, "wine", self.env, run=lambda a, **k: subprocess.CompletedProcess(
            a, 130), options=RunOptions(control=control, wineserver=self.fake()))
        other = build_plan(self.setup, "p2", env=self.env)  # its own log name
        (other.prefix / "drive_c").mkdir(parents=True)
        res = execute(other, "wine", self.env, run=self.fake_run,
                      options=RunOptions(control=RunControl()))  # no own group, no override
        self.assertNotIn("settings", Path(res.log_path).read_text())
        self.assertNotIn("server -w", self.record.read_text())


class PrefixCreationTests(Base):
    def test_wineboot_then_the_wait(self):
        seen = []
        done = procgroup.ServerWait("Wine saved the prefix's settings", "x", True)

        def boot(argv, env, timeout, wine, should_stop=None):
            seen.append(("wineboot", env.get("WINEPREFIX")))
            return prefixes._own(subprocess.CompletedProcess(argv, 0))

        def wait(wine, env, **kw):
            seen.append(("wait", env.get("WINEPREFIX"), kw.get("after")))
            return done

        got = []
        with mock.patch.object(prefixes, "run_in_group", boot), \
                mock.patch.object(procgroup, "wait_for_server", wait):
            status = prefixes.create_prefix("p2", "/x/wine", self.env, on_saved=got.append)
        self.assertEqual(status, 0)
        path = str(self.base / "data" / "gitfurl" / "prefixes" / "p2")
        self.assertEqual(seen, [("wineboot", path), ("wait", path, "wineboot ended")])
        self.assertEqual(got, [done])

    def test_no_wait_for_a_stand_in_or_a_failure(self):
        calls = []
        with mock.patch.object(procgroup, "wait_for_server",
                               lambda *a, **k: calls.append(a)):
            prefixes.create_prefix("p3", "/x/wine", self.env,
                                   run=lambda a, **k: subprocess.CompletedProcess(a, 0))
            with mock.patch.object(prefixes, "run_in_group",
                                   lambda argv, **k: prefixes._own(
                                       subprocess.CompletedProcess(argv, 1))):
                prefixes.create_prefix("p4", "/x/wine", self.env)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
