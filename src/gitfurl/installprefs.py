"""Explicitly saved, non-destructive defaults for the window's installation options."""
from __future__ import annotations

import json
import os
import stat
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from gitfurl.viewprefs import MAX_BYTES, prefs_path


@dataclass(frozen=True)
class InstallPrefs:
    scan: bool = False
    detailed_log: bool = False
    show_changes: bool = False
    find_program: bool = False


def path_for(env=None) -> Path:
    return prefs_path(env).with_name("install-defaults.json")


def clean(raw) -> InstallPrefs:
    if not isinstance(raw, dict):
        return InstallPrefs()
    return InstallPrefs(**{key: raw[key] for key in asdict(InstallPrefs())
                           if isinstance(raw.get(key), bool)})


def load(path: Path | None = None) -> InstallPrefs:
    path = path_for() if path is None else path
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fh.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_BYTES:
                return InstallPrefs()
            data = fh.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                return InstallPrefs()
            return clean(json.loads(data))
    except (OSError, ValueError):
        return InstallPrefs()


def save(prefs: InstallPrefs, path: Path | None = None) -> str | None:
    """Write only the allowlisted booleans; never follow a settings-file symlink."""
    path = path_for() if path is None else path
    tmp = None
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.is_symlink():
            return "Installation defaults were not saved: settings file is a symbolic link."
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".install-defaults-", delete=False) as fh:
            tmp = Path(fh.name)
            json.dump(asdict(prefs), fh, indent=1)
        os.replace(tmp, path)
    except OSError as exc:
        return f"Installation defaults were not saved: {exc}"
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    return None
