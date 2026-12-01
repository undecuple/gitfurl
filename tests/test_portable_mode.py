"""Portable mode (gitfurl.paths): a gitfurl-data folder beside the program, or GITFURL_PORTABLE.

Synthetic temp folders only; the mount table is a small fake file. Nothing runs Wine."""
from __future__ import annotations

import io
import os
from pathlib import Path

import pytest

from gitfurl import (app, cleanup, desktop, discdelete, doctor, gamesfolder, namelinks, paths,
                     prefix_delete, prefixes, report, runner, viewprefs)


def _mountinfo(tmp_path: Path, point: Path, fstype: str) -> Path:
    f = tmp_path / "mountinfo"
    f.write_text("22 1 0:20 / / rw,relatime shared:1 - btrfs /dev/sda2 rw\n"
                 f"40 22 8:17 / {point} rw,relatime shared:9 - {fstype} /dev/sdb1 rw\n")
    return f


@pytest.fixture
def portable(tmp_path, monkeypatch):
    """HOME in tmp, a gitfurl-data folder named by GITFURL_PORTABLE, the program folder None,
    and a fake mount table (btrfs everywhere)."""
    home = tmp_path / "home"
    home.mkdir()
    data = tmp_path / "stick" / "gitfurl-data"
    data.mkdir(parents=True, mode=0o700)
    for key in ("XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv(paths.ENV, str(data))
    monkeypatch.setattr(paths, "program_dir", lambda: None)
    monkeypatch.setattr(gamesfolder, "MOUNTINFO", _mountinfo(tmp_path, tmp_path / "none",
                                                             "btrfs"))
    gamesfolder.clear_run()
    return data


def _on(tmp_path, monkeypatch, data: Path, fstype: str) -> None:
    monkeypatch.setattr(gamesfolder, "MOUNTINFO", _mountinfo(tmp_path, data.parent, fstype))


# ---- the trigger -----------------------------------------------------------------------------

def test_off_without_the_variable_or_a_folder_beside_the_program(tmp_path, monkeypatch):
    monkeypatch.delenv(paths.ENV, raising=False)
    monkeypatch.setattr(paths, "program_dir", lambda: tmp_path)
    assert paths.portable_root() is None
    assert paths.info() is None and paths.plan_lines() == [] and doctor.portable_report() == []
    env = {"HOME": str(tmp_path)}
    assert prefixes.default_prefixes_root(env) == tmp_path / ".local/share/gitfurl/prefixes"
    assert runner.logs_root(env) == tmp_path / ".local/state/gitfurl/logs"


def test_a_gitfurl_data_folder_beside_the_program_turns_it_on(tmp_path, monkeypatch):
    monkeypatch.delenv(paths.ENV, raising=False)
    (tmp_path / "gitfurl-data").mkdir(mode=0o700)
    monkeypatch.setattr(paths, "program_dir", lambda: tmp_path)
    assert paths.portable_root() == tmp_path / "gitfurl-data"
    assert paths.info().how == "beside the program"


def test_program_dir_is_the_release_programs_folder(monkeypatch, tmp_path):
    import sys

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "gitfurl-x86_64"))
    assert paths.program_dir() == tmp_path
    monkeypatch.setattr(sys, "frozen", False)
    monkeypatch.setattr(sys, "argv", [str(tmp_path / "bin" / "gitfurl")])
    assert paths.program_dir() == tmp_path / "bin"
    monkeypatch.setattr(sys, "argv", ["/x/__main__.py"])
    assert paths.program_dir() is None


def test_every_location_moves_into_the_portable_folder(portable):
    assert prefixes.default_prefixes_root() == portable / "prefixes"
    assert prefixes.prefixes_root() == portable / "prefixes"
    assert runner.logs_root() == portable / "logs"
    assert namelinks.staging_root() == portable / "staging"
    assert viewprefs.prefs_path() == portable / "config" / "view.json"
    from gitfurl import installprefs

    assert installprefs.path_for() == portable / "config" / "install-defaults.json"
    assert viewprefs.save(viewprefs.ViewPrefs(text_size="larger")) is None
    assert (portable / "config" / "view.json").is_file()
    assert not (Path(os.environ["HOME"]) / ".config").exists()
    assert gamesfolder.current().root == portable / "prefixes"
    assert gamesfolder.check(portable / "prefixes").ok


