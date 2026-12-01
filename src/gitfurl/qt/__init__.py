"""The booklet window (Qt Widgets, PySide6): what plain `gitfurl` opens.

`gitfurl --classic` (or GITFURL_UI=tk, or Settings > Window) opens the classic Tk window instead;
gitfurl.app opens the classic one also when this one cannot load or start. The window uses only
the modules of PySide6's Essentials wheel (QtCore, QtGui, QtWidgets and QtSvg).
"""
from __future__ import annotations

import sys

MISSING = ("gitfurl: the booklet window needs PySide6 (the PySide6-Essentials package), which "
           "is not installed; gitfurl --classic opens the classic window.")
MODULES = ("PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtSvg")
# Qt's platform plugins that need a variable to find their screen (Wayland has a default)
DISPLAY_FOR = {"xcb": ("DISPLAY",)}


def load_problem() -> str | None:
    """Why the window's Qt modules cannot be imported (missing PySide6, a library it links
    or a C library too old for it), or None."""
    import importlib

    for name in MODULES:
        try:
            importlib.import_module(name)
        except ImportError as exc:  # also a shared library that is missing or too old
            if isinstance(exc, ModuleNotFoundError) and (exc.name or "").startswith("PySide6"):
                return "PySide6 is not installed"
            return f"{name}: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}"
        except OSError as exc:
            return f"{name}: {exc}"
    return None


def available() -> bool:
    return load_problem() is None


def start_problem(env) -> str | None:
    """A reason Qt could not open a window that is known before trying: no display for the
    platform it would use. Other failures reach main's on_start_failure."""
    platform = (env.get("QT_QPA_PLATFORM") or "").split(":")[0].split(";")[0]
    if platform:
        needs = DISPLAY_FOR.get(platform, ())
        if needs and not any(env.get(n) for n in needs):
            return f"QT_QPA_PLATFORM is {platform}, but {' or '.join(needs)} is not set"
        return None
    if not env.get("DISPLAY") and not env.get("WAYLAND_DISPLAY"):
        return "no display: DISPLAY and WAYLAND_DISPLAY are not set"
    return None


def main(on_start_failure=None) -> int:
    """Open the window. on_start_failure(message) is called (and must not return) when Qt
    reports a fatal error while the application is made, before the window exists."""
    if not available():
        print(MISSING, file=sys.stderr)
        return 2
    from gitfurl.qt.window import run

    return run(on_start_failure=on_start_failure)
