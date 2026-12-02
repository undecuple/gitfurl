"""The Qt window's switch and its toolkit-free pieces: they need no PySide6 and no display."""

import contextlib
import io
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from gitfurl import app
from gitfurl.qt import MISSING, art
from gitfurl.qt import load_problem as qt_load_problem
from gitfurl.qt import start_problem as qt_start_problem
from gitfurl.qt.model import House, auto_prefix, house_for, slug, stages_for
from gitfurl.qt.style import sizes


def _pyside6() -> bool:
    try:
        import PySide6.QtWidgets  # noqa: F401
    except ImportError:
        return False
    return True


def _tkinter() -> bool:
    try:
        import tkinter  # noqa: F401
    except ImportError:
        return False
    return True


DEPRECATED = ("gitfurl: the classic window is deprecated and will be removed in a later release; "
              "the booklet window is the default.")


class SwitchTests(unittest.TestCase):
    """Which window plain gitfurl opens (gitfurl.app), one test per row of the table in
    app.py's docstring. Qt itself is replaced; nothing opens."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.view = Path(tmp.name) / "gitfurl" / "view.json"
        # a fresh settings folder, a display, and no GITFURL_UI from the test's environment
        self.env = {"XDG_CONFIG_HOME": tmp.name, "GITFURL_UI": "", "DISPLAY": ":99",
                    "QT_QPA_PLATFORM": "", "GITFURL_PORTABLE": ""}

    def save_window(self, window):
        from gitfurl import viewprefs

        self.assertIsNone(viewprefs.save(viewprefs.ViewPrefs(window=window), self.view))

    def run_app(self, argv, env=(), *, load=None, start=None, qt_main=None, tk=0):
        """(exit status, stderr, Tk's main mock, Qt's main mock). load/start: what
        qt.load_problem and qt.start_problem return; qt_main: Qt's main's side effect."""
        err = io.StringIO()
        with mock.patch.dict("os.environ", {**self.env, **dict(env)}), \
                mock.patch("gitfurl.qt.load_problem", return_value=load), \
                mock.patch("gitfurl.qt.start_problem", return_value=start), \
                mock.patch("gitfurl.qt.main", side_effect=qt_main, return_value=0) as qt, \
                mock.patch("gitfurl.gui.main", return_value=tk) as gui, \
                contextlib.redirect_stderr(err):
            code = app.main(argv)
        return code, err.getvalue(), gui, qt

    def assert_booklet(self, result):
        code, err, gui, qt = result
        self.assertEqual((code, err), (0, ""))
        qt.assert_called_once()
        gui.assert_not_called()

    def assert_classic(self, result, line=None):
        """The classic window opened, after its deprecation line (and `line` before it)."""
        code, err, gui, qt = result
        self.assertEqual(code, 0)
        gui.assert_called_once()
        self.assertEqual(err.splitlines(), ([] if line is None else [line]) + [DEPRECATED])

    def test_no_argument_opens_the_booklet_window(self):
        self.assert_booklet(self.run_app([]))

    def test_classic_and_qt_arguments(self):
        result = self.run_app(["--classic"])
        self.assert_classic(result)
        result[3].assert_not_called()
        self.assert_booklet(self.run_app(["--qt"]))
        # an argument wins over GITFURL_UI and the saved setting
        self.save_window("classic")
        self.assert_booklet(self.run_app(["--qt"], {"GITFURL_UI": "tk"}))
        self.save_window("booklet")
        self.assert_classic(self.run_app(["--classic"], {"GITFURL_UI": "qt"}))

    def test_gitfurl_ui(self):
        self.assert_classic(self.run_app([], {"GITFURL_UI": "tk"}))
        self.save_window("classic")
        self.assert_booklet(self.run_app([], {"GITFURL_UI": "qt"}))  # wins over the setting
        self.assert_classic(self.run_app([], {"GITFURL_UI": "other"}))  # unknown: ignored

    def test_saved_setting(self):
        from gitfurl import viewprefs

        self.assertEqual(viewprefs.ViewPrefs().window, "booklet")
        self.save_window("classic")
        self.assert_classic(self.run_app([]))
        self.save_window("booklet")
        self.assert_booklet(self.run_app([]))
        self.view.write_text('{"window": "other"}')  # unknown: the default
        self.assert_booklet(self.run_app([]))

    def test_each_way_to_the_classic_window_says_it_is_deprecated(self):
        """The argument, GITFURL_UI=tk, the saved setting and both fallbacks: the deprecation
        line on stderr, last, before the window; the booklet window never prints it."""
        self.assert_classic(self.run_app(["--classic"]))
        self.assert_classic(self.run_app([], {"GITFURL_UI": "tk"}))
        self.save_window("classic")
        self.assert_classic(self.run_app([]))
        self.save_window("booklet")
        self.assert_classic(self.run_app([], load="PySide6 is not installed"),
                            "gitfurl: the booklet window could not load (PySide6 is not "
                            "installed); opening the classic window.")
        self.assert_classic(self.run_app([], start="no display"),
                            "gitfurl: the booklet window could not start (no display); "
                            "opening the classic window.")
        self.assert_booklet(self.run_app([]))
        self.assertEqual(app.deprecated_line(), DEPRECATED)

    def test_no_pyside6(self):
        """Not asked for by name: one line, then the classic window. --qt or GITFURL_UI=qt:
        one line and status 2, no window."""
        err = io.StringIO()
        with mock.patch.dict(sys.modules, {"PySide6": None, "PySide6.QtCore": None}), \
                mock.patch.dict("os.environ", self.env), \
                mock.patch("gitfurl.gui.main", return_value=0) as gui, \
                contextlib.redirect_stderr(err):
            self.assertEqual(qt_load_problem(), "PySide6 is not installed")
            self.assertEqual(app.main([]), 0)
        gui.assert_called_once()
        self.assertEqual(err.getvalue().splitlines(), [
            "gitfurl: the booklet window could not load (PySide6 is not installed); opening "
            "the classic window.", DEPRECATED])
        for argv, env in ((["--qt"], {}), ([], {"GITFURL_UI": "qt"})):
            code, err, gui, qt = self.run_app(argv, env, load="PySide6 is not installed")
            self.assertEqual(code, 2)
            self.assertEqual(err.splitlines(), [
                "gitfurl: the booklet window could not load (PySide6 is not installed)."])
            gui.assert_not_called()
            qt.assert_not_called()

    def test_no_display_known_before_starting(self):
        why = "no display: DISPLAY and WAYLAND_DISPLAY are not set"
        self.assertEqual(qt_start_problem({}), why)
        self.assertIsNone(qt_start_problem({"DISPLAY": ":1"}))
        self.assertIsNone(qt_start_problem({"WAYLAND_DISPLAY": "wayland-0"}))
        self.assertIsNone(qt_start_problem({"QT_QPA_PLATFORM": "offscreen"}))
        self.assertIn("DISPLAY is not set", qt_start_problem({"QT_QPA_PLATFORM": "xcb"}))
        code, err, gui, qt = self.run_app([], start=why)
        self.assert_classic((code, err, gui, qt), "gitfurl: the booklet window could not "
                            f"start ({why}); opening the classic window.")
        qt.assert_not_called()
        code, err, gui, qt = self.run_app(["--qt"], start=why)
        self.assertEqual(code, 2)
        gui.assert_not_called()

    def fail_in_qt(self, argv, *, execve=None, frozen=None, argv0=None, env=()):
        """Run app.main(argv) with Qt's main sending a fatal start message; os.execve and
        os._exit are replaced (_exit raises SystemExit). argv0: sys.argv[0] (the started
        command, where portable mode looks for gitfurl-data). (stderr, execve mock, _exit
        mock, Tk's main mock)."""
        def fatal(on_start_failure):
            on_start_failure("no Qt platform plugin could be initialized.\n\nAvailable: xcb")
            raise AssertionError("on_start_failure returned")

        err = io.StringIO()
        frozen_patch = (mock.patch.object(sys, "frozen", frozen, create=True)
                        if frozen is not None else contextlib.nullcontext())
        argv0_patch = (mock.patch.object(sys, "argv", [argv0])
                       if argv0 is not None else contextlib.nullcontext())
        with mock.patch("os.execve", side_effect=execve) as exec_, \
                mock.patch("os._exit", side_effect=SystemExit) as exit_, \
                mock.patch.dict("os.environ", {**self.env, **dict(env)}), argv0_patch, \
                mock.patch("gitfurl.qt.load_problem", return_value=None), \
                mock.patch("gitfurl.qt.start_problem", return_value=None), \
                mock.patch("gitfurl.qt.main", side_effect=fatal), \
                mock.patch("gitfurl.gui.main", return_value=3) as gui, \
                frozen_patch, contextlib.redirect_stderr(err), \
                self.assertRaises(SystemExit):
            app.main(argv)
        return err.getvalue(), exec_, exit_, gui

    def test_qt_failing_to_start(self):
        """A fatal Qt message while the application is made (on_start_failure, inside Qt's
        message handler): one line, then the process is replaced by a fresh one for the
        classic window (os.execve); no Tk runs in this process."""
        err, exec_, exit_, gui = self.fail_in_qt([])
        self.assertEqual(err.splitlines(), [
            "gitfurl: the booklet window could not start (no Qt platform plugin could be "
            "initialized.); opening the classic window."])
        gui.assert_not_called()
        exec_.assert_called_once()
        path, argv, env = exec_.call_args.args
        self.assertEqual(path, sys.executable)
        self.assertEqual(argv, [sys.executable, "-P", "-m", "gitfurl", "--classic"])
        home = str(Path(app.__file__).resolve().parent.parent)  # the folder holding gitfurl
        outer = {**os.environ, **self.env}
        self.assertEqual(env, {**outer, "GITFURL_UI": "tk", "PYTHONPATH": os.pathsep.join(
            p for p in (home, outer.get("PYTHONPATH", "")) if p)})
        self.assertTrue(env["PYTHONPATH"].startswith(home + os.pathsep)
                        or env["PYTHONPATH"] == home)
        exit_.assert_called_once_with(1)  # reached only because execve is mocked

    def test_qt_failing_to_start_frozen(self):
        """The release program restarts itself: its own path and --classic, no -m."""
        _, exec_, _, gui = self.fail_in_qt([], frozen=True)
        gui.assert_not_called()
        self.assertEqual(exec_.call_args.args[:2], (sys.executable, [sys.executable, "--classic"]))
        self.assertEqual(exec_.call_args.args[2]["GITFURL_UI"], "tk")

    def test_qt_failing_to_start_when_asked_for_by_name(self):
        """--qt: status 2 from the handler, no restart, no Tk."""
        err, exec_, exit_, gui = self.fail_in_qt(["--qt"])
        exit_.assert_called_once_with(2)
        exec_.assert_not_called()
        gui.assert_not_called()
        self.assertEqual(err.splitlines(), [
            "gitfurl: the booklet window could not start (no Qt platform plugin could be "
            "initialized.)."])

    def test_the_restart_failing(self):
        """execve itself failing: the reason, then status 1."""
        err, exec_, exit_, gui = self.fail_in_qt(
            [], execve=FileNotFoundError(2, "No such file or directory"))
        exit_.assert_called_once_with(1)
        gui.assert_not_called()
        lines = err.splitlines()
        self.assertEqual(len(lines), 2, err)
        self.assertTrue(lines[0].endswith("; opening the classic window."))
        self.assertEqual(lines[1], "gitfurl: could not start the classic window "
                                   "([Errno 2] No such file or directory).")

    def portable_beside_a_command(self):
        """A `gitfurl` command from source with a private gitfurl-data folder beside it:
        (the command's path, the folder)."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        bin_dir = Path(tmp.name) / "bin"
        bin_dir.mkdir(mode=0o700)
        command = bin_dir / "gitfurl"
        command.write_text("#!/bin/sh\n")
        data = bin_dir / "gitfurl-data"
        data.mkdir(mode=0o700)
        return str(command), Path(os.path.realpath(data))

    def test_the_restart_keeps_portable_mode(self):
        """From source, a gitfurl-data beside the `gitfurl` command is found through
        argv[0]; the restarted `python -m gitfurl` has no such argv[0] and would quietly use
        the home folder. So the restart names the folder in GITFURL_PORTABLE."""
        from gitfurl import paths

        command, data = self.portable_beside_a_command()
        with mock.patch.object(sys, "argv", [command]), \
                mock.patch.dict("os.environ", {paths.ENV: ""}):
            self.assertEqual(paths.portable_root(), data)
        with mock.patch.object(sys, "argv", [str(Path(app.__file__).with_name("__main__.py"))]), \
                mock.patch.dict("os.environ", {paths.ENV: ""}):
            self.assertIsNone(paths.portable_root())  # what the child would see without it
        _, exec_, _, gui = self.fail_in_qt([], argv0=command)
        gui.assert_not_called()
        env = exec_.call_args.args[2]
        self.assertEqual(env[paths.ENV], str(data))
        with mock.patch.object(sys, "argv", exec_.call_args.args[1][1:]), \
                mock.patch.dict("os.environ", env, clear=True):
            self.assertEqual(paths.portable_root(), data)  # the child finds the same folder

    def test_the_restart_keeps_portable_mode_off(self):
        """Portable mode off: the restart does not turn it on (GITFURL_PORTABLE stays as it
        was, empty here)."""
        _, exec_, _, _ = self.fail_in_qt([])
        self.assertEqual(exec_.call_args.args[2]["GITFURL_PORTABLE"], "")

    def test_the_restart_keeps_an_inherited_gitfurl_portable(self):
        from gitfurl import paths

        _, data = self.portable_beside_a_command()
        _, exec_, _, _ = self.fail_in_qt([], env={paths.ENV: str(data)})
        self.assertEqual(exec_.call_args.args[2][paths.ENV], str(data))

    def test_the_restart_refuses_a_portable_folder_that_became_unusable(self):
        """The folder checked at start went bad before the restart: the refusal, status 2,
        and no restart into the home folder."""
        from gitfurl import paths

        refused = paths.PortableRefused("portable mode: /x/gitfurl-data is a symbolic link")
        with mock.patch("gitfurl.app.portable_env", side_effect=refused):
            err, exec_, exit_, gui = self.fail_in_qt([])
        exec_.assert_not_called()
        gui.assert_not_called()
        exit_.assert_called_once_with(2)
        self.assertEqual(err.splitlines()[-1], "gitfurl: portable mode: /x/gitfurl-data is a "
                                               "symbolic link. Nothing was run.")

    def test_a_refused_portable_folder_stops_every_window_start_with_a_dialog(self):
        """portable_stop runs before the window is chosen; a window start (no argument,
        --classic or --qt) also shows the refusal as a dialog, the command line does not.
        Here Qt cannot load, so the dialog is Tk's (test_qt_parity_gaps has Qt's)."""
        for argv, dialog in (([], True), (["--classic"], True), (["--qt"], True),
                             (["cli", "doctor"], False)):
            with self.subTest(argv=argv):
                with mock.patch("gitfurl.paths.refusal", return_value="portable mode: x"), \
                        mock.patch("gitfurl.qt.load_problem", return_value="no PySide6"), \
                        mock.patch("tkinter.Tk"), \
                        mock.patch("tkinter.messagebox.showerror") as shown, \
                        mock.patch("gitfurl.qt.main") as qt, \
                        mock.patch("gitfurl.gui.main") as gui, \
                        contextlib.redirect_stderr(io.StringIO()) as err:
                    self.assertEqual(app.main(argv), 2)
                self.assertEqual(shown.called, dialog)
                qt.assert_not_called()
                gui.assert_not_called()
                self.assertEqual(err.getvalue(), "gitfurl: portable mode: x. Nothing was run.\n")

    def test_the_restart_does_not_import_a_gitfurl_folder_in_the_current_folder(self):
        """The source restart's interpreter options, exactly as classic_argv builds them
        (`python -P -m gitfurl`), run for real in a folder holding a planted gitfurl/ package
        whose __main__ writes a marker. Only the window argument is swapped for --help, so
        no window opens: the real gitfurl prints its usage and the marker is not written.
        Without -P the same run imports the planted package (the check can fail)."""
        real_src = str(Path(app.__file__).resolve().parent.parent)
        with tempfile.TemporaryDirectory() as tmp:
            planted = Path(tmp) / "gitfurl"
            planted.mkdir()
            marker = Path(tmp) / "planted-ran"
            (planted / "__init__.py").write_text("")
            (planted / "__main__.py").write_text(
                f"open({str(marker)!r}, 'w').close()\nprint('planted')\n")
            env = {**os.environ, "PYTHONPATH": real_src, "GITFURL_UI": "tk",
                   "GITFURL_PORTABLE": ""}
            with mock.patch.object(sys, "frozen", False, create=True):
                argv = app.classic_argv()
            self.assertEqual(argv[-1], "--classic")
            done = subprocess.run(argv[:-1] + ["--help"], cwd=tmp, env=env,
                                  capture_output=True, text=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertTrue(done.stdout.startswith("usage: gitfurl "), done.stdout)
            self.assertFalse(marker.exists())
            without = [a for a in argv[:-1] if a != "-P"] + ["--help"]
            done = subprocess.run(without, cwd=tmp, env=env, capture_output=True, text=True,
                                  timeout=60)
            self.assertEqual(done.stdout, "planted\n")  # the check above can fail
            self.assertTrue(marker.exists())

    def test_the_restart_finds_a_checkout_started_from_its_own_folder(self):
        """`python -m gitfurl` run from the folder that holds the package, with no
        PYTHONPATH (how the desktop entry starts an uninstalled checkout): -P drops that
        folder from sys.path, so restart_env puts it first on PYTHONPATH. Run for real with
        the restart's argv (--classic swapped for --help, so no window opens) and
        restart_env's environment, in that folder: the real gitfurl prints its usage."""
        home = Path(app.__file__).resolve().parent.parent
        outer = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        with mock.patch.dict("os.environ", {**outer, "GITFURL_PORTABLE": ""}, clear=True), \
                mock.patch.object(sys, "frozen", False, create=True):
            argv = app.classic_argv()
            env = app.restart_env()
        self.assertEqual(env["PYTHONPATH"], str(home))
        self.assertEqual(env["GITFURL_UI"], "tk")
        done = subprocess.run(argv[:-1] + ["--help"], cwd=home, env=env, capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.startswith("usage: gitfurl "), done.stdout)
        # without that PYTHONPATH the same run does not find gitfurl, unless an installed
        # copy elsewhere on sys.path answers instead (then this check says nothing)
        bare = {k: v for k, v in env.items() if k != "PYTHONPATH"}
        done = subprocess.run(argv[:-1] + ["--help"], cwd=home, env=bare, capture_output=True,
                              text=True, timeout=60)
        if "No module named gitfurl" not in done.stderr:
            self.assertEqual(done.returncode, 0, done.stderr)  # an installed gitfurl ran

    def test_the_restart_env_from_the_release_program(self):
        """The release program: no PYTHONPATH added (it carries its own gitfurl)."""
        with mock.patch.dict("os.environ", {"GITFURL_PORTABLE": "", "PYTHONPATH": ""}), \
                mock.patch.object(sys, "frozen", True, create=True):
            self.assertEqual(app.restart_env()["PYTHONPATH"], "")

    def test_the_line_before_a_restart_is_written_to_the_descriptor(self):
        """say_now writes to stderr's file descriptor with os.write (nothing left in a Python
        buffer when execve or _exit follows), after what Python had buffered there."""
        with tempfile.TemporaryFile("w+", encoding="utf-8") as f:
            f.write("earlier\n")  # still in the file object's buffer
            with mock.patch.object(sys, "stderr", f), \
                    mock.patch("os.write", wraps=os.write) as write:
                app.say_now("gitfurl: one line")
            self.assertEqual(write.call_args.args[0], f.fileno())
            f.seek(0)
            self.assertEqual(f.read(), "earlier\ngitfurl: one line\n")

    def test_the_restart_happens_at_most_once(self):
        """The restarted process (its arguments and environment as execve got them) opens
        the classic window and never touches Qt, so it cannot restart again; even with the
        argument lost, GITFURL_UI=tk alone does the same."""
        _, exec_, _, _ = self.fail_in_qt([])
        _, argv, env = exec_.call_args.args
        for child_argv in (argv[4:], []):
            with self.subTest(argv=child_argv):
                with mock.patch.dict("os.environ", env, clear=True), \
                        mock.patch("gitfurl.qt.load_problem") as load, \
                        mock.patch("gitfurl.qt.main") as qt, \
                        mock.patch("os.execve") as again, \
                        mock.patch("gitfurl.gui.main", return_value=0) as gui:
                    self.assertEqual(app.main(child_argv), 0)
                gui.assert_called_once()
                load.assert_not_called()
                qt.assert_not_called()
                again.assert_not_called()

    def test_the_classic_windows_errors_are_its_own_and_never_go_back_to_qt(self):
        code, err, gui, qt = self.run_app([], load="PySide6 is not installed", tk=1)
        self.assertEqual(code, 1)  # Tk's own status and message; no second try with Qt
        qt.assert_not_called()
        gui.assert_called_once()
        with mock.patch.dict("os.environ", self.env), \
                mock.patch("gitfurl.qt.main") as qt, \
                mock.patch("gitfurl.gui.main", side_effect=RuntimeError("Tk broke")):
            with self.assertRaises(RuntimeError):
                app.main(["--classic"])
            with self.assertRaises(RuntimeError):  # also after a fallback
                with mock.patch("gitfurl.qt.load_problem", return_value="x"), \
                        contextlib.redirect_stderr(io.StringIO()):
                    app.main([])
        qt.assert_not_called()

    def test_a_crash_inside_the_booklet_window_is_not_a_fallback(self):
        with self.assertRaises(RuntimeError):
            self.run_app([], qt_main=RuntimeError("inside the window"))

    def test_other_arguments_still_point_to_the_cli(self):
        for argv in (["--qt", "x"], ["--classic", "x"], ["doctor"]):
            code, err, gui, qt = self.run_app(argv)
            self.assertEqual(code, 2)
            self.assertIn("gitfurl cli", err)
            gui.assert_not_called()
            qt.assert_not_called()

    def test_selftest_without_pyside6_is_one_line_and_exit_2(self):
        err = io.StringIO()
        with mock.patch.dict(sys.modules, {"PySide6": None, "PySide6.QtCore": None}), \
                contextlib.redirect_stderr(err):
            self.assertEqual(app.main(["--qt-selftest"]), 2)
        self.assertEqual(err.getvalue().strip(), MISSING)

    @unittest.skipUnless(_pyside6(), "needs PySide6")
    @unittest.skipUnless(shutil.which("xvfb-run"), "needs xvfb-run (the classic window needs X)")
    @unittest.skipUnless(_tkinter(), "needs tkinter")
    @unittest.skipUnless(sys.platform.startswith("linux"), "reads /proc")
    def test_a_real_qt_start_failure_opens_the_real_classic_window(self):
        """Qt and Tk themselves, in a child process on a virtual display: an unknown platform
        plugin is a fatal Qt message while the application is made. One fallback line (stdout
        and stderr read together), the process restarts as `python -P -m gitfurl --classic`
        and that Tk window is still up 3 s later; Qt does not abort (status 134). The child
        is stopped through its own process group."""
        with tempfile.TemporaryDirectory() as tmp:
            env = {k: v for k, v in os.environ.items()
                   if k not in ("GITFURL_UI", "DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM")}
            env.update({name: str(Path(tmp) / name) for name in (
                "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME")})
            env.update(QT_QPA_PLATFORM="no-such-platform",
                       PYTHONPATH=os.pathsep.join(p for p in sys.path if p))
            proc = subprocess.Popen(
                ["xvfb-run", "-a", sys.executable, "-m", "gitfurl"], env=env,
                # Ubuntu's xvfb-run (24.04) sends the program's stderr to its stdout
                # ("$@" 2>&1), other builds leave it on stderr: read both as one stream
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                start_new_session=True)
            classic = [sys.executable, "-P", "-m", "gitfurl", "--classic"]
            try:
                # xvfb-run waits for its server first; then the restarted process must
                # appear and still be there (its window open) 3 s later
                deadline = time.monotonic() + 60
                while (proc.poll() is None and time.monotonic() < deadline
                       and classic not in _session_commands(proc.pid)):
                    time.sleep(0.2)
                time.sleep(3)
                alive = proc.poll() is None
                commands = _session_commands(proc.pid)
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid, signal.SIGTERM)
                output, _ = proc.communicate(timeout=30)
        self.assertTrue(alive, f"exited with {proc.returncode}: {output}")
        self.assertNotIn(proc.returncode, (134, -signal.SIGABRT))
        self.assertIn(classic, commands, commands)
        fallback = [line for line in output.splitlines()
                    if line.startswith("gitfurl: the booklet window")]
        self.assertIn(DEPRECATED, output.splitlines())  # from the restarted process
        self.assertEqual(len(fallback), 1, output)
        self.assertTrue(fallback[0].startswith("gitfurl: the booklet window could not start ("))
        self.assertTrue(fallback[0].endswith("); opening the classic window."))


