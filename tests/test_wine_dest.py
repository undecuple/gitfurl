"""The install folder on the Wine/Proton route (--dest, the window's Install folder row):
passed to Inno Setup with /DIR=, checked as on the native route, refused for an installer
that is not Inno Setup, and used after the run.

Synthetic only: Inno Setup installers from tests/inno_writer.py, a file with an Inno Setup ID
string, temporary folders as prefixes and a mocked launcher. No Wine program runs."""

import os
import shutil
import signal
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

try:
    from test_setup_choices import Base, patched_runs, run_cli
    from test_unattended import INNO, NOW
except ImportError:  # python -m unittest tests.test_wine_dest
    from tests.test_setup_choices import Base, patched_runs, run_cli
    from tests.test_unattended import INNO, NOW

from gitfurl import report
from gitfurl import setup_choices as sc
from gitfurl.detect import detect
from gitfurl.extract import DestinationRefused
from gitfurl.runner import build_plan
from gitfurl.unattended import (
    DEST_NOT_INNO,
    INNO_SWITCHES,
    UnattendedRefused,
    WizardFolder,
    plan_unattended,
    plan_wizard_folder,
    setup_folder_problem,
)

HERE = Path(__file__).resolve().parent
CHOSEN = "C:\\Spiele\\Mein Ordner"
DIR_ARG = "/DIR=C:\\Spiele\\Mein Ordner"
REFUSED = (("C:\\windows\\x", "Wine's own folder"), ("D:\\Games\\x", "drive C:"),
           ("C:\\", "cannot be C:\\ itself"), ("C:\\Program Files", "itself"),
           ("C:\\Games\\..\\x", "'.' or '..'"), ("C:\\Games\\a|b", "a name Windows cannot use"))


class PlanTests(Base):
    def setUp(self):
        super().setUp()
        self.setup.write_bytes(INNO)
        self.det = detect(self.setup)

    def test_unattended_dir_is_the_chosen_folder(self):
        up = plan_unattended("p1", self.det, NOW, dest="C:/Spiele/Mein Ordner/")
        self.assertEqual(up.args(), [*INNO_SWITCHES, DIR_ARG,
                                     "/LOG=C:\\gitfurl-setup-20261117-180000.log"])
        self.assertTrue(up.dest_chosen)
        self.assertEqual(up.folder(self.prefix),
                         self.prefix / "drive_c" / "Spiele" / "Mein Ordner")
        self.assertIn(f"install folder: {CHOSEN} (the folder you chose; in the prefix: ",
                      "\n".join(up.describe(self.prefix)))
        same = plan_unattended("p1", self.det, NOW, dest="C:\\Games\\p1")
        self.assertFalse(same.dest_chosen)  # the default, typed
        self.assertFalse(plan_unattended("p1", self.det, NOW).dest_chosen)

    def test_wizard_dir_only_for_a_chosen_folder(self):
        self.assertIsNone(plan_wizard_folder("p1", self.det, None))
        wf = plan_wizard_folder("p1", self.det, CHOSEN)
        self.assertEqual(wf, WizardFolder(CHOSEN, True))
        self.assertEqual(wf.args(), [DIR_ARG])
        text = "\n".join(wf.describe(self.prefix))
        self.assertIn("the wizard shows it as its default folder", text)

    def test_argv_keeps_the_folder_as_one_argument(self):
        wf = plan_wizard_folder("p1", self.det, CHOSEN)
        plan = build_plan(self.setup, "p1", wizard_folder=wf)
        self.assertEqual(plan.argv, ["wine", str(self.setup), DIR_ARG])
        self.assertIn(f"'{DIR_ARG}'", plan.preview())
        up = plan_unattended("p1", self.det, NOW, dest=CHOSEN)
        plan = build_plan(self.setup, "p1", unattended=up, wizard_folder=wf)
        self.assertEqual(plan.argv.count(DIR_ARG), 1)  # unattended carries its own /DIR=
        self.assertIsNone(plan.wizard_folder)

    def test_the_native_route_rules_refuse(self):
        for text, part in REFUSED:
            for make in (lambda t: plan_wizard_folder("p1", self.det, t),
                         lambda t: plan_unattended("p1", self.det, NOW, dest=t)):
                with self.assertRaises(DestinationRefused) as cm:
                    make(text)
                self.assertIn(part, str(cm.exception), text)

    def test_not_inno_is_refused(self):
        other = self.src / "other.exe"
        other.write_bytes(b"MZ" + b"\0" * 100)
        with self.assertRaises(UnattendedRefused) as cm:
            plan_wizard_folder("p1", detect(other), CHOSEN)
        self.assertEqual(str(cm.exception), DEST_NOT_INNO)
        self.assertIsNone(plan_wizard_folder("p1", detect(other), None))

    def test_an_existing_chosen_folder_is_a_problem(self):
        self.assertIsNone(setup_folder_problem(self.prefix, CHOSEN, True))  # no prefix yet
        (self.prefix / "drive_c").mkdir(parents=True)
        self.assertIsNone(setup_folder_problem(self.prefix, CHOSEN, True))
        (self.prefix / "drive_c" / "Spiele" / "Mein Ordner").mkdir(parents=True)
        problem = setup_folder_problem(self.prefix, CHOSEN, True)
        self.assertIn("the install folder already exists", problem)
        self.assertIn("Setup would add its files to what is there", problem)
        (self.prefix / "drive_c" / "Games" / "p1").mkdir(parents=True)
        self.assertIsNone(setup_folder_problem(self.prefix, "C:\\Games\\p1", False))
        self.assertIn("same folder as", setup_folder_problem(
            self.prefix, "C:\\SPIELE\\Neu", True))  # letter case, as on the native route


