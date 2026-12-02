"""The window's view settings: text size, motion, window size, language, which window
plain `gitfurl` opens and whether the booklet window tells you when a run ends.

They live in one small JSON file, $XDG_CONFIG_HOME/gitfurl/view.json (mode 0600), written only
when the user changes a view setting or closes the window with "Remember window size" on.
Nothing else is stored there, and a missing or damaged file gives the defaults.
"""
from __future__ import annotations

import os
import re
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from gitfurl import prefsfile
from gitfurl.i18n import LANGUAGES

TEXT_SIZES = {"smaller": 0.9, "normal": 1.0, "larger": 1.2}
_GEOMETRY = re.compile(r"^\d{2,5}x\d{2,5}$")  # size only: the desktop decides the place
MAX_BYTES = 4096
WINDOWS = ("classic", "booklet")
# Settings > Window, the same words in both windows
WINDOW_TITLE = "Window"
WINDOW_BOOKLET = "Booklet (Qt)"
WINDOW_CLASSIC = "Classic (deprecated)"
WINDOW_NOTE = ("Which window gitfurl opens at the next start. gitfurl --classic or --qt "
               "chooses for one start.")
# The classic (Tk) window is deprecated: said on stderr whenever it opens (gitfurl.app) and as
# a short note in the window itself (classic_notice). Removed only after the booklet window has
# been used on a real desktop.
CLASSIC_DEPRECATED = ("The classic window is deprecated and will be removed in a later release; "
                      "the booklet window is the default.")


def classic_notice() -> str:
    """The classic window's own one-line note: the same words as the line on stderr. No
    pointer to Settings > Window: it does not help on the fallback (Qt cannot start) or when
    --classic or GITFURL_UI=tk is given, since those win over the saved setting."""
    return CLASSIC_DEPRECATED


@dataclass(frozen=True)
class ViewPrefs:
    text_size: str = "normal"
    reduced_motion: bool = False
    remember_size: bool = False
    size: str = ""  # "WIDTHxHEIGHT" when remember_size is on and the window was closed once

    language: str = "en"
    window: str = "booklet"  # what plain `gitfurl` opens: "booklet" (Qt) or "classic" (Tk)
    notify_end: bool = True  # the booklet window tells you when a run ends while you are away

    @property
    def scale(self) -> float:
        return TEXT_SIZES[self.text_size]


def prefs_path(env=None) -> Path:
    """$XDG_CONFIG_HOME/gitfurl/view.json, or config/view.json in the portable folder."""
    from gitfurl import paths

    env = os.environ if env is None else env
    portable = paths.config_dir(env)
    if portable is not None:
        return portable / "view.json"
    base = env.get("XDG_CONFIG_HOME") or str(Path(env.get("HOME") or Path.home()) / ".config")
    return Path(base) / "gitfurl" / "view.json"


def clean(raw) -> ViewPrefs:
    """A ViewPrefs from whatever the file held; anything unknown or out of range is dropped
    (also keys older versions wrote, such as tutorial_seen and guided)."""
    if not isinstance(raw, dict):
        return ViewPrefs()
    p = ViewPrefs()
    if isinstance(raw.get("text_size"), str) and raw["text_size"] in TEXT_SIZES:
        p = replace(p, text_size=raw["text_size"])
    for key in ("reduced_motion", "remember_size", "notify_end"):
        if isinstance(raw.get(key), bool):
            p = replace(p, **{key: raw[key]})
    language = raw.get("language")
    if isinstance(language, str) and language in LANGUAGES:
        p = replace(p, language=language)
    if raw.get("window") in WINDOWS:
        p = replace(p, window=raw["window"])
    size = raw.get("size")
    if isinstance(size, str) and _GEOMETRY.match(size):
        p = replace(p, size=size)
    return p


def load(path: Path | None = None) -> ViewPrefs:
    path = prefs_path() if path is None else path
    return clean(prefsfile.read_json(path, MAX_BYTES))


def save(prefs: ViewPrefs, path: Path | None = None) -> str | None:
    """Write the file (0600, through a temporary file and a rename). Returns a problem, or None."""
    path = prefs_path() if path is None else path
    data = asdict(prefs)
    if not prefs.remember_size:
        data["size"] = ""
    try:
        prefsfile.write_json(path, data, prefix=".view-")
    except prefsfile.SymlinkRefused:
        return f"{path} is a symbolic link; the view settings were not saved"
    except OSError as exc:
        return f"the view settings were not saved: {exc}"
    return None
