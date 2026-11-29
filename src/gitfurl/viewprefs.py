"""The window's view settings: text size, motion, window size and onboarding.

They live in one small JSON file, $XDG_CONFIG_HOME/gitfurl/view.json (mode 0600), written only
when the user changes a view setting or closes the window with "Remember window size" on.
Nothing else is stored there, and a missing or damaged file gives the defaults.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from gitfurl.i18n import LANGUAGES

TEXT_SIZES = {"smaller": 0.9, "normal": 1.0, "larger": 1.2}
_GEOMETRY = re.compile(r"^\d{2,5}x\d{2,5}$")  # size only: the desktop decides the place
MAX_BYTES = 4096


@dataclass(frozen=True)
class ViewPrefs:
    text_size: str = "normal"
    reduced_motion: bool = False
    remember_size: bool = False
    size: str = ""  # "WIDTHxHEIGHT" when remember_size is on and the window was closed once

    language: str = "en"
    tutorial_seen: bool = False
    guided: bool = False

    @property
    def scale(self) -> float:
        return TEXT_SIZES[self.text_size]


def prefs_path(env=None) -> Path:
    env = os.environ if env is None else env
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME") or Path.home()) / ".config")
    return Path(base) / "gitfurl" / "view.json"


def clean(raw) -> ViewPrefs:
    """A ViewPrefs from whatever the file held; anything unknown or out of range is dropped."""
    if not isinstance(raw, dict):
        return ViewPrefs()
    p = ViewPrefs()
    if isinstance(raw.get("text_size"), str) and raw["text_size"] in TEXT_SIZES:
        p = replace(p, text_size=raw["text_size"])
    for key in ("reduced_motion", "remember_size", "tutorial_seen", "guided"):
        if isinstance(raw.get(key), bool):
            p = replace(p, **{key: raw[key]})
    language = raw.get("language")
    if isinstance(language, str) and language in LANGUAGES:
        p = replace(p, language=language)
    size = raw.get("size")
    if isinstance(size, str) and _GEOMETRY.match(size):
        p = replace(p, size=size)
    return p


def load(path: Path | None = None) -> ViewPrefs:
    path = prefs_path() if path is None else path
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
            return ViewPrefs()
        return clean(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return ViewPrefs()


def save(prefs: ViewPrefs, path: Path | None = None) -> str | None:
    """Write the file (0600, through a temporary file and a rename). Returns a problem, or None."""
    path = prefs_path() if path is None else path
    data = asdict(prefs)
    if not prefs.remember_size:
        data["size"] = ""
    tmp = None
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if path.is_symlink():
            return f"{path} is a symbolic link; the view settings were not saved"
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".view-", delete=False) as fh:
            tmp = Path(fh.name)
            json.dump(data, fh, indent=1)
        os.replace(tmp, path)
    except OSError as exc:
        return f"the view settings were not saved: {exc}"
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    return None