class CliTests(Base):
    def setUp(self):
        super().setUp()
        self.write()

    def cli(self, *extra, installer=None):
        seen = {}
        drive_c = self.prefix / "drive_c"

        def fake_run(argv, **kw):
            seen["argv"] = list(argv)
            dirs = [a for a in argv if a.startswith("/DIR=")]
            if dirs:
                drive_c.joinpath(*dirs[0][8:].split("\\")).mkdir(parents=True, exist_ok=True)
            log = [a for a in argv if a.startswith("/LOG=")]
            if log:
                where = dirs[0][5:] if dirs else "C:\\x"
                (drive_c / log[0].split("\\")[-1]).write_text(
                    f"Dest filename: {where}\\game.dat\nInstallation process succeeded.\n")
            return subprocess.CompletedProcess(argv, 0)

        with mock.patch("shutil.which", return_value="/x/wine"), patched_runs(fake_run) as run:
            code, out, err = run_cli("install", str(installer or self.setup), "--prefix", "p1",
                                     "--no-memory-limit", *extra)
        return code, out, err, seen.get("argv"), run

    def test_dry_run_plan_text(self):
        code, out, err, _a, run = self.cli("--dry-run", "--route", "wine", "--unattended",
                                           "--language", "german", "--dest", CHOSEN)
        self.assertEqual(code, 0, err)
        run.assert_not_called()
        self.assertNotIn("picks its own folder", out)
        self.assertNotIn("does not apply", out)
        self.assertIn(f"'{DIR_ARG}'", out)  # the command line, one argument
        self.assertIn("/LANG=german", out)
        self.assertIn(f"install folder: {CHOSEN} (your answer; Setup's default is "
                      "{autopf}\\Test App)", out)

    def test_wizard_dry_run(self):
        code, out, err, _a, _r = self.cli("--dry-run", "--dest", CHOSEN)
        self.assertEqual(code, 0, err)
        self.assertIn(f"'{DIR_ARG}'", out)
        self.assertIn("the wizard shows it as its default folder, and you can still change "
                      "it there", out)
        self.assertIn(f"install folder: {CHOSEN} (your answer;", out)
        code, out, err, _a, _r = self.cli("--dry-run")
        self.assertNotIn("/DIR=", out)  # without --dest the wizard keeps its own default
        self.assertIn("install folder: Setup's default is {autopf}\\Test App", out)

    def test_refusals_on_the_wine_route(self):
        for text, part in REFUSED:
            for extra in ((), ("--unattended",)):
                code, _o, err, argv, run = self.cli("--yes", "--dest", text, *extra)
                self.assertEqual(code, 1, text)
                self.assertIn(part, err, text)
                self.assertIn("Nothing was run.", err)
                self.assertIsNone(argv)
                run.assert_not_called()

    def test_not_inno_is_refused(self):
        other = self.src / "other.exe"
        other.write_bytes(b"MZ" + b"\0" * 100)
        for extra in (("--dry-run",), ("--yes",), ("--dry-run", "--route", "wine")):
            code, _o, err, argv, run = self.cli(*extra, "--dest", CHOSEN, installer=other)
            self.assertEqual(code, 1, extra)
            self.assertIn(f"error: --dest: {DEST_NOT_INNO}. Nothing was run.", err)
            run.assert_not_called()
        code, _o, err, _a, _r = self.cli("--dry-run", installer=other)
        self.assertEqual(code, 0, err)  # without --dest nothing changes

    def test_an_existing_chosen_folder_stops_the_run(self):
        (self.prefix / "drive_c" / "Spiele" / "Mein Ordner").mkdir(parents=True)
        code, out, err, _a, _r = self.cli("--dry-run", "--unattended", "--dest", CHOSEN)
        self.assertEqual(code, 0, err)
        self.assertIn("a real run would stop now: the install folder already exists", out)
        for extra in (("--unattended",), ()):
            code, out, err, argv, run = self.cli("--yes", "--dest", CHOSEN, *extra)
            self.assertEqual(code, 1)
            self.assertIn("the install folder already exists", err)
            self.assertIn("Nothing was run.", err)
            run.assert_not_called()
        (self.prefix / "drive_c" / "Games" / "p1").mkdir(parents=True)
        code, out, err, argv, _r = self.cli("--yes", "--unattended")  # the default: unchanged
        self.assertEqual(code, 0, err)
        self.assertIn("/DIR=C:\\Games\\p1", argv)

    def test_unattended_run_uses_the_chosen_folder_afterwards(self):
        (self.prefix / "drive_c").mkdir(parents=True)
        code, out, err, argv, _r = self.cli("--yes", "--unattended", "--dest", CHOSEN,
                                            "--timeline")
        self.assertEqual(code, 0, err)
        self.assertIn(DIR_ARG, argv)
        self.assertEqual(sum(a.startswith("/DIR=") for a in argv), 1)
        folder = self.prefix / "drive_c" / "Spiele" / "Mein Ordner"
        self.assertIn(f"Install folder {folder} exists.", out)
        self.assertNotIn("Games", "\n".join(ln for ln in out.splitlines()
                                            if "Install folder" in ln))
        logs = self.state / "gitfurl" / "logs"
        log = next(p for p in logs.glob("p1-*.log")
                   if not p.name.endswith(".setup.log")).read_text()  # not Setup's own log
        self.assertIn(f"Install folder {folder} exists.", log)
        self.assertEqual(len(list(logs.glob("p1-*.setup.log"))), 1)  # Setup's log, kept
        rep = report.build_report("p1", wine_version="wine-11.0", umu=False).text
        for name in ("Spiele", "Mein Ordner", "Ordner"):  # in the command and Setup's log
            self.assertNotIn(name, rep)
        self.assertIn("/DIR=C:\\<folder-", rep)
        # Setup's own log (kept with the run) is in the report with the same placeholders
        self.assertIn("-- Setup's own log", rep)
        self.assertIn("Dest filename: C:\\<folder-1>\\<folder-2>\\", rep)

    def test_wizard_run_checks_the_suggested_folder(self):
        (self.prefix / "drive_c").mkdir(parents=True)
        code, out, err, argv, _r = self.cli("--yes", "--dest", CHOSEN, "--timeline")
        self.assertEqual(code, 0, err)
        self.assertEqual(argv[2:], [DIR_ARG])
        folder = self.prefix / "drive_c" / "Spiele" / "Mein Ordner"
        self.assertIn(f"Install folder suggested to Setup {folder} exists (the wizard may "
                      "have used another folder).", out)
        timeline = next((self.state / "gitfurl" / "logs").glob("p1-*.timeline.txt")).read_text()
        self.assertIn("Install folder checked after the run", timeline)


