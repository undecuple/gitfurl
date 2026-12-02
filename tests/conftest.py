"""Keeps the suite away from the user's own settings.

Every test (and every program a test starts, which inherits this environment) reads and writes
its install defaults, view settings and other configuration under a temporary
XDG_CONFIG_HOME, and never in portable mode unless the test turns it on itself. A test that
sets its own XDG_CONFIG_HOME still wins.
"""
import os
import shutil
import tempfile

_saved: dict[str, str | None] = {}
_folder: str | None = None


def pytest_configure(config):
    global _folder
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