def _session_commands(sid: int) -> list[list[str]]:
    """The command lines of the processes in session sid (Linux /proc)."""
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text()
            fields = stat[stat.rindex(")") + 2:].split()
            if int(fields[3]) == sid:  # state ppid pgrp session
                found.append((entry / "cmdline").read_bytes().decode().split("\0")[:-1])
        except (OSError, ValueError, IndexError):
            continue
    return found


class ModelTests(unittest.TestCase):
    def test_slug(self):
        self.assertEqual(slug("Example Game: Gold Edition"), "example-game-gold-edition")
        self.assertEqual(slug("***"), "game")
        self.assertLessEqual(len(slug("x" * 99)), 60)

    def test_auto_prefix_counts_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(auto_prefix("Demo", root), "demo")
            (root / "demo").mkdir()
            (root / "demo-2").mkdir()
            self.assertEqual(auto_prefix("Demo", root), "demo-3")

    def test_stages(self):
        self.assertEqual(stages_for("native", False), ["Unpack the archives", "Ready"])
        self.assertEqual(stages_for("native", True, True),
                         ["Create the prefix", "Unpack the archives", "Add the setup's entries",
                          "Ready"])
        self.assertEqual(stages_for("wine", True), ["Create the prefix", "Run Setup", "Ready"])
        self.assertEqual(stages_for("unsupported", True), [])