class WindowTests(Base):
    def setUp(self):
        super().setUp()
        try:
            from gitfurl import gui
        except ImportError as exc:  # no tkinter
            self.skipTest(str(exc))
        self.gui = gui
        self.write()

    def test_describe_plan(self):
        picked = sc.pick(self.setup, sc.MODE_WIZARD, dry_run=True)
        text, err = self.gui.describe_plan(str(self.setup), "p1", now=NOW, dest=CHOSEN,
                                           choices=picked)
        self.assertIsNone(err)
        self.assertIn(f"'{DIR_ARG}'", text)
        self.assertIn(f"install folder: {CHOSEN} (your answer; Setup's default is ", text)
        self.assertEqual(picked.folder, "")  # the card's own answers are not changed
        default, err = self.gui.describe_plan(str(self.setup), "p1", now=NOW,
                                              dest="C:\\Games\\p1")
        self.assertIsNone(err)
        self.assertNotIn("/DIR=", default)  # the row's default: Setup keeps its own
        on, err = self.gui.describe_plan(str(self.setup), "p1", unattended=True, now=NOW,
                                         dest=CHOSEN)
        self.assertIsNone(err)
        self.assertIn(f"'{DIR_ARG}'", on)
        _t, err = self.gui.describe_plan(str(self.setup), "p1", dest="C:\\windows\\x")
        self.assertIn("Wine's own folder", err)
        (self.prefix / "drive_c" / "Spiele" / "Mein Ordner").mkdir(parents=True)
        _t, err = self.gui.describe_plan(str(self.setup), "p1", dest=CHOSEN)
        self.assertTrue(err.startswith("The install folder already exists"), err)
        other = self.src / "other.exe"
        other.write_bytes(b"MZ")
        _t, err = self.gui.describe_plan(str(other), "p1", dest="C:\\X")
        self.assertEqual(err, DEST_NOT_INNO)

    def test_window_under_xvfb(self):
        if shutil.which("xvfb-run") is None:
            self.skipTest("xvfb-run not available")
        other = self.base / "other" / "setup.exe"
        other.parent.mkdir()
        other.write_bytes(b"MZ" + b"\0" * 100)
        env = {**os.environ, "PYTHONPATH": f"{HERE.parent / 'src'}:{HERE}",
               "HOME": str(self.base), "XDG_CONFIG_HOME": str(self.base / "c")}
        env.pop("PROTONPATH", None)
        proc = subprocess.Popen(["xvfb-run", "-a", sys.executable,
                                 str(HERE / "gui_folder_driver.py"), str(self.setup),
                                 str(other)],
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, start_new_session=True)
        try:
            out, err = proc.communicate(timeout=90)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)  # its own process group only
            proc.communicate()
            self.fail("the window driver did not finish")
        self.assertEqual(proc.returncode, 0, out + err)
        self.assertIn("OK folder", out)


if __name__ == "__main__":
    unittest.main()
