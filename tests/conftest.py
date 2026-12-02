"""Keeps the suite away from the user's own settings and from a ClamAV on the host.

Settings: every test (and every program a test starts, which inherits this environment) reads
and writes its install defaults, view settings and other configuration under a temporary
XDG_CONFIG_HOME, and never in portable mode unless the test turns it on itself. A test that
sets its own XDG_CONFIG_HOME still wins.

ClamAV: the windows start with the scan on when a usable `clamscan` with a fresh database is
on PATH, so a test that opened a window on a machine with ClamAV installed would otherwise run
the real `clamscan --version`, or a real scan. Two guards, both on by default:

- in this process, a PATH lookup of `clamscan` or `clamconf` (`shutil.which`, which
  `scan.find_clamscan`, `scan.database_dir`, `doctor` and the booklet window's own lookup use)
  finds nothing;
- for child processes (the classic window's drivers under `xvfb-run`, CLI runs), a stand-in
  `clamscan` comes first on PATH. It prints nothing and exits 2, so the database check fails
  (the window's switch starts off) and a scan is an error; the real one is never run.

A test that puts its own fake `clamscan` on a temporary PATH opts out of the first guard with
`@pytest.mark.fake_clamscan` (or `pytestmark` in its module).
"""
import os
import shutil
import stat
import sys
import tempfile

import pytest

_saved: dict[str, str | None] = {}
_folder: str | None = None
BLOCKED = ("clamscan", "clamconf")


def pytest_configure(config):
    global _folder
    config.addinivalue_line(
        "markers",
        "fake_clamscan: the test uses its own fake clamscan on a temporary PATH, so the PATH "
        "lookup of clamscan and clamconf is not blocked for it")
    _folder = tempfile.mkdtemp(prefix="gitfurl-tests-config-")
    for key in ("XDG_CONFIG_HOME", "GITFURL_PORTABLE"):
        _saved[key] = os.environ.get(key)
    os.environ["XDG_CONFIG_HOME"] = _folder
    os.environ.pop("GITFURL_PORTABLE", None)


def pytest_unconfigure(config):
    for key, value in _saved.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    if _folder is not None:
        shutil.rmtree(_folder, ignore_errors=True)


@pytest.fixture(scope="session", autouse=True)
def stand_in_clamscan(tmp_path_factory):
    """A stand-in clamscan first on PATH for child processes; its calls go to calls.log."""
    folder = tmp_path_factory.mktemp("no-host-clamscan")
    stub = folder / "clamscan"
    stub.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$(dirname "$0")/calls.log"\nexit 2\n')
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    before = os.environ.get("PATH")
    os.environ["PATH"] = f"{folder}{os.pathsep}{before}" if before else str(folder)
    yield folder
    if before is None:
        os.environ.pop("PATH", None)
    else:
        os.environ["PATH"] = before


@pytest.fixture(autouse=True)
def no_clamscan_lookup(request, monkeypatch):
    """`shutil.which("clamscan")` (and clamconf) finds nothing, unless the test is marked
    fake_clamscan."""
    if request.node.get_closest_marker("fake_clamscan") is not None:
        return
    real = shutil.which

    def which(cmd, mode=os.F_OK | os.X_OK, path=None):
        if os.path.basename(os.fspath(cmd)) in BLOCKED:
            return None
        return real(cmd, mode, path)

    monkeypatch.setattr(shutil, "which", which)


@pytest.fixture(autouse=True)
def free_closed_qt_windows():
    """Frees the widgets of the Qt windows a test made and left hidden (closed or never shown).

    `close()` only hides a window. Without this every booklet window of the Qt suite (about
    330 widgets each) stays alive, and each later `setStyleSheet` (a module's
    `qw.application()`, a text size change in Settings, the self-test) re-polishes all of
    them: by the end of the suite one call took about 40 s.

    A main window keeps its shell (its signals and any worker thread's connection to it) and
    loses only its central widget, which holds nearly all of its widgets; deleting the whole
    window made PySide6 crash later. Other new hidden top-level widgets are deleted. Left
    alone: widgets that were there before the test, anything still shown, and a window with
    a run, task or environment check still going. Does nothing when PySide6 was not loaded."""
    qtwidgets = sys.modules.get("PySide6.QtWidgets")
    app = qtwidgets.QApplication.instance() if qtwidgets is not None else None
    before = {_qt_key(w) for w in app.topLevelWidgets()} if app is not None else set()
    yield
    qtwidgets = sys.modules.get("PySide6.QtWidgets")
    app = qtwidgets.QApplication.instance() if qtwidgets is not None else None
    if app is None:
        return
    import shiboken6

    app.processEvents()  # the windows' own zero-time timers and queued signals run first
    left = [w for w in app.topLevelWidgets()
            if _qt_key(w) not in before and not w.isVisible() and w.parent() is None
            and not _still_working(w)]
    for widget in left:
        if not shiboken6.isValid(widget):
            continue
        if isinstance(widget, qtwidgets.QMainWindow):
            central = widget.takeCentralWidget()
            if central is not None:
                shiboken6.delete(central)
        else:
            shiboken6.delete(widget)


def _qt_key(widget) -> int:
    """The C++ object's address: stable even when PySide6 hands out a new Python wrapper."""
    import shiboken6

    return shiboken6.getCppPointer(widget)[0]


def _still_working(widget) -> bool:
    """A booklet window with a run, a task or the environment check still going."""
    return any(getattr(widget, name, None) is not None
               for name in ("env_worker", "task", "run"))
