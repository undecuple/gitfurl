"""Installation defaults are opt-in and restricted to an allowlist."""
import json
import os
import stat

from gitfurl import installprefs as prefs


def test_round_trip_and_reset(tmp_path):
    path = tmp_path / "config" / "install-defaults.json"
    assert prefs.load(path) == prefs.InstallPrefs()
    chosen = prefs.InstallPrefs(True, True, False, True)
    assert prefs.save(chosen, path) is None
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert prefs.load(path) == chosen
    assert prefs.save(prefs.InstallPrefs(), path) is None
    assert prefs.load(path) == prefs.InstallPrefs()


def test_only_boolean_allowlisted_values_are_loaded(tmp_path):
    path = tmp_path / "defaults.json"
    path.write_text(json.dumps({"scan": True, "detailed_log": "yes", "show_changes": 1,
                                "find_program": False, "accept_bad_index_crc": True,
                                "cleanup": "all", "installer": "/private/setup.exe"}))
    assert prefs.load(path) == prefs.InstallPrefs(scan=True)
    assert prefs.save(prefs.load(path), path) is None
    assert set(json.loads(path.read_text())) == {"scan", "scan_chosen", "detailed_log",
                                               "show_changes", "find_program",
                                               "mute_setup"}


def test_invalid_settings_are_ignored(tmp_path):
    path = tmp_path / "defaults.json"
    for contents in (b"[", b"\xff", b"x" * 4097, b"[]"):
        path.write_bytes(contents)
        assert prefs.load(path) == prefs.InstallPrefs()
    path.unlink()
    os.mkfifo(path)
    assert prefs.load(path) == prefs.InstallPrefs()


def test_symlink_is_neither_read_nor_overwritten(tmp_path):
    target = tmp_path / "target.json"
    target.write_text('{"scan": true}')
    link = tmp_path / "defaults.json"
    link.symlink_to(target)
    assert prefs.load(link) == prefs.InstallPrefs()
    assert "symbolic link" in prefs.save(prefs.InstallPrefs(), link)
    assert target.read_text() == '{"scan": true}'
