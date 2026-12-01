"""Deleting the disc image after a successful install (--delete-image, the window's checkbox):
every refusal, the order of operations, the plan and approval lines, the command line and the
window. Synthetic images in temporary folders; udisksctl and the install run are faked."""

import contextlib
import io
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from test_media import FakeUdisks, image

from gitfurl import cli, discdelete, media

HERE = Path(__file__).resolve().parent


class FakeDisc:
    """Stands in for an AttachedDisc: detach() records itself and frees the device, or fails
    (raises), or leaves the device recorded (partial)."""

    def __init__(self, order, fail=False, partial=False):
        self.order, self.fail, self.partial = order, fail, partial
        self.device = "/dev/loop7"

    def detach(self):
        self.order.append("detach")
        if self.fail:
            raise media.DiscError("udisksctl unmount failed: target is busy")
        if not self.partial:
            self.device = None


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name).resolve()
        self.env = {"HOME": str(self.base / "home"), "XDG_DATA_HOME": str(self.base / "data"),
                    "XDG_STATE_HOME": str(self.base / "state"),
                    "XDG_CONFIG_HOME": str(self.base / "config")}
        patcher = mock.patch.dict("os.environ", self.env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.folder = self.base / "isos"
        self.folder.mkdir()
        self.iso = image(self.folder / "disc.iso", [b"BEA01", b"NSR02"])
        self.img = media.probe(self.iso)
        self.order = []

    def finish(self, success=True, why="", disc=None, answer=True, img=None, **kw):
        def confirm(text):
            self.order.append("confirm")
            self.asked = text
            return answer() if callable(answer) else answer

        return discdelete.finish(img or self.img, disc or FakeDisc(self.order),
                                 success=success, why_not=why, confirm=confirm, **kw)

    def assertKept(self, outcome, reason):
        self.assertFalse(outcome.deleted)
        self.assertIn(reason, outcome.reason)
        self.assertTrue(outcome.line().startswith("Kept disc.iso: "), outcome.line())


class Order(Base):
    def test_detach_then_identity_then_confirm_then_identity_then_unlink(self):
        real_check, real_unlink = discdelete.check_identity, os.unlink

        def check(*a, **k):
            self.order.append("identity")
            return real_check(*a, **k)

        def unlink(name, *, dir_fd=None):
            self.order.append("unlink")
            self.assertEqual(name, "disc.iso")  # the name, on the folder's fd
            self.assertIsNotNone(dir_fd)
            return real_unlink(name, dir_fd=dir_fd)

        with mock.patch.object(discdelete, "check_identity", check), \
                mock.patch.object(discdelete.os, "unlink", unlink):
            out = self.finish()
        self.assertTrue(out.deleted)
        self.assertEqual(out.line(), "Deleted disc.iso")
        self.assertEqual(self.order, ["detach", "identity", "confirm", "identity", "unlink"])
        self.assertFalse(self.iso.exists())
        self.assertTrue(self.folder.is_dir())  # only the file, never its folder

    def test_nothing_else_is_deleted(self):
        side = self.folder / "disc.cue"
        side.write_text("sidecar")
        self.assertTrue(self.finish().deleted)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["disc.cue"])

    def test_the_folder_fd_is_closed(self):
        before = len(os.listdir("/proc/self/fd"))
        self.finish()
        self.finish(success=False)
        self.assertEqual(len(os.listdir("/proc/self/fd")), before)