@pytest.mark.parametrize("make", ["link", "file", "missing", "relative"])
def test_refused_folders(tmp_path, monkeypatch, make):
    monkeypatch.setattr(paths, "program_dir", lambda: None)
    target = tmp_path / "real"
    target.mkdir()
    p = tmp_path / "gitfurl-data"
    if make == "link":
        p.symlink_to(target)
    elif make == "file":
        p.write_text("")
    value = "gitfurl-data" if make == "relative" else str(p)
    monkeypatch.setenv(paths.ENV, value)
    with pytest.raises(paths.PortableRefused) as exc:
        paths.portable_root()
    word = {"link": "symbolic link", "file": "not a folder", "missing": "never makes",
            "relative": "full path"}[make]
    assert word in str(exc.value)
    with pytest.raises(paths.PortableRefused):
        runner.logs_root()  # no silent fall back to the home folder
    assert paths.refusal() == str(exc.value)


def test_a_link_beside_the_program_is_refused_too(tmp_path, monkeypatch):
    monkeypatch.delenv(paths.ENV, raising=False)
    (tmp_path / "real").mkdir()
    (tmp_path / "gitfurl-data").symlink_to(tmp_path / "real")
    monkeypatch.setattr(paths, "program_dir", lambda: tmp_path)
    assert "symbolic link" in paths.refusal()


def test_a_folder_of_another_user_is_refused(portable):
    with pytest.raises(paths.PortableRefused, match="another user"):
        paths.portable_root(uid=os.getuid() + 1)


