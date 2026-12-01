"""A check of the Qt window for the release build (`gitfurl --qt-selftest`, not in --help).

It builds the booklet window on the platform Qt was given (the release build uses
QT_QPA_PLATFORM=offscreen), checks that the house pictures in gitfurl/art/ and the bundled
Open Sans load and that Qt's xcb platform plugin is there, then closes without saving
anything. It reads the saved settings as the window does and starts nothing; the exit status
is 0 when everything was found, 1 otherwise.
"""
from __future__ import annotations

import sys
from pathlib import Path


def problems_before_window() -> list[str]:
    """What is missing that the window would only show as an empty picture or another font."""
    from PySide6.QtCore import QLibraryInfo
    from PySide6.QtGui import QFontDatabase

    from gitfurl.qt import art

    found = []
    for stage in art.STAGES:
        for plain in (True, False):
            r = art.renderer(stage, plain)
            if r is None or not r.isValid():
                found.append(f"house picture {art.house_file(stage, plain).name} did not load")
    if "Open Sans" not in QFontDatabase.families():
        found.append("the bundled Open Sans did not load")
    plugins = Path(QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath)) / "platforms"
    if not any(plugins.glob("libqxcb*.so*")):
        found.append(f"Qt's xcb platform plugin is not in {plugins}")
    return found


def main() -> int:
    from gitfurl.qt import MISSING, available

    if not available():
        print(MISSING, file=sys.stderr)
        return 2
    from PySide6 import __version__ as pyside_version
    from PySide6.QtCore import qVersion
    from PySide6.QtGui import QGuiApplication

    from gitfurl.qt.window import BookletWindow, application

    app = application()  # loads the bundled fonts and the stylesheet
    problems = problems_before_window()
    win = BookletWindow()
    win.show()
    app.processEvents()
    if not win.isVisible():
        problems.append("the window did not show")
    win.hide()  # not close(): closing may save the window size
    win.deleteLater()
    app.processEvents()
    for p in problems:
        print(f"Qt window check: {p}", file=sys.stderr)
    if problems:
        return 1
    print(f"Qt window check: ok (PySide6 {pyside_version}, Qt {qVersion()}, platform "
          f"{QGuiApplication.platformName()})")
    return 0
