"""The suite never reaches a clamscan on the host (tests/conftest.py). A recording fake
`clamscan` with a fresh database is put at the end of the real PATH, where an installed ClamAV
would be; without the fake_clamscan opt-in, scan discovery finds nothing, both windows start
with the scan off, and the fake is never called."""

import json
import os
import shutil
import stat
import subprocess
import sys
import textwrap
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from gitfurl import planview, scan

SRC = str(Path(__file__).resolve().parent.parent / "src")


@pytest.fixture
def host_clamscan(tmp_path, monkeypatch):
    """A recording fake clamscan, with a database dated an hour ago, at the end of PATH."""
    folder = tmp_path / "host-bin"
    folder.mkdir()
    calls = tmp_path / "host-clamscan.calls"
    when = (datetime.now() - timedelta(hours=1)).strftime("%a %b %d %H:%M:%S %Y")
    fake = folder / "clamscan"
    fake.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{calls}"\n'
                    f'echo "ClamAV 1.4.3/27780/{when}"\n')
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{os.environ['PATH']}{os.pathsep}{folder}")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return fake, calls


def test_the_lookup_finds_no_clamscan(host_clamscan):
    fake, calls = host_clamscan
    assert os.access(fake, os.X_OK)
    assert scan.find_clamscan() is None
    assert shutil.which("clamscan") is None
    start = planview.scan_start_state(None, scan.find_clamscan())
    assert (start.on, start.available) == (False, False)
    assert not calls.exists()


def test_the_booklet_window_starts_with_the_scan_off(host_clamscan, monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    try:
        from gitfurl.qt import window as qw
    except ImportError as exc:  # PySide6 is optional
        pytest.skip(f"PySide6 is not installed: {exc}")

    _fake, calls = host_clamscan
    qw.application()
    win = qw.BookletWindow()  # the window's own PATH lookup
    try:
        assert not win.opts.scan
        assert not win.scan_start.available
        assert not win.scan_check.isChecked()
    finally:
        win.close()
    assert not calls.exists()


def test_the_classic_window_starts_with_the_scan_off(host_clamscan, tmp_path):
    """A child process: conftest's stand-in clamscan comes first on PATH, so the fake (and a
    real ClamAV) is never reached."""
    if shutil.which("xvfb-run") is None:
        pytest.skip("xvfb-run not available")
    pytest.importorskip("tkinter")
    _fake, calls = host_clamscan
    code = textwrap.dedent('''
        import json, sys
        from gitfurl.gui import main

        def drive(root, ui):
            for _ in range(30):
                root.update()
            print("RESULT " + json.dumps({"value": ui["scan_var"].get(),
                                          "reason": ui["scan_reason"]["text"]}))
            root.destroy()

        sys.exit(main(start="details", driver=drive))
    ''')
    env = {**os.environ, "PYTHONPATH": SRC}
    proc = subprocess.run(["xvfb-run", "-a", sys.executable, "-c", code], env=env,
                          capture_output=True, text=True, check=False, timeout=120)
    assert proc.returncode == 0, proc.stderr[-1500:]
    result = json.loads([ln for ln in proc.stdout.splitlines() if ln.startswith("RESULT ")][-1][7:])
    assert result["value"] is False
    assert not calls.exists()
