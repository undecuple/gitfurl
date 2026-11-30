"""The support report of a run in which Setup showed its own message box: the setup's own
names come from the run's log (also after the installer and the prefix are gone), the kept
copy of Setup's log is read and scrubbed, and a host or user name that is a plain word
("box", "User") does not change gitfurl's or Inno's own wording. Synthetic files only."""

import json
import shutil
import subprocess
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

try:
    import inno_writer as w
except ImportError:  # python -m unittest tests.test_setupprompt_report
    from tests import inno_writer as w

from gitfurl import report
from gitfurl import setupprompt as sp
from gitfurl.detect import detect
from gitfurl.runner import RunControl, RunOptions, build_plan, execute
from gitfurl.timeline import Timeline
from gitfurl.unattended import keep_log, plan_unattended

APP = "Plimbo Saga"
PUB = "Wobblecorp Studios"
FOLDER = "qwertvoices"
PAD = " " * 26


def entry(text: str, ms: int = 0) -> str:
    return f"2026-11-30 20:19:07.{ms:03d}   {text}\n"


class ReportTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.src = self.base / "dl" / "plimbo-files"
        self.src.mkdir(parents=True)
        self.setup = self.src / "setup.exe"
        data, _ = w.build(w.Spec(app_name=APP, default_dir="{autopf}\\" + APP,
                                 code=w.code_blob([f"{{src}}\\{FOLDER}\\speech.bin"])))
        self.setup.write_bytes(data)
        self.env = {"XDG_DATA_HOME": str(self.base / "data"),
                    "XDG_STATE_HOME": str(self.base / "state"), "HOME": str(self.base),
                    "PATH": "/nonexistent"}

    def test_setup_names_are_read_from_the_header_and_the_script(self):
        names = dict((n, k) for n, k in report.setup_names(self.setup))
        self.assertEqual(names.get(APP), "app")
        self.assertEqual(names.get(FOLDER), "folder")
        self.assertEqual(names.get("speech.bin"), "file")
        self.assertEqual(report.setup_names(self.base / "nothing.exe"), [])
        lines = report.name_lines([(APP, "app"), ("x", "secret-kind")])
        self.assertEqual(lines, [f"known name: app: {APP}"])

    def run_setup(self):
        up = plan_unattended("p1", detect(self.setup), datetime(2026, 11, 30, 20, 0, 0))
        plan = build_plan(self.setup, "p1", env=self.env, unattended=up)
        (plan.prefix / "drive_c").mkdir(parents=True)
        log = up.log_path(plan.prefix)
        text = (f"Setup has finished installing {APP} on your computer. Voices were read "
                f"from {FOLDER}.")

        class Answerer:
            def send(s, button, pids):
                with open(log, "a") as fh:
                    fh.write(entry(f"User chose {button}.", 900))
                return sp.Sent(True, "pressed", "4242")

            def window_open(s, wid, pids):
                return False

        def fake_run(argv, **kw):
            log.write_text(entry("Installation process succeeded.")
                           + entry("Message box (OK):") + f"{PAD}{text}\n")
            end = time.monotonic() + 10
            while time.monotonic() < end and "User chose" not in log.read_text():
                time.sleep(0.02)
            return subprocess.CompletedProcess(argv, 0)

        tl = Timeline()
        tl.add("note", f"Warning: {FOLDER} not found beside the installer",
               "a silent run is likely to stop on the script's own error window")
        opts = RunOptions(control=RunControl(), detailed_log=True, on_prompt=lambda p: "OK",
                          prompt_answerer=Answerer(), prompt_poll_s=0.02,
                          prompt_pending_s=0.05, timeline=tl)
        res = execute(plan, "wine", self.env, run=fake_run, options=opts)
        tl.end("Setup exited with status 0.")
        return res, plan

    def test_report_after_the_installer_and_the_prefix_are_gone(self):
        res, plan = self.run_setup()
        log_path = Path(res.log_path)
        self.assertIn(f"known name: app: {APP}", log_path.read_text())
        kept = log_path.with_name(log_path.stem + ".setup.log")
        self.assertEqual(res.setup_log, kept)
        self.assertEqual(kept.stat().st_mode & 0o777, 0o600)
        self.assertIn("User chose OK.", kept.read_text())
        events = log_path.with_suffix(".events.jsonl").read_text()
        self.assertIn(APP, json.loads(next(ln for ln in events.splitlines()
                                           if '"setup_prompt"' in ln))["text"])
        shutil.rmtree(self.src)  # the installer is deleted ...
        shutil.rmtree(plan.prefix)  # ... and so is the prefix
        # A host and a user whose names are plain words of gitfurl's and Inno's lines.
        machine = {"user": ["User"], "real-name": ["User"], "home": [str(self.base)],
                   "host": ["box"], "machine-id": []}
        rep = report.build_report("p1", env=self.env, machine=machine,
                                  log_dir=log_path.parent)
        text = rep.text
        for gone in (APP, "Plimbo", PUB, FOLDER, "speech.bin"):
            self.assertNotIn(gone, text)
        for kept_text in ("Setup asked: Setup has finished installing <app> on your computer",
                          "a message box (OK) in Setup's own window, read from Setup's log",
                          "You answered: OK",
                          "Sent OK to Setup's window — Setup's log: User chose OK",
                          "Message box (OK):", "User chose OK.",
                          "-- Setup's own log (its last",
                          "Setup's own log (the copy kept with the run)",
                          "setup_prompt: buttons=OK",
                          "setup_prompt_result: answer=OK, sent=True, recorded=OK",
                          "(the setup's own names: "):
            self.assertIn(kept_text, text)
        self.assertIn("Warning: <folder", text)
        self.assertNotIn("<host>", text)
        self.assertNotIn("<user>", text)
        self.assertNotIn("<real-name", text)
        self.assertNotIn("known name:", text)

    def test_host_and_user_still_go_outside_the_fixed_wording(self):
        s = report.Scrubber()
        s.known("box", "host")
        s.known("User", "user")
        out = s.scrub("User chose OK. The box was answered on box as User; a message box "
                      "(OK) waits in Setup's own window")
        self.assertEqual(out, "User chose OK. The box was answered on <host> as <user>; a "
                              "message box (OK) waits in Setup's own window")
        self.assertEqual(s.leaks([out]), [])
        self.assertEqual(len(s.leaks(["seen on box"])), 1)  # a name outside is still found

    def test_inno_success_line_is_kept(self):
        """Found in a real run (2026-11-30): the quoted success line became '<text-2>'."""
        line = ("--- Inno Setup's log has its 'Installation process succeeded.' line; it covers "
                "Setup's own file list (2 file(s)), not steps the setup script runs after it.")
        s = report.Scrubber()
        s.known("process", "user")  # a user or host named like a word of the line
        self.assertEqual(s.scrub(line), line)
        self.assertEqual(s.scrub("Installation process succeeded."),
                         "Installation process succeeded.")  # Inno's own log line
        self.assertEqual(s.leaks([line]), [])
        self.assertIn("'<text-1>'", report.Scrubber().scrub("its 'Plimbo Saga' line"))


class KeepLogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.src = self.dir / "setup.log"

    def test_copy_is_private_new_and_capped(self):
        self.src.write_text("".join(entry(f"line {i}") for i in range(2000)))
        dest = keep_log(self.src, self.dir / "run.setup.log", limit=4096)
        data = dest.read_text()
        self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
        self.assertTrue(data.startswith("--- (only the last"))
        self.assertTrue(data.splitlines()[1].startswith("2026-"))  # no clipped line
        self.assertTrue(data.endswith(entry("line 1999")))
        self.assertLessEqual(len(data), 4096 + 80)
        self.assertIsNone(keep_log(self.src, dest))  # never overwrites

    def test_links_are_not_followed(self):
        real = self.dir / "real.log"
        real.write_text("x\n")
        self.src.symlink_to(real)
        self.assertIsNone(keep_log(self.src, self.dir / "a.setup.log"))
        self.assertFalse((self.dir / "a.setup.log").exists())
        (self.dir / "b.setup.log").symlink_to(self.dir / "elsewhere")
        self.assertIsNone(keep_log(real, self.dir / "b.setup.log"))
        self.assertFalse((self.dir / "elsewhere").exists())
        self.assertIsNone(keep_log(self.dir / "missing.log", self.dir / "c.setup.log"))

    def test_report_of_a_kept_log_with_crlf_and_a_bom(self):
        """Found in a real run (2026-11-30): each line of the kept log ended in '?' (its CR)."""
        logs = self.dir / "logs"
        logs.mkdir()
        run_log = logs / "p1-20261130-224722.log"
        run_log.write_text("command: wine /x/setup.exe\n---\n--- exit status 0\n")
        lines = ["Detected previous non administrative install? No",
                 "Message box (OK):", f"{PAD[:-3]}Möchten Sie fortfahren?", "User chose OK."]
        unicode_build = b"\xef\xbb\xbf" + "".join(entry(t) for t in lines).replace(
            "\n", "\r\n").encode("utf-8")
        ansi_build = "".join(entry(t) for t in lines).replace("\n", "\r\n").encode("cp1252")
        for data in (unicode_build, ansi_build):
            kept = logs / "p1-20261130-224722.setup.log"
            kept.write_bytes(data)
            text = report.build_report(run_log, read_sources=False, machine={
                "user": [], "real-name": [], "home": [], "host": [], "machine-id": []},
                env={"XDG_STATE_HOME": str(self.dir), "XDG_DATA_HOME": str(self.dir / "d"),
                     "HOME": str(self.dir)}).text
            section = text.split("-- Setup's own log", 1)[1].splitlines()[1:]
            self.assertEqual(len(section), 4, section)
            self.assertTrue(section[0].endswith("Detected previous non administrative "
                                                "install? No"), section)
            self.assertTrue(section[2].endswith("Möchten Sie fortfahren?"), section)
            self.assertTrue(section[3].endswith("   User chose OK."), section)
            self.assertNotIn("\ufeff", text)
            self.assertNotIn("\ufffd", text)


if __name__ == "__main__":
    unittest.main()
