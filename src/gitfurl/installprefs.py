"""Explicitly saved, non-destructive defaults for the window's installation options, and the
games folder (`games_folder`, checked and written through gamesfolder.py)."""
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
    # Wine's audio drivers off for each Setup run (never for the installed program)
    mute_setup: bool = True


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


GAMES_FOLDER_KEY = "games_folder"
MAX_FOLDER_CHARS = 1024


def _clean_folder(raw) -> str | None:
    """The saved games folder (an absolute path string) or None; anything else is dropped."""
    value = raw.get(GAMES_FOLDER_KEY) if isinstance(raw, dict) else None
    if (isinstance(value, str) and value.startswith("/") and len(value) <= MAX_FOLDER_CHARS
            and "\0" not in value and "\n" not in value):
        return value
    return None


def load_games_folder(path: Path | None = None) -> str | None:
    """The games folder saved in Settings (gamesfolder.py checks it), or None."""
    path = path_for() if path is None else path
    return _clean_folder(prefsfile.read_json(path, MAX_BYTES))


def _write(path: Path, prefs: InstallPrefs, folder: str | None, what: str) -> str | None:
    data = asdict(prefs)
    if folder is not None:
        data[GAMES_FOLDER_KEY] = folder
    try:
        prefsfile.write_json(path, data, prefix=".install-defaults-")
    except prefsfile.SymlinkRefused:
        return f"{what} not saved: settings file is a symbolic link."
    except OSError as exc:
        return f"{what} not saved: {exc}"
    return None


def save(prefs: InstallPrefs, path: Path | None = None) -> str | None:
    """Write only the allowlisted booleans (and keep a saved games folder); never follow a
    settings-file symlink."""
    path = path_for() if path is None else path
    return _write(path, prefs, load_games_folder(path), "Installation defaults were")


def save_games_folder(folder: str | None, path: Path | None = None) -> str | None:
    """Save the games folder (None removes the key); the other defaults are kept."""
    path = path_for() if path is None else path
    return _write(path, load(path), folder, "The games folder was")
