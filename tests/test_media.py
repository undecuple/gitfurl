"""Disc images: probing, finding Setup, attach and detach with udisksctl faked."""

import io
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from gitfurl import cleanup, cli, media

SECTOR = media.SECTOR
HERE = Path(__file__).resolve().parent


def image(path: Path, ids: list[bytes], size: int = 64 * SECTOR) -> Path:
    """A synthetic disc image: volume descriptors with these ids from sector 16."""
    data = bytearray(size)
    for i, ident in enumerate(ids):
        pos = (media.FIRST_DESCRIPTOR + i) * SECTOR
        data[pos] = 0
        data[pos + 1:pos + 6] = ident
    path.write_bytes(bytes(data))
    return path


class Probe(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def test_udf_and_iso9660_are_recognised(self):
        udf = media.probe(image(self.dir / "a.iso", [b"BEA01", b"NSR02", b"TEA01"]))
        self.assertEqual(udf.filesystem, "udf")
        iso = media.probe(image(self.dir / "b.iso", [b"CD001"]))
        self.assertEqual(iso.filesystem, "iso9660")
        both = media.probe(image(self.dir / "c.iso", [b"CD001", b"BEA01", b"NSR03"]))
        self.assertEqual(both.filesystem, "udf")  # a bridge disc: UDF is preferred

    def test_other_files_are_not_disc_images(self):
        self.assertIsNone(media.probe(image(self.dir / "setup.exe", [b"MZ\x90\x00\x03"])))
        small = self.dir / "small.iso"
        small.write_bytes(b"CD001" * 10)
        self.assertIsNone(media.probe(small))
        self.assertIsNone(media.probe(self.dir / "missing.iso"))
        self.assertIsNone(media.probe(self.dir))

    def test_a_link_is_not_followed(self):
        real = image(self.dir / "real.iso", [b"CD001"])
        (self.dir / "link.iso").symlink_to(real)
        self.assertIsNone(media.probe(self.dir / "link.iso"))

    def test_describe_names_attach_mount_and_detach(self):
        text = "\n".join(media.probe(image(self.dir / "a.iso", [b"NSR02"])).describe())
        self.assertIn("read-only", text)
        for step in ("attach:", "mount:", "detach:", "unmounts", "removes the loop device",
                     "cleanup: off"):
            self.assertIn(step, text)
        self.assertIn("UDF", text)


class FindSetup(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def test_setup_at_the_root_any_case(self):
        (self.root / "Setup.EXE").write_bytes(b"MZ")
        (self.root / "data.bin").write_bytes(b"x")
        self.assertEqual(media.find_setup(self.root).name, "Setup.EXE")

    def test_autorun_names_the_program(self):
        (self.root / "Bin").mkdir()
        (self.root / "Bin" / "Launch.exe").write_bytes(b"MZ")
        (self.root / "AUTORUN.INF").write_text('[AutoRun]\r\nicon=x.ico\r\nopen="bin\\launch.exe" /x\r\n')
        self.assertEqual(media.find_setup(self.root), self.root / "Bin" / "Launch.exe")

    def test_autorun_cannot_leave_the_disc(self):
        (self.root / "autorun.inf").write_text("[autorun]\nopen=..\\..\\evil.exe\n")
        with self.assertRaises(media.DiscError):
            media.find_setup(self.root)
        (self.root / "autorun.inf").write_text("[autorun]\nopen=C:\\evil.exe\n")
        with self.assertRaises(media.DiscError):
            media.find_setup(self.root)

    def test_none_or_two_is_refused(self):
        with self.assertRaises(media.DiscError):
            media.find_setup(self.root)
        (self.root / "setup.exe").write_bytes(b"MZ")
        (self.root / "install.exe").write_bytes(b"MZ")
        with self.assertRaises(media.DiscError):
            media.find_setup(self.root)

    def test_a_linked_setup_is_refused(self):
        outside = Path(tempfile.mkdtemp()) / "setup.exe"
        outside.write_bytes(b"MZ")
        (self.root / "setup.exe").symlink_to(outside)
        with self.assertRaises(media.DiscError):
            media.find_setup(self.root)


class FakeUdisks:
    """Stands in for udisksctl and findmnt: records calls, mounts a real folder."""

    def __init__(self, image_path: Path, mountpoint: Path, options="ro,nosuid,nodev,relatime",
                 fstype="udf"):
        self.image_path, self.mountpoint = image_path, mountpoint
        self.options, self.fstype = options, fstype
        self.calls: list[str] = []
        self.mounted = False
        self.looped = False

    def udisks(self, args, pass_fds=()):
        self.calls.append(args[0])
        if args[0] == "loop-setup":
            self.looped = True
            fd_path = args[args.index("--file") + 1]
            assert fd_path.startswith("/proc/self/fd/") and pass_fds, "must pass the descriptor"
            return f"Mapped file {fd_path} as /dev/loop7.\n"
        if args[0] == "mount":
            self.mounted = True
            return f"Mounted /dev/loop7 at {self.mountpoint}\n"
        if args[0] == "unmount":
            self.mounted = False
            return ""
        if args[0] == "loop-delete":
            self.looped = False
            return ""
        raise AssertionError(args)

    def mount_of(self, device):
        if not self.mounted:
            return None
        return {"target": str(self.mountpoint), "fstype": self.fstype, "options": self.options}

    def backing(self, device):
        return os.fsencode(str(self.image_path)) if self.looped else None

    def __enter__(self):
        self._p = [mock.patch.object(media, "_udisks", self.udisks),
                   mock.patch.object(media, "_mount_of", self.mount_of),
                   mock.patch.object(media, "_backing_file", self.backing),
                   mock.patch.object(media, "_set_autoclear", lambda device: True),
                   mock.patch.object(media, "which", lambda tool: f"/x/{tool}")]
        for p in self._p:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self._p):
            p.stop()


class Attach(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.iso = image(self.dir / "disc.iso", [b"BEA01", b"NSR02"])
        self.mnt = self.dir / "mnt"
        self.mnt.mkdir()
        (self.mnt / "setup.exe").write_bytes(b"MZ")

    def test_attach_finds_setup_and_detaches(self):
        with FakeUdisks(self.iso, self.mnt) as fake:
            with media.AttachedDisc(media.probe(self.iso)) as disc:
                self.assertEqual(disc.setup, self.mnt / "setup.exe")
                self.assertTrue(fake.mounted)
            self.assertEqual(fake.calls, ["loop-setup", "mount", "unmount", "loop-delete"])
            self.assertFalse(fake.mounted or fake.looped)

    def test_detached_after_an_error_inside(self):
        with FakeUdisks(self.iso, self.mnt) as fake:
            with self.assertRaises(KeyboardInterrupt):
                with media.AttachedDisc(media.probe(self.iso)):
                    raise KeyboardInterrupt
            self.assertFalse(fake.mounted or fake.looped)

    def test_a_writable_mount_is_refused_and_undone(self):
        with FakeUdisks(self.iso, self.mnt, options="rw,relatime") as fake:
            with self.assertRaisesRegex(media.DiscError, "read-only"):
                media.AttachedDisc(media.probe(self.iso)).__enter__()
            self.assertFalse(fake.mounted or fake.looped)

    def test_no_setup_on_the_disc_is_refused_and_undone(self):
        (self.mnt / "setup.exe").unlink()
        with FakeUdisks(self.iso, self.mnt) as fake:
            with self.assertRaises(media.DiscError):
                media.AttachedDisc(media.probe(self.iso)).__enter__()
            self.assertFalse(fake.mounted or fake.looped)

    def test_a_changed_image_is_refused_before_attaching(self):
        disc = media.probe(self.iso)
        with open(self.iso, "ab") as f:
            f.write(b"more")
        with FakeUdisks(self.iso, self.mnt) as fake:
            with self.assertRaisesRegex(media.DiscError, "changed"):
                media.AttachedDisc(disc).__enter__()
            self.assertEqual(fake.calls, [])

    def test_a_loop_device_for_another_file_is_not_deleted(self):
        with FakeUdisks(self.iso, self.mnt) as fake:
            disc = media.AttachedDisc(media.probe(self.iso)).__enter__()
            fake.image_path = self.dir / "other.iso"  # the device now backs something else
            disc.detach()
            self.assertNotIn("loop-delete", fake.calls)

    def test_missing_tools_are_named(self):
        with mock.patch.object(media, "which", lambda tool: None):
            with self.assertRaisesRegex(media.DiscError, "udisksctl"):
                media.AttachedDisc(media.probe(self.iso)).__enter__()


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Cli(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        blocked = mock.patch("gitfurl.gamesfolder.blocked", return_value=None)
        self.blocked = blocked.start()
        self.addCleanup(blocked.stop)
        self.iso = image(self.dir / "disc.iso", [b"BEA01", b"NSR02"])
        self.mnt = self.dir / "mnt"
        self.mnt.mkdir()
        (self.mnt / "setup.exe").write_bytes(b"MZ" + bytes(100))

    def test_dry_run_uses_the_setup_on_the_disc_and_detaches(self):
        seen = []
        with FakeUdisks(self.iso, self.mnt) as fake, \
                mock.patch.object(cli, "_command", lambda args: seen.append(args.installer) or 0):
            code, out, _ = run_cli("install", str(self.iso), "--prefix", "p", "--dry-run",
                                   "--yes")
        self.assertEqual(code, 0)
        self.assertEqual(seen, [str(self.mnt / "setup.exe")])
        self.assertIn("attached read-only", out)
        self.assertIn("loop device removed", out)
        self.assertFalse(fake.mounted or fake.looped)

    def test_nothing_is_attached_without_approval(self):
        with FakeUdisks(self.iso, self.mnt) as fake, \
                mock.patch.object(cli.sys.stdin, "isatty", lambda: False):
            code, out, _ = run_cli("extract", str(self.iso), "--prefix", "p")
        self.assertEqual(code, 2)
        self.assertEqual(fake.calls, [])
        self.assertIn("--yes", out)

    def test_detached_when_the_command_fails(self):
        def boom(args):
            raise RuntimeError("inside")
        with FakeUdisks(self.iso, self.mnt) as fake, mock.patch.object(cli, "_command", boom):
            with self.assertRaises(RuntimeError):
                run_cli("install", str(self.iso), "--prefix", "p", "--yes")
        self.assertFalse(fake.mounted or fake.looped)

    def test_cleanup_on_a_disc_is_refused_before_attaching(self):
        for mode in ("installer", "folder"):
            with FakeUdisks(self.iso, self.mnt) as fake, \
                    mock.patch.object(cli, "_command", return_value=0) as command:
                code, _, err = run_cli("install", str(self.iso), "--prefix", "p",
                                       "--cleanup", mode, "--yes")
            self.assertEqual(code, 1)
            self.assertIn("Cleanup is off for a Setup on a disc: the disc is read-only and is "
                          "detached afterwards. Nothing was attached or run.", err)
            self.assertEqual(fake.calls, [])
            command.assert_not_called()
            self.assertTrue(self.iso.exists())

    def test_cleanup_of_a_setup_on_a_read_only_mount_is_refused(self):
        """The Setup itself on a read-only mount (a disc mounted some other way)."""
        setup = self.mnt / "setup.exe"
        for extra in (["--dry-run"], ["--yes"]):
            with mock.patch.object(cli, "on_read_only_mount", lambda path: True), \
                    mock.patch.object(cli, "_real_install") as real, \
                    mock.patch.object(cleanup.Path, "unlink") as unlink:
                code, _, err = run_cli("install", str(setup), "--prefix", "p",
                                       "--cleanup", "installer", *extra)
            self.assertEqual(code, 1)
            self.assertIn(cleanup.DISC_REFUSAL + ". Nothing was run.", err)
            real.assert_not_called()
            unlink.assert_not_called()
            self.assertTrue(setup.exists())

    def test_games_folder_stop_comes_before_attaching(self):
        self.blocked.return_value = "The games folder you chose cannot be used now."
        with FakeUdisks(self.iso, self.mnt) as fake, \
                mock.patch.object(cli, "_command", return_value=0) as command:
            code, _, err = run_cli("install", str(self.iso), "--prefix", "p", "--yes")
        self.assertEqual(code, 1)
        self.assertIn("games folder", err)
        self.assertEqual(fake.calls, [])
        command.assert_not_called()

    def test_detached_before_the_games_folder_for_this_run_is_cleared(self):
        from gitfurl import gamesfolder

        order = []
        folder = self.dir / "games"
        folder.mkdir()
        with FakeUdisks(self.iso, self.mnt) as fake:
            real_udisks = media._udisks

            def udisks(args, pass_fds=()):
                order.append(args[0])
                return real_udisks(args, pass_fds)

            with mock.patch.object(media, "_udisks", udisks), \
                    mock.patch.object(gamesfolder, "use_for_this_run"), \
                    mock.patch.object(gamesfolder, "clear_run",
                                      lambda: order.append("clear_run")), \
                    mock.patch.object(cli, "_command",
                                      lambda args: order.append("command") or 0):
                code, _, _ = run_cli("--games-folder", str(folder), "install", str(self.iso),
                                     "--prefix", "p", "--yes")
        self.assertEqual(code, 0)
        self.assertEqual(order, ["loop-setup", "mount", "command", "unmount", "loop-delete",
                                 "clear_run"])
        self.assertFalse(fake.mounted or fake.looped)

    def test_an_ordinary_installer_is_not_treated_as_a_disc(self):
        setup = self.mnt / "setup.exe"
        with mock.patch.object(cli, "_command", return_value=0) as command, \
                mock.patch.object(media, "_udisks") as udisks:
            code, _, _ = run_cli("install", str(setup), "--prefix", "p", "--dry-run")
        self.assertEqual(code, 0)
        command.assert_called_once()
        udisks.assert_not_called()


class CleanupOnDisc(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.setup = self.dir / "setup.exe"
        self.setup.write_bytes(b"MZ")

    def test_plan_refuses_on_a_read_only_mount(self):
        with mock.patch.object(cleanup.os, "statvfs",
                               lambda p: mock.Mock(f_flag=os.ST_RDONLY)):
            for mode in ("installer", "folder"):
                with self.assertRaisesRegex(ValueError, "^Cleanup is off for a Setup on a disc"):
                    cleanup.plan_cleanup(self.setup, mode)
            self.assertEqual(cleanup.plan_cleanup(self.setup, "none").files, [])

    def test_plan_is_unchanged_on_a_writable_folder(self):
        self.assertFalse(cleanup.on_read_only_mount(self.setup))
        self.assertEqual(cleanup.plan_cleanup(self.setup, "installer").files,
                         [self.setup.resolve()])


class Window(unittest.TestCase):
    def test_browse_attaches_and_detaches_under_xvfb(self):
        if shutil.which("xvfb-run") is None:
            self.skipTest("xvfb-run not available")
        try:
            import tkinter  # noqa: F401
        except ImportError:
            self.skipTest("tkinter not installed")
        base = Path(tempfile.mkdtemp())
        iso = image(base / "disc.iso", [b"BEA01", b"NSR02"])
        mnt = base / "mnt"
        mnt.mkdir()
        (mnt / "setup.exe").write_bytes(b"MZ" + bytes(100))
        other = base / "other" / "setup.exe"
        other.parent.mkdir()
        other.write_bytes(b"MZ" + bytes(100))
        env = {**os.environ, "PYTHONPATH": f"{HERE.parent / 'src'}:{HERE}",
               "HOME": str(base), "XDG_CONFIG_HOME": str(base / "c")}
        proc = subprocess.Popen(["xvfb-run", "-a", sys.executable, str(HERE / "gui_disc_driver.py"),
                                 str(iso), str(mnt), str(other)],
                                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, start_new_session=True)
        try:
            out, err = proc.communicate(timeout=90)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)  # its own process group only
            proc.communicate()
            self.fail("the window driver did not finish")
        self.assertEqual(proc.returncode, 0, out + err)
        self.assertIn("OK disc", out)


if __name__ == "__main__":
    unittest.main()
