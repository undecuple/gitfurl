"""The plan's note for an installer on a network or remote FUSE mount: read from a faked
mount table only (gamesfolder.MOUNTINFO or the mountinfo argument). No mount is made, no
program is run and nothing connects anywhere."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from gitfurl import cli, gamesfolder, planview
from gitfurl.preflight import Preflight, measure, network_note

ROOT = "22 1 0:21 / / rw,relatime shared:1 - btrfs /dev/nvme0n1p2 rw\n"
LEAD = "This installer is on a network mount"
FOLDER_LEAD = "This installer's folder is on a network mount"

# file system type, source, the words the note uses
REMOTE = [
    ("fuse.sshfs", "otherpc:/srv/games", "sshfs"),
    ("sshfs", "otherpc:/srv/games", "sshfs"),
    ("fuse.rclone", "remote:games", "rclone"),
    ("nfs", "otherpc:/export", "NFS"),
    ("nfs4", "otherpc:/export", "NFS"),
    ("cifs", "//otherpc/games", "an SMB share"),
    ("smb3", "//otherpc/games", "an SMB share"),
    ("9p", "share", "a 9p share"),
    ("fuse.s3fs", "s3fs", "s3fs"),
    ("davfs", "https://otherpc/dav", "WebDAV"),
    ("fuse.davfs2", "https://otherpc/dav", "WebDAV"),
    ("fuse.curlftpfs", "ftp://otherpc/", "FTP (curlftpfs)"),
    ("fuse.glusterfs", "otherpc:/vol", "GlusterFS"),
]
LOCAL = [("ext4", "/dev/sdb1"), ("btrfs", "/dev/sdb1"), ("xfs", "/dev/sdb1"),
         ("tmpfs", "tmpfs"), ("fuse.bindfs", "/srv/x"), ("fuse.ntfs-3g", "/dev/sdc1"),
         ("overlay", "overlay")]


def mount_line(n, point, fstype, source):
    point = point.replace(" ", "\\040")
    return f"{n} 22 0:{n} / {point} rw,relatime shared:{n} - {fstype} {source} rw\n"


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(os.path.realpath(tmp.name))
        self.share = self.base / "remote games"
        self.share.mkdir()
        self.setup = self.share / "setup.exe"
        self.setup.write_bytes(b"MZ" + b"\0" * 4096)
        self.table = self.base / "mountinfo"
        self.mounts([])

    def mounts(self, rows):
        self.table.write_text(ROOT + "".join(mount_line(40 + i, str(p), t, s)
                                             for i, (p, t, s) in enumerate(rows)))


class KindTests(Base):
    def test_each_remote_type_gives_the_note_with_its_plain_name(self):
        for fstype, source, words in REMOTE:
            with self.subTest(fstype=fstype):
                self.mounts([(self.share, fstype, source)])
                self.assertEqual(gamesfolder.remote_mount(self.setup, self.table), words)
                note = network_note(self.setup, self.table)
                self.assertEqual(
                    note, f"{LEAD} ({words}). Reading it may be slow, and the run stops if the "
                    "connection drops; copying it to this PC first is faster.")

    def test_local_file_systems_give_no_note(self):
        for fstype, source in LOCAL:
            with self.subTest(fstype=fstype):
                self.mounts([(self.share, fstype, source)])
                self.assertIsNone(gamesfolder.remote_mount(self.setup, self.table))
                self.assertIsNone(network_note(self.setup, self.table))
        self.mounts([])  # only the btrfs root
        self.assertIsNone(network_note(self.setup, self.table))

    def test_an_unreadable_mount_table_gives_no_note(self):
        self.assertIsNone(network_note(self.setup, self.base / "missing"))

    def test_gvfs_remote_backends_and_local_ones(self):
        gvfs = self.base / "run" / "user" / "1000" / "gvfs"
        for folder, want in (("sftp:host=otherpc", "a GVfs mount"),
                             ("smb-share:server=otherpc,share=games", "a GVfs mount"),
                             ("dav:host=otherpc,ssl=false", "a GVfs mount"),
                             ("mtp:host=phone", None), ("archive:host=file", None)):
            with self.subTest(folder=folder):
                where = gvfs / folder / "games"
                where.mkdir(parents=True)
                setup = where / "setup.exe"
                setup.write_bytes(b"MZ")
                self.mounts([(gvfs, "fuse.gvfsd-fuse", "gvfsd-fuse")])
                self.assertEqual(gamesfolder.remote_mount(setup, self.table), want)
                self.assertEqual(network_note(setup, self.table) is not None, want is not None)

    def test_the_deepest_mount_wins(self):
        inner = self.share / "local disk"
        inner.mkdir()
        (inner / "setup.exe").write_bytes(b"MZ")
        # a local disk mounted inside the share: the installer there is local
        self.mounts([(self.share, "fuse.sshfs", "otherpc:/srv"), (inner, "ext4", "/dev/sdb1")])
        self.assertIsNone(network_note(inner / "setup.exe", self.table))
        self.assertIn("(sshfs)", network_note(self.setup, self.table))
        # the share inside a local disk, listed before or after it
        for rows in ([(self.base, "ext4", "/dev/sdb1"), (self.share, "cifs", "//pc/g")],
                     [(self.share, "cifs", "//pc/g"), (self.base, "ext4", "/dev/sdb1")]):
            with self.subTest(rows=rows):
                self.mounts(rows)
                self.assertIn("(an SMB share)", network_note(self.setup, self.table))
        # a mount point that only shares a prefix of the name does not count
        self.mounts([(Path(str(self.share) + "-other"), "nfs", "pc:/x")])
        self.assertIsNone(network_note(self.setup, self.table))

    def test_a_link_to_a_remote_file_and_a_link_in_a_remote_folder(self):
        local = self.base / "local"
        local.mkdir()
        self.mounts([(self.share, "nfs4", "pc:/export")])
        to_remote = local / "setup.exe"
        to_remote.symlink_to(self.setup)
        self.assertIn(f"{LEAD} (NFS)", network_note(to_remote, self.table))
        real = local / "real.exe"
        real.write_bytes(b"MZ")
        in_remote = self.share / "linked.exe"
        in_remote.symlink_to(real)
        self.assertTrue(network_note(in_remote, self.table).startswith(f"{FOLDER_LEAD} (NFS)"))


class PlanTests(Base):
    def test_the_preflight_shows_it_and_never_blocks(self):
        self.mounts([(self.share, "fuse.sshfs", "otherpc:/srv")])
        pf = measure(self.setup, self.base / "pfx", mountinfo=self.table)
        self.assertIn(f"{LEAD} (sshfs).", pf.describe())
        self.assertIn(f"{LEAD} (sshfs).", pf.warnings()[-1])
        self.mounts([(self.share, "ext4", "/dev/sdb1")])
        pf = measure(self.setup, self.base / "pfx", mountinfo=self.table)
        self.assertNotIn("network mount", pf.describe())
        bare = Preflight(10**12, self.base, 10, True, 8 * 10**9, 4)  # the old positional form
        self.assertNotIn("network mount", bare.describe())

    def test_both_windows_plan_text_carries_it(self):
        self.mounts([(self.share, "cifs", "//pc/g")])
        pf = measure(self.setup, self.base / "pfx", mountinfo=self.table).describe()
        text = "\n".join(["Unpack the files", "", "Checks before the run (read-only, advisory):",
                          pf])
        details = [s for s in planview.plan_sections(text) if s.kind == "details"][0]
        self.assertTrue(any(line.startswith(f"{LEAD} (an SMB share).")
                            for line in details.lines), details.lines)

    def test_the_cli_dry_run_shows_it(self):
        self.mounts([(self.share, "fuse.sshfs", "otherpc:/srv")])
        home = self.base / "home"
        env = {"HOME": str(home), "XDG_DATA_HOME": str(home / "d"),
               "XDG_STATE_HOME": str(home / "s"), "XDG_CONFIG_HOME": str(home / "c"),
               "PATH": os.environ.get("PATH", "")}
        out, err = io.StringIO(), io.StringIO()
        boom = AssertionError("no process may start")
        with mock.patch.dict("os.environ", env, clear=True), \
                mock.patch.object(gamesfolder, "MOUNTINFO", self.table), \
                mock.patch("subprocess.Popen", side_effect=boom), \
                mock.patch("subprocess.run", side_effect=boom), \
                redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["install", str(self.setup), "--prefix", "p1", "--dry-run",
                             "--route", "wine", "--no-memory-limit"])
        self.assertEqual(code, 0, err.getvalue())
        self.assertIn(f"  {LEAD} (sshfs). Reading it may be slow", out.getvalue())


if __name__ == "__main__":
    unittest.main()