class HouseTests(unittest.TestCase):
    NATIVE = stages_for("native", True)  # create, unpack, ready
    WINE = stages_for("wine", True)  # create, Setup, ready

    def test_before_a_run_the_outline(self):
        self.assertEqual(house_for([]), House(1, True, faint=True,
                                              label="Pick a setup.exe to start building"))
        self.assertTrue(house_for(self.NATIVE).faint)

    def test_each_stage_lifts_its_piece(self):
        self.assertEqual([house_for(self.NATIVE, i).stage for i in range(2)], [1, 2])
        self.assertEqual([house_for(self.WINE, i).stage for i in range(2)], [1, 2])
        self.assertFalse(house_for(self.NATIVE, 0).plain)
        self.assertEqual(house_for(stages_for("native", False), 0).stage, 2)

    def test_finished_and_failed(self):
        self.assertEqual(house_for(self.WINE, 1, "ok"), House(3, True, label="Built"))
        failed = house_for(self.WINE, 1, "fail")
        self.assertEqual((failed.stage, failed.plain, failed.failed, failed.label),
                         (2, True, True, "Stopped here"))
        self.assertEqual(house_for(self.NATIVE, 0, "fail").stage, 1)

    def test_every_picture_is_there(self):
        for stage in (1, 2, 3):
            for plain in (True, False):
                self.assertTrue(art.svg_data(stage, plain).startswith(b"<svg"))
        self.assertEqual(art.house_file(9).name, "house-3-plain.svg")