class Refusals(Base):
    def test_not_success(self):
        out = self.finish(success=False, why="the installer exited with status 1")
        self.assertKept(out, "the installer exited with status 1")
        self.assertEqual(self.order, [])  # not even detached here
        self.assertTrue(self.iso.exists())

    def test_a_stopped_run(self):
        out = self.finish(success=False, why="the run was stopped")
        self.assertKept(out, "the run was stopped")
        self.assertTrue(self.iso.exists())

    def test_native_success_needs_every_crc_and_no_stop(self):
        ok = SimpleNamespace(stopped=False, error=None, crc_errors=[], crc_kept=[])
        self.assertEqual(discdelete.native_success(SimpleNamespace(status=0, result=ok)),
                         (True, ""))
        for change, why in ((dict(stopped=True), "stopped"),
                            (dict(error="boom"), "CRC-32 matched"),
                            (dict(crc_errors=["a"]), "CRC-32 matched"),
                            (dict(crc_kept=["a"]), "were kept")):
            res = SimpleNamespace(status=0, result=SimpleNamespace(**{**vars(ok), **change}))
            got = discdelete.native_success(res)
            self.assertFalse(got[0])
            self.assertIn(why, got[1])
        self.assertFalse(discdelete.native_success(SimpleNamespace(status=1, result=ok))[0])
        self.assertFalse(discdelete.native_success(SimpleNamespace(status=0, result=None))[0])

    def test_a_failed_detach(self):
        out = self.finish(disc=FakeDisc(self.order, fail=True))
        self.assertKept(out, "not detached cleanly")
        self.assertNotIn("confirm", self.order)
        self.assertTrue(self.iso.exists())

    def test_a_partial_detach(self):
        out = self.finish(disc=FakeDisc(self.order, partial=True))
        self.assertKept(out, "still attached")
        self.assertTrue(self.iso.exists())

    def test_a_changed_inode(self):
        new = self.folder / "new.iso"
        shutil.copy2(self.iso, new)
        os.replace(new, self.iso)  # same name, size and time; another file
        self.assertKept(self.finish(), "changed after it was read")
        self.assertTrue(self.iso.exists())

    def test_a_changed_size(self):
        with open(self.iso, "ab") as f:
            f.write(b"x")
        st = os.stat(self.iso)
        os.utime(self.iso, ns=(st.st_atime_ns, self.img.identity[3]))
        self.assertKept(self.finish(), "changed after it was read")

    def test_a_changed_mtime(self):
        os.utime(self.iso, ns=(0, self.img.identity[3] + 1))
        self.assertKept(self.finish(), "changed after it was read")

    def test_a_link(self):
        real = self.folder / "real.iso"
        os.replace(self.iso, real)
        self.iso.symlink_to(real)
        self.assertKept(self.finish(), "is a link")
        self.assertTrue(real.exists() and self.iso.is_symlink())

    def test_a_non_regular_file(self):
        self.iso.unlink()
        os.mkfifo(self.iso)
        self.assertKept(self.finish(), "not a regular file")
        self.assertTrue(stat.S_ISFIFO(os.lstat(self.iso).st_mode))

    def test_a_hard_link(self):
        os.link(self.iso, self.folder / "other-name.iso")
        self.assertKept(self.finish(), "other names (hard links)")
        self.assertTrue(self.iso.exists())

    def test_a_linked_folder_on_the_path(self):
        (self.base / "via").symlink_to(self.folder)
        img = media.DiscImage(self.base / "via" / "disc.iso", self.img.filesystem,
                              self.img.identity)
        self.assertKept(self.finish(img=img), "without following a link")
        self.assertTrue(self.iso.exists())

    def test_a_file_replaced_between_the_question_and_the_unlink(self):
        def swap():
            new = self.folder / "new.iso"
            shutil.copy2(self.iso, new)
            os.replace(new, self.iso)
            return True

        out = self.finish(answer=swap)
        self.assertKept(out, "changed after it was read")
        self.assertTrue(self.iso.exists())

    def test_a_protected_root(self):
        logs = self.base / "state" / "gitfurl" / "logs"
        logs.mkdir(parents=True)
        shutil.copy2(self.iso, logs / "disc.iso")
        img = media.probe(logs / "disc.iso")
        self.assertKept(self.finish(img=img), "which gitfurl protects")
        self.assertTrue((logs / "disc.iso").exists())

    def test_the_default_games_folder(self):
        games = self.base / "data" / "gitfurl" / "prefixes"
        games.mkdir(parents=True)
        shutil.copy2(self.iso, games / "disc.iso")
        img = media.probe(games / "disc.iso")
        self.assertKept(self.finish(img=img), "which gitfurl protects")
        self.assertEqual(self.order, ["detach"])

    def test_the_saved_games_folder(self):
        with mock.patch("gitfurl.gamesfolder.protected_roots", return_value=[self.folder]):
            self.assertKept(self.finish(), "which gitfurl protects")
            self.assertIn("which gitfurl protects", discdelete.place_problem(self.img))
        self.assertTrue(self.iso.exists())

    def test_inside_a_prefix(self):
        (self.folder / "drive_c").mkdir()  # the folder holding the image looks like a prefix
        self.assertKept(self.finish(), "inside a Wine prefix")
        (self.folder / "drive_c").rmdir()
        self.assertKept(self.finish(prefixes=[self.base]), "which gitfurl protects")
        self.assertTrue(self.iso.exists())

    def test_owner_mismatch_of_the_file(self):
        self.assertKept(self.finish(uid=os.getuid() + 1), "not yours")
        self.assertTrue(self.iso.exists())

    def test_owner_mismatch_of_the_folder(self):
        real = os.fstat

        def fstat(fd):
            st = real(fd)
            if stat.S_ISDIR(st.st_mode):
                fields = list(st)
                fields[4] = os.getuid() + 1  # st_uid
                return os.stat_result(fields)
            return st

        with mock.patch.object(discdelete.os, "fstat", fstat):
            self.assertKept(self.finish(), "its folder is not yours")
        self.assertTrue(self.iso.exists())

    def test_no_dir_fd_support_is_refused_with_no_fallback(self):
        with mock.patch.object(discdelete, "supported", return_value=False), \
                mock.patch.object(discdelete.os, "unlink") as unlink:
            self.assertKept(self.finish(), "cannot check the file safely")
        unlink.assert_not_called()
        self.assertTrue(self.iso.exists())

    def test_a_group_or_world_writable_folder(self):
        for mode in (0o775, 0o757, 0o1777):  # the sticky bit does not help
            self.folder.chmod(mode)
            self.assertKept(self.finish(), "its folder can be changed by other users")
            self.assertTrue(self.iso.exists())
        self.folder.chmod(0o755)
        self.assertTrue(self.finish().deleted)

    def test_an_error_from_place_problem_keeps_it(self):
        with mock.patch.object(discdelete, "place_problem",
                               side_effect=OSError(13, "Permission denied")):
            self.assertKept(self.finish(), "its place could not be checked")
        self.assertTrue(self.iso.exists())

    def test_an_error_from_protected_roots_keeps_it(self):
        with mock.patch("gitfurl.gamesfolder.protected_roots", side_effect=ValueError("bad")):
            self.assertKept(self.finish(), "its place could not be checked (bad)")
        self.assertTrue(self.iso.exists())

    def test_an_error_from_open_folder_keeps_it(self):
        with mock.patch.object(discdelete, "open_folder", side_effect=OSError(5, "I/O error")):
            self.assertKept(self.finish(), "its folder could not be opened")
        self.assertTrue(self.iso.exists())

    def test_ctrl_c_at_the_question_keeps_it(self):
        def interrupt():
            raise KeyboardInterrupt

        self.assertKept(self.finish(answer=interrupt), "you chose to keep it")
        self.assertTrue(self.iso.exists())

    def test_an_error_at_the_question_keeps_it(self):
        def boom():
            raise RuntimeError("no display")

        self.assertKept(self.finish(answer=boom), "the question could not be asked")
        self.assertTrue(self.iso.exists())

    def test_a_linked_folder_in_the_given_path(self):
        (self.base / "via").symlink_to(self.folder)
        img = media.probe(self.base / "via" / "disc.iso")
        self.assertEqual(img.path, self.iso)  # the probe resolves it
        self.assertTrue(discdelete.through_link(img))
        self.assertEqual(discdelete.plan_line(img), discdelete.LINK_LINE)
        self.assertEqual(discdelete.plan_line(img, dry_run=True), discdelete.LINK_LINE)
        out = self.finish(img=img)
        self.assertKept(out, discdelete.LINK_REASON)
        self.assertEqual(self.order, [])  # not detached here, not asked
        self.assertTrue(self.iso.exists() and (self.base / "via").is_symlink())

    def test_a_path_given_directly_is_not_a_link(self):
        self.assertFalse(discdelete.through_link(self.img))
        self.assertFalse(discdelete.through_link(
            media.DiscImage(self.iso, "udf", self.img.identity)))  # nothing recorded

    def test_keep_is_the_answer_unless_yes(self):
        self.assertKept(self.finish(answer=False), "you chose to keep it")
        self.assertTrue(self.iso.exists())

    @unittest.skipIf(os.getuid() == 0, "root may delete in a read-only folder")
    def test_a_read_only_folder(self):
        self.folder.chmod(0o500)
        self.addCleanup(self.folder.chmod, 0o700)
        self.assertKept(self.finish(), "could not be deleted")
        self.assertTrue(self.iso.exists())


