"""The games folder (gitfurl.gamesfolder): the checks, the setting, prefixes_root(), the cleanup
and delete guards with a chosen folder, the Library note and the command line.

Synthetic only: HOME and the XDG folders point into a temporary folder; the mount table is a
written file and the free space a stub, so every file system type can be tried without one.
Nothing runs Wine.
"""

import io
import os
import pwd
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gitfurl import cli, gamesfolder, installprefs
from gitfurl.cleanup import plan_cleanup
from gitfurl.prefix_delete import DeleteRefused, perform_delete_prefix, plan_delete_prefix
from gitfurl.prefixes import default_prefixes_root, list_prefixes, prefixes_root

NONE = {"running": lambda _p: None, "using": lambda _p: None}
FREE = 50 * 1024 ** 3


def stub_statvfs(_path):
    return SimpleNamespace(f_bavail=FREE // 4096, f_frsize=4096)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(os.path.realpath(tmp.name))
        self.home = self.base / "home"
        self.home.mkdir()
        self.env = {"HOME": str(self.home), "XDG_DATA_HOME": str(self.home / ".local/share"),
                    "XDG_CONFIG_HOME": str(self.home / ".config"),
                    "XDG_STATE_HOME": str(self.home / ".local/state"),
                    "PATH": os.environ.get("PATH", "")}
        patcher = mock.patch.dict("os.environ", self.env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(gamesfolder.clear_run)
        self.games = self.base / "drive" / "games"
        self.games.mkdir(parents=True, mode=0o700)
        self.mountinfo = self.base / "mountinfo"
        self.mount("ext4")

    def mount(self, fstype, source="/dev/sdb1", point=None):
        point = str(self.base / "drive") if point is None else point
        self.mountinfo.write_text(
            "22 1 0:21 / / rw,relatime shared:1 - btrfs /dev/nvme0n1p2 rw\n"
            f"40 22 8:17 / {point.replace(' ', chr(92) + '040')} rw,relatime shared:9 - "
            f"{fstype} {source} rw\n")

    def check(self, path, **kw):
        kw.setdefault("mountinfo", self.mountinfo)
        kw.setdefault("statvfs", stub_statvfs)
        kw.setdefault("sysfs", self.base / "no-sysfs")
        return gamesfolder.check(path, self.env, **kw)


class FileSystemTests(Base):
    def test_linux_file_systems_pass_with_free_space(self):
        for fs in ("ext4", "btrfs", "xfs", "f2fs", "zfs"):
            with self.subTest(fs=fs):
                self.mount(fs)
                c = self.check(self.games)
                self.assertTrue(c.ok, c.problems)
                self.assertEqual(c.fstype, fs)
                self.assertEqual(c.free_bytes, FREE)
                self.assertIn("50.0 GB free", "\n".join(c.lines()))

    def test_windows_file_systems_are_refused_with_a_plain_reason(self):
        for fs, word in (("ntfs", "NTFS"), ("ntfs3", "NTFS"), ("fuseblk", "NTFS"),
                         ("vfat", "FAT"), ("msdos", "FAT"), ("exfat", "exFAT"),
                         ("fuse.ntfs-3g", "NTFS")):
            with self.subTest(fs=fs):
                self.mount(fs)
                c = self.check(self.games)
                self.assertFalse(c.ok)
                self.assertIn("Wine prefixes need Linux file permissions and links; this drive "
                              f"uses {word}", c.problems[0])

    def test_network_file_systems_are_a_warning(self):
        for fs in ("nfs", "nfs4", "cifs", "fuse.sshfs"):
            with self.subTest(fs=fs):
                self.mount(fs, source="server:/x")
                c = self.check(self.games)
                self.assertTrue(c.ok, c.problems)
                self.assertTrue(any("network file system" in n for n in c.notes), c.notes)

    def test_memory_file_system_is_a_warning(self):
        self.mount("tmpfs", source="tmpfs")
        c = self.check(self.games)
        self.assertTrue(c.ok)
        self.assertTrue(any("lost when the computer shuts down" in n for n in c.notes))

    def test_removable_drive_is_a_warning(self):
        sysfs = self.base / "sysfs"
        (sysfs / "sdb1").mkdir(parents=True)
        (sysfs / "sdb1" / "removable").write_text("1\n")
        c = self.check(self.games, sysfs=sysfs)
        self.assertTrue(c.ok)
        self.assertTrue(any("removable drive" in n for n in c.notes), c.notes)
        (sysfs / "sdb1" / "removable").write_text("0\n")
        self.assertFalse(any("removable" in n for n in self.check(self.games, sysfs=sysfs).notes))

    def test_longest_mount_point_wins_and_escapes_are_read(self):
        spaced = self.base / "my drive"
        (spaced / "g").mkdir(parents=True)
        self.mount("exfat", point=str(spaced))
        self.assertEqual(self.check(spaced / "g").fstype, "exfat")
        self.assertEqual(self.check(self.games).fstype, "btrfs")  # under "/" only

    def test_unreadable_mount_table_is_a_note(self):
        c = self.check(self.games, mountinfo=self.base / "missing")
        self.assertTrue(c.ok)
        self.assertIsNone(c.fstype)
        self.assertTrue(any("mount table" in n for n in c.notes))

    def test_low_free_space_is_a_note(self):
        c = self.check(self.games, statvfs=lambda _p: SimpleNamespace(f_bavail=10, f_frsize=4096))
        self.assertTrue(c.ok)
        self.assertTrue(any("only 40 KB is free" in n for n in c.notes), c.notes)


class RefusalTests(Base):
    def refused(self, path, words, **kw):
        c = self.check(path, **kw)
        self.assertFalse(c.ok, f"{path} was accepted")
        self.assertIn(words, " ".join(c.problems))
        return c

    def test_path_form(self):
        self.refused("games", "full path that starts with /")
        self.refused("", "no folder was given")
        self.refused("/" + "a" * 2000, "too long")
        self.refused(str(self.games) + "\nx", "line break")

    def test_top_home_and_folders_that_contain_home(self):
        self.refused("/", "top of the file system")
        self.refused("/home", "every user's home folder")
        self.refused(self.home, "your home folder")
        self.refused(self.base, "contains your home folder")

    def test_system_folders(self):
        for path in ("/usr/games", "/etc/x", "/nix/store/x", "/boot/g", "/proc/1", "/sys/x",
                     "/dev/shm/g", "/run/x", "/run/user/1000/g", "/var/lib/g"):
            with self.subTest(path=path):
                self.refused(path, "system folder")

    def test_run_media_is_allowed_on_a_drive_only(self):
        user = pwd.getpwuid(os.getuid()).pw_name
        media = Path("/run/media") / user
        self.assertIsNone(gamesfolder.location_problem(media / "Disk" / "games", self.env))
        self.assertIn("mount point itself", gamesfolder.location_problem(media / "Disk",
                                                                          self.env))
        self.assertIn("system folder", gamesfolder.location_problem(media, self.env))
        self.assertIn("system folder",
                      gamesfolder.location_problem(Path("/run/media/someoneelse/D/g"), self.env))

    def test_home_dot_folders_other_than_data(self):
        self.refused(self.home / ".config" / "games", "hidden folder of your home")
        self.refused(self.home / ".steam" / "games", "hidden folder of your home")
        self.refused(self.home / ".wine", "Wine's own prefix")
        (self.home / ".local/share").mkdir(parents=True)
        self.assertTrue(self.check(self.home / ".local/share/games").ok)

    def test_known_folders_equal_or_contained(self):
        self.refused(self.home / "Downloads", "your Downloads folder")
        self.refused(self.home / ".local/share", "your data folder")
        self.refused(self.home / ".local/share/gitfurl", "gitfurl's data folder")
        self.refused(self.home / ".local/state/gitfurl/logs", "gitfurl's log folder")
        self.refused(self.home / ".local", "contains your data folder")
        self.refused(self.home / ".local/share/gitfurl/prefixes/sub", "inside the default")

    def test_known_folders_outside_home(self):
        self.env["XDG_STATE_HOME"] = str(self.base / "state")
        self.refused(self.base / "state" / "gitfurl" / "logs" / "x", "inside gitfurl's")
        self.refused(self.base / "state", "your state folder")

    def test_the_default_folder_is_allowed(self):
        default_prefixes_root(self.env).mkdir(parents=True)
        c = self.check(default_prefixes_root(self.env))
        self.assertTrue(c.ok, c.problems)
        self.assertTrue(c.is_default)

    def test_final_link_is_refused(self):
        link = self.base / "drive" / "link"
        link.symlink_to(self.games)
        self.refused(link, "symbolic link")

    def test_parent_links_are_resolved_into_the_saved_path(self):
        (self.base / "alias").symlink_to(self.base / "drive")
        c = self.check(self.base / "alias" / "games")
        self.assertTrue(c.ok, c.problems)
        self.assertEqual(c.path, self.games)
        self.assertTrue(any("goes through a link" in n for n in c.notes))

    def test_a_link_that_leads_to_home_is_refused(self):
        (self.base / "h").symlink_to(self.base)
        self.refused(self.base / "h" / "home", "your home folder")

    def test_not_a_folder_and_missing_parent(self):
        f = self.base / "drive" / "file"
        f.write_text("x")
        self.refused(f, "is not a folder")
        self.refused(self.base / "nope" / "games", "choose a folder whose parent exists")

    def test_new_folder_is_fine_when_its_parent_is_writable(self):
        c = self.check(self.base / "drive" / "new")
        self.assertTrue(c.ok, c.problems)
        self.assertFalse(c.exists)
        self.assertFalse((self.base / "drive" / "new").exists())  # check() makes nothing
        self.refused(self.base / "drive" / "new", "does not exist", must_exist=True)

    def test_owned_by_someone_else(self):
        self.refused(self.games, "belongs to another user", uid=os.getuid() + 1)

    @unittest.skipIf(os.getuid() == 0, "root can write anywhere")
    def test_not_writable(self):
        os.chmod(self.games, 0o500)
        self.addCleanup(os.chmod, self.games, 0o700)
        self.refused(self.games, "you cannot write in")
        locked = self.base / "locked"
        locked.mkdir(mode=0o500)
        self.addCleanup(os.chmod, locked, 0o700)
        self.refused(locked / "new", "you cannot make a folder in")

    def test_a_folder_with_other_things_is_a_note(self):
        (self.games / "notes.txt").write_text("x")
        c = self.check(self.games)
        self.assertTrue(c.ok)
        self.assertTrue(any("not empty" in n for n in c.notes))


class SettingTests(Base):
    def test_prefs_round_trip_at_0600_keeps_the_other_defaults(self):
        path = installprefs.path_for(self.env)
        self.assertIsNone(installprefs.save(installprefs.InstallPrefs(scan=True), path))
        c, problem = gamesfolder.save(self.games, self.env, mountinfo=self.mountinfo)
        self.assertIsNone(problem)
        self.assertTrue(c.ok)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(installprefs.load_games_folder(path), str(self.games))
        self.assertTrue(installprefs.load(path).scan)  # kept
        # Saving the defaults keeps the games folder.
        self.assertIsNone(installprefs.save(installprefs.InstallPrefs(), path))
        self.assertEqual(installprefs.load_games_folder(path), str(self.games))
        self.assertEqual(gamesfolder.saved(self.env), self.games)
        _c, problem = gamesfolder.save(None, self.env)
        self.assertIsNone(problem)
        self.assertIsNone(installprefs.load_games_folder(path))
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    def test_bad_saved_values_are_ignored(self):
        path = installprefs.path_for(self.env)
        path.parent.mkdir(parents=True)
        for value in ("relative/x", 5, None, ["/x"], "/" + "a" * 2000):
            path.write_text('{"games_folder": %s}' % (
                '"%s"' % value if isinstance(value, str) else
                "null" if value is None else str(value).replace("'", '"')))
            self.assertIsNone(installprefs.load_games_folder(path), value)

    def test_save_makes_a_new_folder_0700_and_refuses_bad_ones(self):
        new = self.base / "drive" / "new"
        c, problem = gamesfolder.save(new, self.env, mountinfo=self.mountinfo)
        self.assertIsNone(problem)
        self.assertTrue(new.is_dir())
        self.assertEqual(stat.S_IMODE(os.stat(new).st_mode), 0o700)
        self.mount("ntfs3")
        _c, problem = gamesfolder.save(self.base / "drive" / "other", self.env,
                                       mountinfo=self.mountinfo)
        self.assertIn("was not saved", problem)
        self.assertIn("NTFS", problem)
        self.assertFalse((self.base / "drive" / "other").exists())
        self.assertEqual(gamesfolder.saved(self.env), new)  # the old setting is kept

    def test_saving_the_default_clears_the_setting(self):
        gamesfolder.save(self.games, self.env)
        _c, problem = gamesfolder.save(default_prefixes_root(self.env), self.env)
        self.assertIsNone(problem)
        self.assertIsNone(gamesfolder.saved(self.env))

    def test_prefixes_root_without_and_with_the_setting(self):
        default = self.home / ".local/share/gitfurl/prefixes"
        self.assertEqual(prefixes_root(self.env), default)
        self.assertEqual(prefixes_root(), default)
        gamesfolder.save(self.games, self.env)
        self.assertEqual(prefixes_root(self.env), self.games)
        self.assertEqual(prefixes_root(), self.games)
        where = gamesfolder.current(self.env)
        self.assertEqual((where.source, where.chosen), ("saved", True))

    def test_a_saved_folder_that_cannot_be_used_falls_back_with_a_reason(self):
        gamesfolder.save(self.games, self.env)
        self.games.rmdir()  # the drive is gone
        where = gamesfolder.current(self.env)
        self.assertEqual(where.root, default_prefixes_root(self.env))
        self.assertIn("does not exist", where.problem)
        line = gamesfolder.plan_lines(None, self.env)[0]
        self.assertIn("cannot be used now", line)
        self.assertIn(str(default_prefixes_root(self.env)), line)

    def test_a_hand_edited_unsafe_folder_is_not_used(self):
        installprefs.save_games_folder(str(self.home), installprefs.path_for(self.env))
        where = gamesfolder.current(self.env)
        self.assertEqual(where.root, default_prefixes_root(self.env))
        self.assertIn("your home folder", where.problem)

    def test_one_run_folder_wins_and_is_not_saved(self):
        gamesfolder.use_for_this_run(self.games)
        self.assertEqual(prefixes_root(self.env), self.games)
        self.assertEqual(gamesfolder.current(self.env).source, "run")
        self.assertIsNone(gamesfolder.saved(self.env))
        self.assertIn("chosen for this run", gamesfolder.plan_lines(self.games / "p",
                                                                     self.env)[0])
        gamesfolder.clear_run()
        self.assertEqual(prefixes_root(self.env), default_prefixes_root(self.env))
        with self.assertRaises(ValueError):
            gamesfolder.use_for_this_run(self.base / "missing")

    def test_plan_lines(self):
        self.assertEqual(gamesfolder.plan_lines(default_prefixes_root(self.env) / "p",
                                                self.env), [])
        gamesfolder.save(self.games, self.env)
        self.assertEqual(gamesfolder.plan_lines(self.games / "p", self.env),
                         [f"games folder: {self.games} (the games folder chosen in Settings)"])


class OldPrefixTests(Base):
    def test_library_note_counts_prefixes_left_in_the_default_folder(self):
        default = default_prefixes_root(self.env)
        for name in ("a", "b", "c"):
            (default / name).mkdir(parents=True)
        self.assertIsNone(gamesfolder.old_note(self.env))  # the default is in use
        gamesfolder.save(self.games, self.env)
        note = gamesfolder.old_note(self.env)
        self.assertTrue(note.startswith("3 games are still in the old folder "
                                        "~/.local/share/gitfurl/prefixes; gitfurl leaves them "
                                        "there."), note)
        self.assertEqual(list_prefixes(self.env), [])  # the Library lists the new folder
        (default / "b").rmdir()
        (default / "c").rmdir()
        self.assertTrue(gamesfolder.old_note(self.env).startswith("1 game is still"))
        self.assertTrue((default / "a").is_dir())  # nothing is moved or deleted


class GuardTests(Base):
    def make_prefix(self, root, name="game"):
        p = root / name
        (p / "drive_c" / "windows").mkdir(parents=True)
        (p / "system.reg").write_text("WINE REGISTRY Version 2\n")
        return p

    def test_delete_works_inside_the_chosen_folder_only(self):
        gamesfolder.save(self.games, self.env)
        inside = self.make_prefix(self.games)
        old = self.make_prefix(default_prefixes_root(self.env), "old")
        plan = plan_delete_prefix("game", **NONE, mountinfo=self.mountinfo)
        self.assertEqual(plan.path, inside)
        self.assertIn("games folder:", "\n".join(plan.describe()))
        res = perform_delete_prefix(plan, **NONE, mountinfo=self.mountinfo)
        self.assertTrue(res.folder_gone)
        self.assertFalse(inside.exists())
        self.assertTrue(self.games.is_dir())  # the games folder itself stays
        with self.assertRaises(DeleteRefused):  # it is not in the folder in use
            plan_delete_prefix("old", **NONE, mountinfo=self.mountinfo)
        self.assertTrue(old.is_dir())
        for bad in ("../game", "..", "a/b", ""):
            with self.assertRaises(DeleteRefused):
                plan_delete_prefix(bad, **NONE, mountinfo=self.mountinfo)

    def test_delete_refuses_a_root_that_holds_home(self):
        self.make_prefix(self.base, "home2")
        with mock.patch("gitfurl.prefix_delete.prefixes_root", return_value=self.base):
            with self.assertRaises(DeleteRefused) as cm:
                plan_delete_prefix("home2", **NONE, mountinfo=self.mountinfo)
        self.assertIn("contains your home folder", str(cm.exception))
        self.assertTrue((self.base / "home2").is_dir())

    def test_cleanup_protects_the_chosen_and_the_default_folder(self):
        gamesfolder.save(self.games, self.env)
        roots = gamesfolder.protected_roots(self.env)
        self.assertEqual(roots, [self.games, default_prefixes_root(self.env)])
        installer = self.base / "drive" / "setup.exe"
        installer.write_bytes(b"MZ")
        with self.assertRaises(ValueError) as cm:
            plan_cleanup(installer, "folder", roots)
        self.assertIn("which gitfurl needs", str(cm.exception))
        own = self.games / "dl"
        own.mkdir()
        (own / "setup.exe").write_bytes(b"MZ")
        plan = plan_cleanup(own / "setup.exe", "folder", roots)  # a folder inside is fine
        self.assertIn(own / "setup.exe", plan.files)


class CliTests(Base):
    def run_cli(self, *argv, tty=False):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err), \
                mock.patch.object(sys.stdin, "isatty", return_value=tty):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_settings_show_check_save_and_default(self):
        code, out, _ = self.run_cli("settings", "games-folder")
        self.assertEqual(code, 0)
        self.assertIn("(default", out)
        code, out, _ = self.run_cli("settings", "games-folder", str(self.games), "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("DRY RUN: nothing was saved.", out)
        self.assertIsNone(gamesfolder.saved())
        code, out, _ = self.run_cli("settings", "games-folder", str(self.games))
        self.assertEqual(code, 2)  # no terminal and no --yes: not approved
        self.assertIsNone(gamesfolder.saved())
        with mock.patch("builtins.input", return_value="no"):
            code, out, _ = self.run_cli("settings", "games-folder", str(self.games), tty=True)
        self.assertEqual(code, 2)
        self.assertIsNone(gamesfolder.saved())
        with mock.patch("builtins.input", return_value="yes"):
            code, out, _ = self.run_cli("settings", "games-folder", str(self.games), tty=True)
        self.assertEqual(code, 0, out)
        self.assertEqual(gamesfolder.saved(), self.games)
        self.assertIn("Existing prefixes are not moved", out)
        code, out, _ = self.run_cli("settings", "games-folder", "--default", "--yes")
        self.assertEqual(code, 0)
        self.assertIsNone(gamesfolder.saved())

    def test_settings_refuses_and_saves_nothing(self):
        code, out, _ = self.run_cli("settings", "games-folder", str(self.home), "--yes")
        self.assertEqual(code, 1)
        self.assertIn("Nothing was saved.", out)
        self.assertIsNone(gamesfolder.saved())
        code, _out, err = self.run_cli("settings", "games-folder", str(self.games), "--default")
        self.assertEqual(code, 1)
        self.assertIn("not both", err)

    def test_one_run_override_for_prefix_list(self):
        (self.games / "p1").mkdir()
        (default_prefixes_root(self.env) / "old1").mkdir(parents=True)
        code, out, _ = self.run_cli("--games-folder", str(self.games), "prefix", "list")
        self.assertEqual(code, 0)
        self.assertIn(f"prefix root: {self.games}", out)
        self.assertIn("p1", out)
        self.assertIn("1 game is still in the old folder", out)
        self.assertIsNone(gamesfolder.saved())  # not saved
        self.assertEqual(prefixes_root(), default_prefixes_root(self.env))  # one run only
        code, _out, err = self.run_cli("--games-folder", str(self.home), "prefix", "list")
        self.assertEqual(code, 1)
        self.assertIn("your home folder", err)

    def test_dry_run_plan_names_the_games_folder(self):
        installer = self.base / "setup.exe"
        installer.write_bytes(b"MZ" + b"\0" * 64)
        code, out, err = self.run_cli("--games-folder", str(self.games), "install",
                                      str(installer), "--dry-run", "--route", "wine",
                                      "--no-memory-limit")
        self.assertEqual(code, 0, err)
        self.assertIn(f"prefix:      {self.games}/default", out)
        self.assertIn(f"games folder: {self.games} (chosen for this run with --games-folder)",
                      out)

    def test_doctor_names_the_games_folder(self):
        from gitfurl.doctor import format_report, games_folder_report

        gamesfolder.save(self.games, self.env)
        (default_prefixes_root(self.env) / "old").mkdir(parents=True)
        text = games_folder_report()
        self.assertTrue(text.startswith(f"{self.games} (chosen in Settings"), text)
        self.assertIn("1 game is still in the old folder", text)
        tool = SimpleNamespace(name="wine", path=None, version=None, problem="not found")
        report = {"platform": "Linux", "games_folder": text,
                  **{k: tool for k in ("wine", "bwrap", "umu", "innoextract", "tkinter")}}
        self.assertIn(f"games folder: {text}", format_report(report))


class UnusableFolderTests(Base):
    """A saved folder that cannot be used now: runs stop, read-only views explain."""

    def setUp(self):
        super().setUp()
        gamesfolder.save(self.games, self.env)
        self.games.rmdir()  # the drive is not connected
        self.default = default_prefixes_root(self.env)

    def run_cli(self, *argv):
        return CliTests.run_cli(self, *argv)

    def test_the_message(self):
        self.assertEqual(
            gamesfolder.blocked(),
            f"The games folder you chose, {self.games}, cannot be used now: {self.games} does "
            "not exist (is its drive connected?). Connect the drive, or choose 'Use the "
            "default' in Settings, or pass --games-folder for this run.")

    def test_cli_runs_stop_even_with_yes_and_create_nothing(self):
        installer = self.base / "setup.exe"
        installer.write_bytes(b"MZ" + b"\0" * 64)
        for argv in (("install", str(installer), "--prefix", "p", "--yes", "--create-prefix",
                      "--route", "wine", "--no-memory-limit"),
                     ("install", str(installer), "--prefix", "p", "--yes", "--create-prefix"),
                     ("extract", str(installer), "--prefix", "p", "--yes"),
                     ("extract-inno", str(installer), "--prefix", "p", "--yes"),
                     ("prefix", "create", "p", "--yes"),
                     ("prefix", "delete", "p", "--yes")):
            with self.subTest(argv=argv[:2]):
                code, _out, err = self.run_cli(*argv)
                self.assertEqual(code, 1)
                self.assertIn("The games folder you chose", err)
                self.assertIn("Nothing was run.", err)
        self.assertFalse(self.default.exists())
        self.assertFalse(self.games.exists())

    def test_library_level_backstops(self):
        from gitfurl.prefixes import create_prefix
        from gitfurl.runner import build_plan, run_with_prefix

        ran = []
        with self.assertRaises(RuntimeError) as cm:
            create_prefix("p", "wine", run=lambda *a, **k: ran.append(a))
        self.assertIn("cannot be used now", str(cm.exception))
        installer = self.base / "setup.exe"
        installer.write_bytes(b"MZ" + b"\0" * 64)
        plan = build_plan(installer, "p")
        with self.assertRaises(RuntimeError):
            run_with_prefix(plan, "wine", True, run=lambda *a, **k: ran.append(a))
        self.assertEqual(ran, [])
        self.assertFalse(self.default.exists())

    def test_read_only_views_still_work_and_say_why(self):
        installer = self.base / "setup.exe"
        installer.write_bytes(b"MZ" + b"\0" * 64)
        code, out, err = self.run_cli("install", str(installer), "--dry-run", "--route", "wine",
                                      "--no-memory-limit")
        self.assertEqual(code, 0, err)
        self.assertIn("cannot be used now", out)
        code, out, _ = self.run_cli("prefix", "list")
        self.assertEqual(code, 0)
        self.assertIn("cannot be used now", out)
        code, out, _ = self.run_cli("settings", "games-folder")
        self.assertEqual(code, 0)
        self.assertIn("cannot be used now", out)

    def test_games_folder_option_is_the_way_out(self):
        other = self.base / "drive" / "other"
        prefix = other / "game"
        (prefix / "drive_c").mkdir(parents=True)
        (prefix / "system.reg").write_text("WINE REGISTRY Version 2\n")
        code, _out, err = self.run_cli("--games-folder", str(other), "prefix", "delete", "game",
                                       "--yes")
        self.assertEqual(code, 0, err)
        self.assertFalse(prefix.exists())
        self.assertTrue(other.is_dir())
        self.assertIsNotNone(gamesfolder.blocked())  # still blocked without the option

    def test_saving_the_default_is_the_way_out(self):
        gamesfolder.save(None, self.env)
        self.assertIsNone(gamesfolder.blocked())

    def test_cleanup_refuses_a_folder_that_holds_the_unusable_folder(self):
        roots = gamesfolder.protected_roots(self.env)
        self.assertIn(self.games, roots)
        installer = self.base / "drive" / "setup.exe"
        installer.write_bytes(b"MZ")
        with self.assertRaises(ValueError) as cm:
            plan_cleanup(installer, "folder", roots)
        self.assertIn(str(self.games), str(cm.exception))

    def test_saved_folder_is_protected_resolved_too(self):
        real = self.base / "real"
        real.mkdir()
        (self.base / "alias").symlink_to(real)
        installprefs.save_games_folder(str(self.base / "alias" / "g"),
                                       installprefs.path_for(self.env))
        roots = gamesfolder.protected_roots(self.env)
        self.assertIn(self.base / "alias" / "g", roots)
        self.assertIn(real / "g", roots)


class SymlinkedDataTests(Base):
    def test_default_through_a_linked_data_folder_is_the_default(self):
        real = self.base / "realdata"
        (real / "gitfurl" / "prefixes" / "old").mkdir(parents=True)
        link = self.home / "linkdata"
        link.symlink_to(real)
        self.env["XDG_DATA_HOME"] = str(link)
        os.environ["XDG_DATA_HOME"] = str(link)
        for path in (real / "gitfurl" / "prefixes", link / "gitfurl" / "prefixes"):
            with self.subTest(path=str(path)):
                c = self.check(path)
                self.assertTrue(c.ok, c.problems)
                self.assertTrue(c.is_default)
        _c, problem = gamesfolder.save(real / "gitfurl" / "prefixes", self.env)
        self.assertIsNone(problem)
        self.assertIsNone(gamesfolder.saved(self.env))  # saved as "no setting"
        self.assertEqual(gamesfolder.current(self.env).source, "default")
        gamesfolder.use_for_this_run(real / "gitfurl" / "prefixes")
        self.assertEqual(gamesfolder.old_prefixes(self.env), [])  # not a second folder
        self.assertIsNone(gamesfolder.old_note(self.env))


class WindowTests(unittest.TestCase):
    def test_settings_row_checks_then_saves_only_on_save(self):
        from tests.test_gui_polish import run_window

        r = run_window('''
            import os
            from pathlib import Path
            from unittest.mock import patch
            from gitfurl import gamesfolder, installprefs

            home = Path(os.environ["HOME"])
            games = home / "drive-games"
            ui["show"]("settings")
            b = ui["games_buttons"]
            result["save_off"] = b["Save"]._state
            with patch("tkinter.filedialog.askdirectory", return_value=str(home)):
                b["Choose..."]._activate()
            result["home_text"] = ui["games_check_var"].get()
            result["home_save"] = b["Save"]._state
            with patch("tkinter.filedialog.askdirectory", return_value=str(games)):
                b["Choose..."]._activate()
            result["check_text"] = ui["games_check_var"].get()
            result["before_save"] = installprefs.load_games_folder()
            result["made_before_save"] = games.exists()
            with patch("tkinter.messagebox.showinfo"):
                b["Save"]._activate()
            result["saved"] = installprefs.load_games_folder()
            result["mode"] = oct(os.stat(games).st_mode & 0o777)
            result["now"] = ui["games_now_var"].get()
            result["library_note"] = ui["games_note_var"].get()
            b["Use the default"]._activate()
            result["default_text"] = ui["games_check_var"].get()
            result["still"] = installprefs.load_games_folder()
            with patch("tkinter.messagebox.showinfo"):
                b["Save"]._activate()
            result["cleared"] = installprefs.load_games_folder()
            finish(root)
        ''', start="settings")
        self.assertEqual(r["save_off"], "disabled")
        self.assertIn("cannot be used", r["home_text"])
        self.assertEqual(r["home_save"], "disabled")
        self.assertIn("can hold games", r["check_text"])
        self.assertIn("free", r["check_text"])
        self.assertIsNone(r["before_save"])
        self.assertFalse(r["made_before_save"])
        self.assertTrue(r["saved"].endswith("/drive-games"))
        self.assertEqual(r["mode"], "0o700")
        self.assertIn("drive-games (chosen here)", r["now"])
        self.assertIn("2 games are still in the old folder", r["library_note"])
        self.assertIn("default folder", r["default_text"])
        self.assertTrue(r["still"].endswith("/drive-games"))  # not before Save
        self.assertIsNone(r["cleared"])

    def test_run_and_create_stop_when_the_chosen_folder_cannot_be_used(self):
        from tests.test_gui_polish import run_window

        r = run_window('''
            import os
            from pathlib import Path
            from unittest.mock import patch
            from gitfurl import gamesfolder

            home = Path(os.environ["HOME"])
            games = home / "usb-games"
            games.mkdir()
            gamesfolder.save(games)
            games.rmdir()  # the drive is not connected
            ui["refresh_list"]()
            result["note"] = ui["games_note_var"].get()
            ui["installer_var"].set(os.environ["TEST_INSTALLER"])
            ui["prefix_var"].set("newgame")
            shown = []
            with patch("tkinter.messagebox.showerror", lambda t, m, **k: shown.append(m)):
                ui["create_btn"]._activate()
                ui["run_clicked"]()
            result["shown"] = shown
            result["default"] = sorted(os.listdir(home / "d" / "gitfurl" / "prefixes"))
            result["games"] = games.exists()
            finish(root)
        ''', start="details")
        self.assertEqual(len(r["shown"]), 2, r["shown"])
        for message, nothing in zip(r["shown"], ("Nothing was changed.", "Nothing was run.")):
            self.assertIn("The games folder you chose", message)
            self.assertIn("cannot be used now", message)
            self.assertTrue(message.endswith(nothing), message)
        self.assertEqual(r["default"], ["alpha", "beta"])  # nothing created
        self.assertFalse(r["games"])
        self.assertIn("cannot be used now", r["note"])


if __name__ == "__main__":
    unittest.main()