class TypeScaleTests(unittest.TestCase):
    def test_body_never_below_14_px_and_scales_with_the_desktop(self):
        self.assertEqual(sizes(10)["body"], 14)
        self.assertEqual((sizes(14)["small"], sizes(14)["heading"], sizes(14)["title"]),
                         (12, 18, 26))
        self.assertGreaterEqual(sizes(14)["numeral"], 44)
        self.assertEqual(sizes(21)["body"], 21)
        self.assertEqual((sizes(14)["mono"], sizes(16)["mono"]), (12, 12))


class BlockIconTests(unittest.TestCase):
    def test_a_block_has_its_knobs_and_the_art_tones(self):
        import xml.etree.ElementTree as ET

        from gitfurl import blockicons, theme

        svg = blockicons.block_svg(theme.WORKSHOP_BLUE, 2, 2, size=24)
        root = ET.fromstring(svg)
        ns = "{http://www.w3.org/2000/svg}"
        self.assertEqual(len(root.findall(f"{ns}ellipse")), 4)  # one lit top per knob
        fills = {e.get("fill") for e in root}
        self.assertEqual(fills, set(blockicons.tones(theme.WORKSHOP_BLUE)))
        self.assertEqual({e.get("stroke") for e in root}, {theme.CHARCOAL})
        self.assertEqual(blockicons.tones(theme.WORKSHOP_BLUE),
                         ("#67B4D2", theme.WORKSHOP_BLUE, "#18769C"))  # as in house-3.svg
        self.assertEqual(len(ET.fromstring(blockicons.block_svg(theme.WORKSHOP_LIME, 2, 1))
                             .findall(f"{ns}ellipse")), 2)

    def test_band_is_a_row_of_knobbed_plates(self):
        import xml.etree.ElementTree as ET

        from gitfurl import blockicons

        root = ET.fromstring(blockicons.band_svg(200))
        ns = "{http://www.w3.org/2000/svg}"
        plates = len(root.findall(f"{ns}rect")) // 2
        self.assertGreaterEqual(plates * 20, 200)
        self.assertEqual(len(root.findall(f"{ns}ellipse")), 2 * plates)


if __name__ == "__main__":
    unittest.main()