class Words(Base):
    def test_plan_question_and_dry_run_lines(self):
        size = discdelete.size_text(self.img.identity[2])
        self.assertEqual(discdelete.plan_line(self.img),
                         f"after a successful install: delete disc.iso ({size}); this cannot "
                         "be undone")
        self.assertEqual(discdelete.plan_line(self.img, dry_run=True),
                         f"would delete disc.iso ({size}) after a successful install (dry run: "
                         "nothing is deleted)")
        self.assertEqual(discdelete.question(self.img),
                         f"Delete disc.iso ({size})? It cannot be undone.")

    def test_control_characters_are_not_shown(self):
        odd = image(self.folder / "a\x1b[31mb.iso", [b"CD001"])
        img = media.probe(odd)
        self.assertIn("a?[31mb.iso", discdelete.question(img))
        self.assertNotIn("\x1b", discdelete.plan_line(img))

    def test_the_log_gets_the_line(self):
        log = self.base / "run.log"
        fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        discdelete.append_log(log, "Deleted disc.iso")
        self.assertIn("Deleted disc.iso", log.read_text())
        self.assertEqual(stat.S_IMODE(os.stat(log).st_mode), 0o600)
        discdelete.append_log(self.base / "missing.log", "x")  # no file: nothing made
        self.assertFalse((self.base / "missing.log").exists())


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


