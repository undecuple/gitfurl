"""Disc images: probing, finding Setup, attach and detach with udisksctl faked."""

import io
import json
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


class FindSetupLinks(unittest.TestCase):
    """A link on the disc (a UDF or Rock Ridge symlink) must not lead to a file of this
    computer that would then run as the Setup on the disc."""

    def setUp(self):
        self.root = Path(tempfile.mkdtemp()) / "mnt"
        self.root.mkdir()
        self.outside = Path(tempfile.mkdtemp())
        (self.outside / "setup.exe").write_bytes(b"MZ")

    def test_a_linked_folder_named_by_autorun_is_refused(self):
        (self.root / "sub").symlink_to(self.outside, target_is_directory=True)
        (self.root / "autorun.inf").write_text("[autorun]\nopen=sub\\setup.exe\n")
        with self.assertRaisesRegex(media.DiscError, "link or leads outside the disc"):
            media.find_setup(self.root)

    def test_a_linked_file_named_by_autorun_is_refused(self):
        (self.root / "bin").mkdir()
        (self.root / "bin" / "launch.exe").symlink_to(self.outside / "setup.exe")
        (self.root / "autorun.inf").write_text("[autorun]\nopen=bin\\launch.exe\n")
        with self.assertRaisesRegex(media.DiscError, "link or leads outside the disc"):
            media.find_setup(self.root)

    def test_a_linked_setup_at_the_root_is_refused_with_the_reason(self):
        (self.root / "setup.exe").symlink_to(self.outside / "setup.exe")
        with self.assertRaisesRegex(media.DiscError, "link or leads outside the disc"):
            media.find_setup(self.root)

    def test_a_fifo_autorun_is_not_read(self):
        os.mkfifo(self.root / "autorun.inf")
        done = {}

        def look():
            try:
                media.find_setup(self.root)
            except media.DiscError as exc:
                done["error"] = str(exc)

        import threading
        t = threading.Thread(target=look, daemon=True)
        t.start()
        t.join(timeout=10)
        self.assertFalse(t.is_alive(), "reading a FIFO autorun.inf blocked")
        self.assertIn("no single Setup", done.get("error", ""))

    def test_a_linked_autorun_is_not_read(self):
        (self.root / "launch.exe").write_bytes(b"MZ")
        (self.outside / "autorun.inf").write_text("[autorun]\nopen=launch.exe\n")
        (self.root / "autorun.inf").symlink_to(self.outside / "autorun.inf")
        with self.assertRaisesRegex(media.DiscError, "no single Setup"):
            media.find_setup(self.root)
        self.assertIsNone(media._autorun_open(self.root / "autorun.inf"))

    def test_autorun_is_read_up_to_64_kib(self):
        (self.root / "launch.exe").write_bytes(b"MZ")
        (self.root / "autorun.inf").write_bytes(b";" * 70000 + b"\n[autorun]\nopen=launch.exe\n")
        self.assertIsNone(media._autorun_open(self.root / "autorun.inf"))
        (self.root / "autorun.inf").write_text("[autorun]\nopen=launch.exe\n")
        self.assertEqual(media.find_setup(self.root), self.root / "launch.exe")

    def test_a_name_that_walks_into_a_file_is_no_setup(self):
        (self.root / "setup.bin").write_bytes(b"MZ")
        (self.root / "autorun.inf").write_text("[autorun]\nopen=setup.bin\\x\n")
        with self.assertRaisesRegex(media.DiscError, "no single Setup"):
            media.find_setup(self.root)

    def test_an_unreadable_disc_is_a_disc_error(self):
        with mock.patch.object(media.Path, "iterdir",
                               side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaisesRegex(media.DiscError, "no single Setup.*could not be read"):
                media.find_setup(self.root)
        with mock.patch.object(media.Path, "iterdir", side_effect=OSError(5, "I/O error")):
            self.assertIsNone(media._resolve_inside(self.root, "sub\\setup.exe"))

    def test_a_folder_named_setup_is_refused(self):
        (self.root / "setup.exe").mkdir()
        with self.assertRaisesRegex(media.DiscError, "not a regular file"):
            media.find_setup(self.root)

    def test_a_mount_point_reached_through_a_link_still_works(self):
        via = Path(tempfile.mkdtemp()) / "via"
        via.symlink_to(self.root, target_is_directory=True)
        (self.root / "Setup.exe").write_bytes(b"MZ")
        self.assertEqual(media.find_setup(via), via / "Setup.exe")


class Commands(unittest.TestCase):
    """The argument lists that really run, with subprocess.run faked."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.iso = image(self.dir / "disc.iso", [b"BEA01", b"NSR02"])
        self.mnt = self.dir / "mnt"
        self.mnt.mkdir()
        (self.mnt / "setup.exe").write_bytes(b"MZ")
        self.runs = []
        self.mounted = False
        self.looped = False
        for p in (mock.patch.object(media, "which", lambda tool: f"/x/{tool}"),
                  mock.patch.object(media.subprocess, "run", self.fake_run),
                  mock.patch.object(media, "_loop_devices",
                                    lambda: ["/dev/loop12"] if self.looped else []),
                  mock.patch.object(media, "_backing_file", lambda d: os.fsencode(
                      str(self.iso)) if self.looped and d == "/dev/loop12" else None)):
            p.start()
            self.addCleanup(p.stop)

    def fake_run(self, argv, **kw):
        self.runs.append((argv, kw))
        out = ""
        if argv[0] == "/x/udisksctl" and argv[1] == "loop-setup":
            self.looped = True
            out = f"Mapped file {argv[argv.index('--file') + 1]} as /dev/loop12.\n"
        elif argv[0] == "/x/udisksctl" and argv[1] == "mount":
            self.mounted = True
        elif argv[0] == "/x/udisksctl" and argv[1] == "unmount":
            self.mounted = False
        elif argv[0] == "/x/udisksctl" and argv[1] == "loop-delete":
            self.looped = False
        elif argv[0] == "/x/findmnt":
            fss = [{"source": "/dev/loop0", "target": "/elsewhere", "fstype": "udf",
                    "options": "ro"}]
            if self.mounted:
                fss.append({"source": "/dev/loop12", "target": str(self.mnt), "fstype": "udf",
                            "options": "ro,nosuid,nodev,relatime"})
            out = json.dumps({"filesystems": fss})
        return subprocess.CompletedProcess(argv, 0, out, "")

    def test_every_argument_list_timeout_and_descriptor(self):
        with media.AttachedDisc(media.probe(self.iso)) as disc:
            self.assertEqual(disc.device, "/dev/loop12")
            self.assertEqual(disc.setup, self.mnt / "setup.exe")
        argvs = [argv for argv, _kw in self.runs]
        fd_arg = argvs[0][argvs[0].index("--file") + 1]
        self.assertRegex(fd_arg, r"^/proc/self/fd/\d+$")
        findmnt = ["/x/findmnt", "--json", "--list", "--output", "SOURCE,TARGET,FSTYPE,OPTIONS"]
        self.assertEqual(argvs, [
            ["/x/udisksctl", "loop-setup", "--read-only", "--no-partition-scan", "--file",
             fd_arg, "--no-user-interaction"],
            ["/x/udisksctl", "mount", "--block-device", "/dev/loop12", "--filesystem-type",
             "udf", "--options", "ro,nosuid,nodev", "--no-user-interaction"],
            findmnt,
            ["/x/busctl", "--system", "call", "org.freedesktop.UDisks2",
             "/org/freedesktop/UDisks2/block_devices/loop12", "org.freedesktop.UDisks2.Loop",
             "SetAutoclear", "ba{sv}", "true", "1", "auth.no_user_interaction", "b", "true"],
            findmnt,
            ["/x/udisksctl", "unmount", "--block-device", "/dev/loop12",
             "--no-user-interaction"],
            ["/x/udisksctl", "loop-delete", "--block-device", "/dev/loop12",
             "--no-user-interaction"],
        ])
        for argv, kw in self.runs:
            self.assertEqual(kw["timeout"], 60, argv)
            self.assertFalse(kw.get("shell"), argv)
            self.assertIs(kw["check"], False, argv)
        fd = int(fd_arg.rsplit("/", 1)[1])
        self.assertEqual(self.runs[0][1]["pass_fds"], (fd,))
        for argv, kw in self.runs[1:]:
            self.assertFalse(kw.get("pass_fds"), argv)
        for argv, kw in self.runs:
            if argv[0] == "/x/udisksctl":
                self.assertEqual(kw["env"]["LC_ALL"], "C")

    def test_loop_name_parse(self):
        for out, dev in (("Mapped file /proc/self/fd/5 as /dev/loop12.", "/dev/loop12"),
                         ("Mapped file /proc/self/fd/5 as /dev/loop3\n", "/dev/loop3")):
            self.assertEqual(media.LOOP_NAME.search(out.strip())[1], dev)
        for out in ("Mapped file x as /dev/sda.", "as /dev/loop1x", "", "/dev/loop7 mapped"):
            self.assertIsNone(media.LOOP_NAME.search(out.strip()), out)

    def test_findmnt_failure_is_an_error_not_unmounted(self):
        with mock.patch.object(media.subprocess, "run",
                               lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "")):
            with self.assertRaisesRegex(media.DiscError, "findmnt failed"):
                media._mount_of("/dev/loop12")

    def test_findmnt_several_mounts_and_bad_answers(self):
        two = json.dumps({"filesystems": [{"source": "/dev/loop12", "target": "/a"},
                                          {"source": "/dev/loop12", "target": "/b"}]})
        for out, pattern in ((two, "mounted 2 times"), ("not json", "could not be read"),
                             ('{"x": 1}', "could not be read")):
            with mock.patch.object(media.subprocess, "run",
                                   lambda argv, out=out, **kw: subprocess.CompletedProcess(
                                       argv, 0, out, "")):
                with self.assertRaisesRegex(media.DiscError, pattern):
                    media._mount_of("/dev/loop12")
        self.assertIsNone(media._mount_of("/dev/loop99"))  # listed mounts, not this one

    def test_findmnt_missing_or_null_fields_are_unreadable(self):
        good = {"source": "/dev/loop12", "target": "/m", "fstype": "udf", "options": "ro"}
        answers = [{"filesystems": [{**good, "target": None}]},
                   {"filesystems": [{k: v for k, v in good.items() if k != "fstype"}]},
                   {"filesystems": [{**good, "options": None}]},
                   {"filesystems": ["not a record"]},
                   {"filesystems": None}]
        for answer in answers:
            out = json.dumps(answer)
            with mock.patch.object(media.subprocess, "run",
                                   lambda argv, out=out, **kw: subprocess.CompletedProcess(
                                       argv, 0, out, "")):
                with self.assertRaisesRegex(media.DiscError, "could not be read", msg=out):
                    media._mount_of("/dev/loop12")

    def test_a_timeout_is_a_disc_error(self):
        def slow(argv, **kw):
            raise subprocess.TimeoutExpired(argv, kw["timeout"])
        with mock.patch.object(media.subprocess, "run", slow):
            with self.assertRaisesRegex(media.DiscError, "did not complete"):
                media._udisks(["unmount", "--block-device", "/dev/loop12"])
            with self.assertRaisesRegex(media.DiscError, "did not complete"):
                media._mount_of("/dev/loop12")

    def test_the_path_which_found_is_what_runs(self):
        with mock.patch.object(media, "which", lambda tool: None):
            with self.assertRaisesRegex(media.DiscError, "udisksctl is not on PATH"):
                media._udisks(["unmount"])
            self.assertFalse(media._set_autoclear("/dev/loop12"))
        self.assertEqual(self.runs, [])

    def test_control_characters_are_not_shown(self):
        self.assertEqual(media.plain("/run/media/u/A\x1b[31mB\nC\x9b"), "/run/media/u/A?[31mB?C?")


class FakeUdisks:
    """Stands in for udisksctl and findmnt: records calls, mounts a real folder. /dev/loop0
    and /dev/loop1 stand for discs someone else attached; gitfurl's device is /dev/loop7.
    `fail` maps a udisksctl command to how many times it fails next."""

    DEVICE = "/dev/loop7"
    OTHERS = {"/dev/loop0": b"/elsewhere/a.iso", "/dev/loop1": b"/elsewhere/b.iso"}

    def __init__(self, image_path: Path, mountpoint: Path, options="ro,nosuid,nodev,relatime",
                 fstype="udf"):
        self.image_path, self.mountpoint = image_path, mountpoint
        self.options, self.fstype = options, fstype
        self.calls: list[str] = []
        self.mounted = False
        self.looped = False
        self.fail: dict[str, int] = {}
        self.setup_output = None  # what loop-setup prints instead of the usual line
        self.setup_times_out = False  # loop-setup makes the device, then times out
        self.mounted_at = None  # a different mount point (someone moved it)
        self.findmnt_fails = False
        self.sysfs_fails = False

    def udisks(self, args, pass_fds=()):
        self.calls.append(args[0])
        if self.fail.get(args[0]):
            self.fail[args[0]] -= 1
            raise media.DiscError(f"udisksctl {args[0]} failed: target is busy")
        if args[0] == "loop-setup":
            self.looped = True
            fd_path = args[args.index("--file") + 1]
            assert fd_path.startswith("/proc/self/fd/") and pass_fds, "must pass the descriptor"
            if self.setup_times_out:
                raise media.DiscError("udisksctl loop-setup did not complete (timed out)")
            if self.setup_output is not None:
                return self.setup_output
            return f"Mapped file {fd_path} as {self.DEVICE}.\n"
        if args[0] == "mount":
            self.mounted = True
            return f"Mounted {self.DEVICE} at {self.mountpoint}\n"
        if args[0] == "unmount":
            assert args[-1] == self.DEVICE, args
            self.mounted = False
            return ""
        if args[0] == "loop-delete":
            assert args[-1] == self.DEVICE, args
            self.looped = False
            return ""
        raise AssertionError(args)

    def mount_of(self, device):
        if self.findmnt_fails:
            raise media.DiscError("findmnt failed (exit status 1)")
        if not self.mounted or device != self.DEVICE:
            return None
        return {"target": str(self.mounted_at or self.mountpoint), "fstype": self.fstype,
                "options": self.options}

    def backing(self, device):
        if device in self.OTHERS:
            return self.OTHERS[device]
        if device == self.DEVICE and self.looped:
            return os.fsencode(str(self.image_path))
        return None

    def loop_devices(self):
        if self.sysfs_fails:
            raise PermissionError(13, "Permission denied")
        return [*self.OTHERS, *([self.DEVICE] if self.looped else [])]

    def __enter__(self):
        self._p = [mock.patch.object(media, "_udisks", self.udisks),
                   mock.patch.object(media, "_mount_of", self.mount_of),
                   mock.patch.object(media, "_backing_file", self.backing),
                   mock.patch.object(media, "_loop_devices", self.loop_devices),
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
            with self.assertRaisesRegex(media.DiscError, "/dev/loop7 was left attached: it no "
                                        "longer shows this disc image.*'losetup -l /dev/loop7' "
                                        "or 'udisksctl info -b /dev/loop7'"):
                disc.detach()
            self.assertNotIn("loop-delete", fake.calls)
            self.assertIsNone(disc.device)  # not gitfurl's any more: nothing to try again
            disc.detach()

    def test_a_device_freed_by_autoclear_is_a_quiet_success(self):
        with FakeUdisks(self.iso, self.mnt) as fake:
            disc = media.AttachedDisc(media.probe(self.iso)).__enter__()
            real_unmount = fake.udisks

            def unmount_frees(args, pass_fds=()):
                out = real_unmount(args, pass_fds)
                if args[0] == "unmount":
                    fake.looped = False  # autoclear
                return out
            fake.udisks = unmount_frees
            with mock.patch.object(media, "_udisks", unmount_frees):
                disc.detach()
            self.assertEqual(fake.calls[-1], "unmount")
            self.assertIsNone(disc.device)

    def test_a_failed_unmount_keeps_the_device_and_a_second_detach_succeeds(self):
        with FakeUdisks(self.iso, self.mnt) as fake:
            disc = media.AttachedDisc(media.probe(self.iso)).__enter__()
            fake.fail["unmount"] = 1
            with self.assertRaises(media.DiscError) as cm:
                disc.detach()
            text = str(cm.exception)
            self.assertIn("target is busy", text)
            self.assertIn("'udisksctl unmount -b /dev/loop7', then "
                          "'udisksctl loop-delete -b /dev/loop7'", text)
            self.assertEqual(disc.device, "/dev/loop7")
            self.assertTrue(fake.mounted and fake.looped)
            disc.detach()
            self.assertIsNone(disc.device)
            self.assertFalse(fake.mounted or fake.looped)
            disc.detach()  # nothing left: a no-op
            self.assertEqual(fake.calls.count("unmount"), 2)

    def test_a_failed_loop_delete_keeps_the_device(self):
        with FakeUdisks(self.iso, self.mnt) as fake:
            disc = media.AttachedDisc(media.probe(self.iso)).__enter__()
            fake.fail["loop-delete"] = 1
            with self.assertRaisesRegex(media.DiscError, "loop-delete -b /dev/loop7"):
                disc.detach()
            self.assertEqual(disc.device, "/dev/loop7")
            disc.detach()
            self.assertFalse(fake.mounted or fake.looped)

    def test_mounted_elsewhere_is_left_alone_and_kept(self):
        with FakeUdisks(self.iso, self.mnt) as fake:
            disc = media.AttachedDisc(media.probe(self.iso)).__enter__()
            fake.mounted_at = self.dir / "other"
            with self.assertRaisesRegex(media.DiscError, "not where gitfurl mounted it.*"
                                        "udisksctl unmount -b /dev/loop7"):
                disc.detach()
            self.assertEqual(disc.device, "/dev/loop7")
            self.assertNotIn("unmount", fake.calls)
            self.assertNotIn("loop-delete", fake.calls)

    def test_a_findmnt_error_at_detach_keeps_the_device(self):
        with FakeUdisks(self.iso, self.mnt) as fake:
            disc = media.AttachedDisc(media.probe(self.iso)).__enter__()
            fake.findmnt_fails = True
            with self.assertRaisesRegex(media.DiscError, "findmnt failed.*loop-delete -b"):
                disc.detach()
            self.assertEqual(disc.device, "/dev/loop7")
            self.assertTrue(fake.mounted)
            fake.findmnt_fails = False
            disc.detach()
            self.assertFalse(fake.mounted or fake.looped)

    def test_unreadable_loop_setup_output_names_the_device_and_removes_nothing(self):
        with FakeUdisks(self.iso, self.mnt) as fake:
            fake.setup_output = "Something else entirely\n"
            with self.assertRaisesRegex(media.DiscError, "did not name the loop device.*"
                                        "'udisksctl unmount -b /dev/loop7', then "
                                        "'udisksctl loop-delete -b /dev/loop7'"):
                media.AttachedDisc(media.probe(self.iso)).__enter__()
            self.assertEqual(fake.calls, ["loop-setup"])  # never removed automatically
            self.assertTrue(fake.looped)

    def test_a_loop_setup_timeout_names_the_device_and_removes_nothing(self):
        with FakeUdisks(self.iso, self.mnt) as fake:
            fake.setup_times_out = True
            with self.assertRaisesRegex(media.DiscError, "did not complete.*"
                                        "loop-delete -b /dev/loop7"):
                media.AttachedDisc(media.probe(self.iso)).__enter__()
            self.assertEqual(fake.calls, ["loop-setup"])

    def test_a_device_someone_attached_before_is_not_named(self):
        with FakeUdisks(self.iso, self.mnt) as fake:
            fake.OTHERS = {**fake.OTHERS, "/dev/loop3": os.fsencode(str(self.iso))}
            fake.setup_output = "?\n"
            with self.assertRaises(media.DiscError) as cm:
                media.AttachedDisc(media.probe(self.iso)).__enter__()
            self.assertNotIn("loop3", str(cm.exception))
            self.assertIn("/dev/loop7", str(cm.exception))
            self.assertEqual(fake.calls, ["loop-setup"])

    def test_when_sysfs_cannot_be_read_nothing_is_adopted(self):
        with FakeUdisks(self.iso, self.mnt) as fake:
            fake.sysfs_fails = True
            fake.setup_output = "?\n"
            with self.assertRaisesRegex(media.DiscError, "cannot tell whether a loop device "
                                        "was left.*udisksctl loop-delete -b /dev/loopN"):
                media.AttachedDisc(media.probe(self.iso)).__enter__()
            self.assertEqual(fake.calls, ["loop-setup"])

    def test_a_failed_loop_setup_without_a_device_removes_nothing(self):
        with FakeUdisks(self.iso, self.mnt) as fake:
            fake.fail["loop-setup"] = 1
            fake.looped = False
            with self.assertRaisesRegex(media.DiscError, "loop-setup failed"):
                media.AttachedDisc(media.probe(self.iso)).__enter__()
            self.assertEqual(fake.calls, ["loop-setup"])  # loop0/loop1 are never touched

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

    def test_a_path_with_a_nul_byte_is_a_plain_error(self):
        with mock.patch.object(cli, "_command") as command:
            code, _, err = run_cli("install", "bad\x00.iso", "--prefix", "p", "--dry-run")
        self.assertEqual(code, 1)
        self.assertIn("the installer path cannot be used", err)
        command.assert_not_called()

    def test_a_disc_left_attached_is_named_with_the_commands(self):
        with FakeUdisks(self.iso, self.mnt) as fake, \
                mock.patch.object(cli, "_command", return_value=0):
            fake.fail["unmount"] = 1
            code, _, err = run_cli("install", str(self.iso), "--prefix", "p", "--dry-run",
                                   "--yes")
        self.assertEqual(code, 1)
        self.assertIn("'udisksctl unmount -b /dev/loop7', then "
                      "'udisksctl loop-delete -b /dev/loop7'", err)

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
