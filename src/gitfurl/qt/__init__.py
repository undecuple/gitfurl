"""The Qt Widgets window (PySide6), chosen with `gitfurl --qt` or GITFURL_UI=qt.

It is built next to the Tk window, which stays the default until this one does everything.
PySide6 is optional (the `qt` extra); gitfurl never installs it.
"""
from __future__ import annotations

import sys

MISSING = ("gitfurl: the Qt window needs PySide6, which is not installed (it is the optional "
           "'qt' extra); start gitfurl without --qt or GITFURL_UI=qt for the default window.")


def available() -> bool:
    try:
        import PySide6.QtWidgets  # noqa: F401
    except ImportError:
        return False
    return True


def main() -> int:
    if not available():
        print(MISSING, file=sys.stderr)
        return 2
    from gitfurl.qt.window import run

    return run()