@contextlib.contextmanager
def terminal(answers):
    it = iter(answers)

    def fake_input(prompt=""):
        print(prompt, end="")
        try:
            got = next(it)
        except StopIteration:
            raise EOFError from None
        if isinstance(got, type) and issubclass(got, BaseException):
            raise got
        print(got)
        return got

    with mock.patch.object(sys.stdin, "isatty", return_value=True), \
            mock.patch("builtins.input", fake_input):
        yield


class Cli(Base):
    """The Wine route end to end: the disc attached by a faked udisksctl, the installer run
    faked at subprocess level (as tests/test_setup_choices.py does). No process starts."""

    def setUp(self):
        super().setUp()
        self.mnt = self.base / "mnt"
        self.mnt.mkdir()
        (self.mnt / "setup.exe").write_bytes(b"MZ" + bytes(100))
        self.prefix = self.base / "data" / "gitfurl" / "prefixes" / "p1"
        (self.prefix / "drive_c").mkdir(parents=True)
        blocked = mock.patch("gitfurl.gamesfolder.blocked", return_value=None)
        blocked.start()
        self.addCleanup(blocked.stop)

    def install(self, *extra, status=0, answers=None):
        def fake_run(argv, **kw):
            return subprocess.CompletedProcess(argv, status)

        run = mock.Mock(side_effect=fake_run)
        ctx = terminal(answers) if answers is not None else \
            mock.patch.object(sys.stdin, "isatty", return_value=False)
        with FakeUdisks(self.iso, self.mnt) as fake, \
                mock.patch("shutil.which", return_value="/x/wine"), \
                mock.patch("subprocess.run", run), \
                mock.patch("gitfurl.prefixes.run_in_group", run), \
                mock.patch("gitfurl.runner._run_in_group", run), \
                mock.patch("gitfurl.runner.RunControl.started", new_callable=mock.PropertyMock,
                           return_value=True), ctx:
            code, out, err = run_cli("install", str(self.iso), "--prefix", "p1",
                                     "--no-memory-limit", *extra)
        self.fake = fake
        return code, out, err

    def logs(self):
        logs = self.base / "state" / "gitfurl" / "logs"
        log = next(p for p in logs.glob("p1-*.log") if not p.name.endswith(".setup.log"))
        return log.read_text(), next(logs.glob("p1-*.timeline.txt")).read_text()

    def test_yes_and_delete_image_deletes_after_the_detach(self):
        code, out, err = self.install("--yes", "--delete-image")
        self.assertEqual(code, 0, out + err)
        self.assertFalse(self.iso.exists())
        self.assertFalse(self.fake.mounted or self.fake.looped)
        plan = out.index("after a successful install: delete disc.iso (")
        self.assertLess(plan, out.index("installer exited with status 0"))
        self.assertIn("? It cannot be undone. yes (--yes with --delete-image)", out)
        self.assertIn("\nDeleted disc.iso\n", out)
        log, timeline = self.logs()
        self.assertIn("Deleted disc.iso", log)
        self.assertIn("Deleted disc.iso", timeline)

    def test_yes_alone_never_deletes(self):
        code, out, _ = self.install("--yes")
        self.assertEqual(code, 0)
        self.assertTrue(self.iso.exists())
        self.assertNotIn("Deleted", out)
        self.assertNotIn("delete disc.iso", out)

    def test_without_yes_anything_but_a_typed_yes_keeps_it(self):
        code, out, _ = self.install("--delete-image", answers=["yes", "yes", "no"])
        self.assertEqual(code, 0)
        self.assertTrue(self.iso.exists())
        self.assertIn("Kept disc.iso: you chose to keep it", out)

    def test_without_yes_a_typed_yes_deletes_it(self):
        code, out, _ = self.install("--delete-image", answers=["yes", "yes", "yes"])
        self.assertEqual(code, 0)
        self.assertFalse(self.iso.exists())
        self.assertIn("Deleted disc.iso", out)

    def test_ctrl_c_at_the_question_keeps_it_and_the_status(self):
        code, out, err = self.install("--delete-image",
                                      answers=["yes", "yes", KeyboardInterrupt])
        self.assertEqual(code, 0, out + err)
        self.assertTrue(self.iso.exists())
        self.assertIn(f"disc image: {self.iso}\n", out)  # the full path before the question
        self.assertIn("Kept disc.iso: you chose to keep it", out)
        log, timeline = self.logs()
        self.assertIn("Kept disc.iso: you chose to keep it", timeline)
        self.assertIn("Installer exited with status 0", timeline)  # the end row
        self.assertIn("Kept disc.iso", log)

    def test_an_error_in_the_step_still_ends_the_timeline(self):
        with mock.patch.object(discdelete, "finish", side_effect=RuntimeError("boom")):
            code, out, _ = self.install("--yes", "--delete-image")
        self.assertEqual(code, 0)
        self.assertTrue(self.iso.exists())
        self.assertIn("Kept disc.iso: an error (boom)", out)
        _log, timeline = self.logs()
        self.assertIn("Installer exited with status 0", timeline)

    def test_a_link_to_the_image_is_not_deleted(self):
        link = self.base / "link.iso"
        link.symlink_to(self.iso)
        with FakeUdisks(self.iso, self.mnt) as fake:
            code, _, err = run_cli("install", str(link), "--prefix", "p1", "--yes",
                                   "--delete-image")
        self.assertEqual(code, 1)
        self.assertIn(discdelete.LINK_REASON, err)
        self.assertEqual(fake.calls, [])
        self.assertTrue(self.iso.exists() and link.is_symlink())

    def test_a_linked_folder_in_the_given_path_keeps_it(self):
        via = self.base / "via"
        via.symlink_to(self.folder)
        def fake_run(argv, **kw):
            return subprocess.CompletedProcess(argv, 0)

        run = mock.Mock(side_effect=fake_run)
        with FakeUdisks(self.iso, self.mnt), \
                mock.patch("shutil.which", return_value="/x/wine"), \
                mock.patch("subprocess.run", run), \
                mock.patch("gitfurl.prefixes.run_in_group", run), \
                mock.patch("gitfurl.runner._run_in_group", run), \
                mock.patch("gitfurl.runner.RunControl.started", new_callable=mock.PropertyMock,
                           return_value=True):
            code, out, err = run_cli("install", str(via / "disc.iso"), "--prefix", "p1",
                                     "--no-memory-limit", "--yes", "--delete-image")
        self.assertEqual(code, 0, out + err)
        self.assertIn(discdelete.LINK_LINE, out)
        self.assertNotIn("delete disc.iso (", out)
        self.assertNotIn("It cannot be undone", out)  # not asked
        self.assertIn(f"Kept disc.iso: {discdelete.LINK_REASON}", out)
        self.assertTrue(self.iso.exists() and via.is_symlink())

    def test_a_failed_install_keeps_it_and_its_status(self):
        code, out, _ = self.install("--yes", "--delete-image", status=1)
        self.assertEqual(code, 1)
        self.assertTrue(self.iso.exists())
        self.assertIn("Kept disc.iso: the installer exited with status 1", out)
        self.assertNotIn("It cannot be undone.", out)  # never asked
        _log, timeline = self.logs()
        self.assertIn("Kept disc.iso", timeline)

    @unittest.skipIf(os.getuid() == 0, "root may delete in a read-only folder")
    def test_a_read_only_folder_is_a_message_not_a_failure(self):
        self.folder.chmod(0o500)
        self.addCleanup(self.folder.chmod, 0o700)
        code, out, err = self.install("--yes", "--delete-image")
        self.assertEqual(code, 0, out + err)
        self.assertTrue(self.iso.exists())
        self.assertIn("Kept disc.iso: it could not be deleted (Permission denied)", out)
        log, _timeline = self.logs()
        self.assertIn("Kept disc.iso", log)

    def test_dry_run_shows_the_line_and_deletes_nothing(self):
        code, out, _ = self.install("--dry-run", "--yes", "--delete-image")
        self.assertEqual(code, 0)
        self.assertTrue(self.iso.exists())
        self.assertIn("would delete disc.iso (", out)
        self.assertIn("(dry run: nothing is deleted)", out)
        self.assertNotIn("Deleted", out)
        self.assertNotIn("Kept", out)

    def test_only_for_a_disc_image(self):
        code, _, err = run_cli("install", str(self.mnt / "setup.exe"), "--prefix", "p1",
                               "--dry-run", "--delete-image")
        self.assertEqual(code, 1)
        self.assertIn("--delete-image applies only to a disc image", err)

    def test_a_protected_place_is_refused_before_attaching(self):
        with mock.patch("gitfurl.gamesfolder.protected_roots", return_value=[self.folder]):
            code, out, err = self.install("--yes", "--delete-image")
        self.assertEqual(code, 1)
        self.assertIn("cannot be deleted", err)
        self.assertIn("Nothing was attached or run.", err)
        self.assertEqual(self.fake.calls, [])
        self.assertTrue(self.iso.exists())

    def test_not_in_install_defaults(self):
        from gitfurl import installprefs

        self.install("--yes", "--delete-image")
        target = installprefs.path_for()
        text = target.read_text() if target.exists() else ""
        self.assertNotIn("delete", text)


