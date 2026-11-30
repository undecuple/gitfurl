"""The shared settings-file helper: safe reads, private atomic writes. Temporary folders only."""
import json
import os
import stat

import pytest

from gitfurl import prefsfile


def test_round_trip_is_private_and_leaves_no_temporary_file(tmp_path):
    path = tmp_path / "new" / "dir" / "settings.json"
    prefsfile.write_json(path, {"a": True, "b": "x"}, prefix=".settings-")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert prefsfile.read_json(path, 4096) == {"a": True, "b": "x"}
    assert sorted(p.name for p in path.parent.iterdir()) == ["settings.json"]


def test_overwrite_replaces_the_file(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"old": 1}')
    path.chmod(0o644)
    prefsfile.write_json(path, {"new": 2}, prefix=".settings-")
    assert json.loads(path.read_text()) == {"new": 2}
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_missing_damaged_large_or_special_files_read_as_none(tmp_path):
    path = tmp_path / "settings.json"
    assert prefsfile.read_json(path, 16) is None
    for contents in (b"{not json", b"\xff", b"x" * 17, b"[" * 16, "﻿{}".encode()):
        path.write_bytes(contents)
        assert prefsfile.read_json(path, 16) is None, contents
    path.write_bytes(b"[" * 10000 + b"]" * 10000)
    assert prefsfile.read_json(path, 20000) is None  # too deep: no RecursionError escapes
    path.unlink()
    os.mkfifo(path)
    assert prefsfile.read_json(path, 16) is None  # O_NONBLOCK: a FIFO does not hang the read
    path.unlink()
    path.mkdir()
    assert prefsfile.read_json(path, 16) is None


def test_symbolic_link_is_neither_read_nor_written(tmp_path):
    target = tmp_path / "target.json"
    target.write_text('{"a": 1}')
    link = tmp_path / "settings.json"
    link.symlink_to(target)
    assert prefsfile.read_json(link, 4096) is None
    with pytest.raises(prefsfile.SymlinkRefused):
        prefsfile.write_json(link, {"a": 2}, prefix=".settings-")
    assert target.read_text() == '{"a": 1}'
    assert link.is_symlink()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["settings.json", "target.json"]


def test_failed_write_keeps_the_old_file_and_removes_the_temporary_file(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"
    path.write_text('{"old": 1}')

    def broken_fsync(fd):
        raise OSError(5, "simulated write error")

    monkeypatch.setattr(prefsfile.os, "fsync", broken_fsync)
    with pytest.raises(OSError, match="simulated"):
        prefsfile.write_json(path, {"new": 2}, prefix=".settings-")
    assert path.read_text() == '{"old": 1}'
    assert sorted(p.name for p in tmp_path.iterdir()) == ["settings.json"]


def test_unserialisable_data_leaves_nothing_behind(tmp_path):
    path = tmp_path / "settings.json"
    with pytest.raises(TypeError):
        prefsfile.write_json(path, {"bad": object()}, prefix=".settings-")
    assert list(tmp_path.iterdir()) == []


def test_failed_rename_removes_the_temporary_file(tmp_path, monkeypatch):
    path = tmp_path / "settings.json"

    def broken_replace(src, dst):
        raise OSError(28, "simulated: no space")

    monkeypatch.setattr(prefsfile.os, "replace", broken_replace)
    with pytest.raises(OSError, match="no space"):
        prefsfile.write_json(path, {"a": 1}, prefix=".settings-")
    assert list(tmp_path.iterdir()) == []