def test_the_program_stops_with_a_plain_message_when_refused(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(paths, "program_dir", lambda: None)
    (tmp_path / "real").mkdir()
    (tmp_path / "gitfurl-data").symlink_to(tmp_path / "real")
    monkeypatch.setenv(paths.ENV, str(tmp_path / "gitfurl-data"))
    assert app.main(["cli", "doctor"]) == 2
    err = capsys.readouterr().err
    assert "symbolic link" in err and "Nothing was run" in err
    assert not (tmp_path / "home").exists() and list((tmp_path / "real").iterdir()) == []


# ---- the file system check ------------------------------------------------------------------

@pytest.mark.parametrize("fstype,label", [("vfat", "FAT"), ("exfat", "exFAT"),
                                          ("ntfs3", "NTFS"), ("fuseblk", "FUSE")])
def test_no_prefixes_on_fat_exfat_or_ntfs(portable, tmp_path, monkeypatch, fstype, label):
    _on(tmp_path, monkeypatch, portable, fstype)
    i = paths.info()
    assert i.fstype == fstype and i.no_links
    assert i.line() == f"portable: {portable} ({fstype})"
    problem = i.prefix_problem()
    assert "can't hold a Wine prefix: no links or permissions" in problem and label in problem
    assert "0600" in i.log_note()
    stop = gamesfolder.blocked()
    assert stop and "can't hold a Wine prefix" in stop
    c = gamesfolder.check(portable / "prefixes")
    assert not c.ok and any("can't hold a Wine prefix" in p for p in c.problems)
    # settings still work there
    assert viewprefs.save(viewprefs.ViewPrefs()) is None
    lines = doctor.format_report({"platform": "Linux", "portable": doctor.portable_report()})
    assert f"portable: {portable} ({fstype})" in lines and "0600" in lines


def test_a_games_folder_chosen_elsewhere_still_works_on_a_fat_stick(portable, tmp_path,
                                                                     monkeypatch):
    _on(tmp_path, monkeypatch, portable, "exfat")
    games = tmp_path / "games"
    games.mkdir(mode=0o700)
    _check, problem = gamesfolder.save(games)
    assert problem is None
    assert gamesfolder.current().root == games and gamesfolder.blocked() is None


def test_the_log_note_is_said_once(portable, tmp_path, monkeypatch):
    _on(tmp_path, monkeypatch, portable, "vfat")
    monkeypatch.setitem(paths._warned, "done", False)
    out = io.StringIO()
    assert paths.warn_once(out) and paths.warn_once(out)
    assert out.getvalue().count("0600") == 1


def test_a_linux_file_system_has_no_notes(portable):
    i = paths.info()
    assert i.fstype == "btrfs" and i.prefix_problem() is None and i.log_note() is None
    assert gamesfolder.blocked() is None


# ---- safety: protected roots, cleanup, deletes ----------------------------------------------

def test_protected_roots_cover_the_portable_folder_and_the_home_folders(portable):
    roots = gamesfolder.protected_roots()
    for p in (portable, *(portable / n for n in paths.SUBDIRS)):
        assert p in roots
    home = Path(os.environ["HOME"])
    assert home / ".local/share/gitfurl/prefixes" in roots
    assert home / ".local/state/gitfurl/logs" in roots


@pytest.mark.parametrize("where", ["", "logs", "config", "staging", "prefixes", "x/y"])
def test_no_cleanup_in_or_of_the_portable_folder(portable, where):
    folder = portable / where if where else portable
    folder.mkdir(parents=True, exist_ok=True)
    installer = folder / "setup.exe"
    installer.write_bytes(b"MZ")
    protect = [*gamesfolder.protected_roots(), runner.logs_root()]
    for mode in ("folder", "installer"):
        with pytest.raises(ValueError, match="refusing"):
            cleanup.plan_cleanup(installer, mode, protect)
    assert installer.exists()


def test_a_folder_holding_the_portable_folder_is_not_deleted(portable):
    installer = portable.parent / "setup.exe"
    installer.write_bytes(b"MZ")
    with pytest.raises(ValueError, match="contains"):
        cleanup.plan_cleanup(installer, "folder", gamesfolder.protected_roots())
    assert cleanup.plan_cleanup(installer, "installer", []).files == [installer.resolve()]


def test_cleanup_elsewhere_is_unchanged(portable, tmp_path):
    folder = tmp_path / "dl" / "game"
    folder.mkdir(parents=True)
    (folder / "setup.exe").write_bytes(b"MZ")
    plan = cleanup.plan_cleanup(folder / "setup.exe", "folder", gamesfolder.protected_roots())
    assert plan.files == [folder.resolve() / "setup.exe"]


@pytest.mark.parametrize("rel,word", [("games", "inside gitfurl's portable folder"),
                                      ("logs", "it is gitfurl's portable logs folder"),
                                      ("", "it is gitfurl's portable folder")])
def test_a_games_folder_inside_the_portable_folder_is_refused(portable, rel, word):
    p = portable / rel if rel else portable
    assert word in gamesfolder.location_problem(p)
    assert gamesfolder.location_problem(portable / "prefixes") is None  # the default
    assert "contains gitfurl's portable" in gamesfolder.location_problem(portable.parent)


def test_a_disc_image_in_the_portable_folder_is_protected(portable):
    roots = discdelete.protected()
    assert portable in roots and portable / "logs" in roots


def test_the_prefix_delete_stays_inside_the_prefixes_folder(portable):
    assert prefix_delete._target("game1", None) == portable / "prefixes" / "game1"
    with pytest.raises(prefix_delete.DeleteRefused):
        prefix_delete._target("../config", None)


# ---- menu entries, plans, doctor, the support report ----------------------------------------

def test_no_menu_entries_in_portable_mode(portable):
    with pytest.raises(desktop.DesktopRefused, match="no menu entries"):
        desktop.plan_desktop()
    assert desktop.plan_desktop(remove=True).remove  # taking an old one away still works


def test_plan_lines_say_where_prefixes_and_logs_go(portable, tmp_path, monkeypatch):
    lines = gamesfolder.plan_lines()
    assert f"portable mode: {portable} (btrfs)" in lines
    assert f"  prefixes go to: {portable / 'prefixes'}" in lines
    assert f"  logs go to: {portable / 'logs'}" in lines
    _on(tmp_path, monkeypatch, portable, "exfat")
    assert any("0600" in ln for ln in gamesfolder.plan_lines())


def test_doctor_line(portable):
    assert doctor.portable_report() == [f"portable: {portable} (btrfs)"]


def test_the_windows_words(portable):
    from gitfurl import planview

    assert planview.portable_footer() == f"portable: {portable} (btrfs)"
    assert "Portable mode is on" in planview.portable_settings_text()


def test_the_support_report_says_portable_mode_with_the_path_scrubbed(portable):
    logs = portable / "logs"
    logs.mkdir()
    log = logs / "game1-20261201-101010.log"
    log.write_text(f"--- prefix {portable / 'prefixes' / 'game1'}\n--- exit status 0\n")
    rep = report.build_report(log, machine={}, wine_version="wine-11.0", umu=False)
    assert "portable mode: on (<portable>, btrfs)" in rep.text
    assert str(portable) not in rep.text


def test_the_home_games_folder_can_still_be_chosen_in_portable_mode(portable):
    home_default = Path(os.environ["HOME"]) / ".local/share/gitfurl/prefixes"
    assert gamesfolder.location_problem(home_default) is None
    home_default.mkdir(parents=True, mode=0o700)
    _check, problem = gamesfolder.save(home_default)
    assert problem is None and gamesfolder.current().root == home_default


# ---- the folder's mode, its subfolders, and where the program is ----------------------------

@pytest.mark.parametrize("mode,ok", [(0o775, False), (0o777, False), (0o755, True),
                                     (0o700, True)])
def test_a_folder_others_can_write_in_is_refused(portable, mode, ok):
    portable.chmod(mode)
    if ok:
        assert paths.portable_root() == portable
    else:
        with pytest.raises(paths.PortableRefused, match="other users can write"):
            paths.portable_root()
    portable.chmod(0o755)


def test_the_program_stops_for_a_world_writable_folder(portable, capsys):
    portable.chmod(0o777)
    try:
        assert app.main(["cli", "doctor"]) == 2
    finally:
        portable.chmod(0o755)
    assert "other users can write" in capsys.readouterr().err


@pytest.mark.parametrize("name", paths.SUBDIRS)
def test_a_subfolder_that_is_a_link_is_refused(portable, tmp_path, name):
    (tmp_path / "elsewhere").mkdir()
    (portable / name).symlink_to(tmp_path / "elsewhere")
    with pytest.raises(paths.PortableRefused, match="symbolic link"):
        paths.portable_root()
    with pytest.raises(paths.PortableRefused):
        runner.logs_root()


@pytest.mark.parametrize("name", paths.SUBDIRS)
def test_a_world_writable_subfolder_is_refused(portable, name):
    sub = portable / name
    sub.mkdir()
    sub.chmod(0o777)
    with pytest.raises(paths.PortableRefused, match="other users can write"):
        paths.portable_root()
    sub.chmod(0o700)
    assert paths.portable_root() == portable


@pytest.mark.parametrize("name", paths.SUBDIRS)
def test_a_subfolder_of_another_user_is_refused(portable, monkeypatch, name):
    sub = portable / name
    sub.mkdir(mode=0o700)
    real_lstat = os.lstat

    def lstat(p, *a, **kw):
        st = real_lstat(p, *a, **kw)
        if Path(p) == sub:
            return os.stat_result((st.st_mode, st.st_ino, st.st_dev, st.st_nlink,
                                   st.st_uid + 1, st.st_gid, st.st_size, st.st_atime,
                                   st.st_mtime, st.st_ctime))
        return st

    monkeypatch.setattr(paths.os, "lstat", lstat)
    with pytest.raises(paths.PortableRefused, match="another user"):
        paths.portable_root()


@pytest.mark.parametrize("argv0", ["./gitfurl", "gitfurl", "bin/../gitfurl"])
def test_a_relative_program_name_does_not_use_the_current_folder(tmp_path, monkeypatch,
                                                                 argv0):
    import sys

    monkeypatch.delenv(paths.ENV, raising=False)
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(sys, "argv", [argv0])
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))  # no gitfurl on PATH
    monkeypatch.chdir(tmp_path)
    (tmp_path / "gitfurl-data").mkdir(mode=0o700)
    assert paths.program_dir() is None
    assert paths.portable_root() is None


def test_a_bare_program_name_on_path_uses_that_folder(tmp_path, monkeypatch):
    import sys

    bindir = tmp_path / "bin"
    bindir.mkdir()
    prog = bindir / "gitfurl"
    prog.write_text("#!/bin/sh\n")
    prog.chmod(0o755)
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    monkeypatch.setattr(sys, "argv", ["gitfurl"])
    monkeypatch.setenv("PATH", str(bindir))
    monkeypatch.chdir(tmp_path)
    assert paths.program_dir() == bindir