class Window(unittest.TestCase):
    def test_checkbox_and_dialog_under_xvfb(self):
        if shutil.which("xvfb-run") is None:
            self.skipTest("xvfb-run not available")
        try:
            import tkinter  # noqa: F401
        except ImportError:
            self.skipTest("tkinter not installed")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            (base / "isos").mkdir()
            iso = image(base / "isos" / "disc.iso", [b"BEA01", b"NSR02"])
            mnt = base / "mnt"
            mnt.mkdir()
            (mnt / "setup.exe").write_bytes(b"MZ" + bytes(100))
            other = base / "other" / "setup.exe"
            other.parent.mkdir()
            other.write_bytes(b"MZ" + bytes(100))
            log = base / "s" / "run.log"
            log.parent.mkdir()
            log.write_text("log\n")
            log.chmod(0o600)
            bin_dir = base / "bin"
            bin_dir.mkdir()
            (bin_dir / "wine").write_text("#!/bin/sh\necho wine-9.0\n")
            (bin_dir / "wine").chmod(0o755)
            env = {**os.environ, "PYTHONPATH": f"{HERE.parent / 'src'}:{HERE}",
                   "HOME": str(base), "XDG_DATA_HOME": str(base / "d"),
                   "XDG_STATE_HOME": str(base / "s"), "XDG_CONFIG_HOME": str(base / "c"),
                   "PATH": f"{bin_dir}:{os.environ['PATH']}"}
            env.pop("PROTONPATH", None)
            proc = subprocess.Popen(
                ["xvfb-run", "-a", sys.executable, str(HERE / "gui_disc_delete_driver.py"),
                 str(iso), str(mnt), str(other), str(log)],
                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                start_new_session=True)
            try:
                out, err = proc.communicate(timeout=90)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)  # its own process group only
                proc.communicate()
                self.fail("the window driver did not finish")
        self.assertEqual(proc.returncode, 0, (out + err)[-3000:])
        self.assertIn("OK disc delete", out)


if __name__ == "__main__":
    unittest.main()
