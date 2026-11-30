"""Explicitly saved, non-destructive defaults for the window's installation options."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

from gitfurl import prefsfile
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
    return clean(prefsfile.read_json(path, MAX_BYTES))


def save(prefs: InstallPrefs, path: Path | None = None) -> str | None:
    """Write only the allowlisted booleans; never follow a settings-file symlink."""
    path = path_for() if path is None else path
    try:
        prefsfile.write_json(path, asdict(prefs), prefix=".install-defaults-")
    except prefsfile.SymlinkRefused:
        return "Installation defaults were not saved: settings file is a symbolic link."
    except OSError as exc:
        return f"Installation defaults were not saved: {exc}"
    return None
