"""Entry point. The graphical interface is the default; the command line is opt-in."""

from __future__ import annotations

import os
import sys


def booklet_saved() -> bool:
    """The Qt window's Settings saved "open this window at start" (Use the classic window
    turned off). Reads only the small view settings file."""
    from gitfurl import viewprefs

    return viewprefs.load().window == "booklet"


def portable_stop(window: bool = False) -> int | None:
    """Portable mode (gitfurl.paths): when it is asked for but refused (a link, not a folder,
    another user's), say why and return 2, so nothing falls back to the home folder silently;
    when its drive cannot keep files private, say so once. None: go on."""
    from gitfurl import paths

    why = paths.refusal()
    if why is not None:
        print(f"gitfurl: {why}. Nothing was run.", file=sys.stderr)
        if window:
            try:  # also as a dialog, since a window start may have no terminal
                import tkinter
                from tkinter import messagebox

                tk_root = tkinter.Tk()
                tk_root.withdraw()
                messagebox.showerror("gitfurl", f"{why}.\n\nNothing was run.", parent=tk_root)
                tk_root.destroy()
            except Exception:  # noqa: BLE001 - no display or no Tk: the message above stays
                pass
        return 2
    paths.warn_once()
    return None


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not (argv and argv[0] in ("-h", "--help")):
        stop = portable_stop(window=not argv)
        if stop is not None:
            return stop
    if argv and argv[0] == "cli":
        from gitfurl.cli import main as cli_main

        return cli_main(argv[1:])
    if argv and argv[0] == "tui":
        from gitfurl.tui import main as tui_main

        return tui_main(argv[1:])
    if argv and argv[0] in ("-h", "--help"):
        print("usage: gitfurl            open the graphical app\n"
              "       gitfurl --qt       open the Qt window (preview; also GITFURL_UI=qt;\n"
              "                          GITFURL_UI=tk opens the classic one)\n"
              "       gitfurl cli ...    use the command line (gitfurl cli --help)\n"
              "       gitfurl tui FILE   preview a plan in the terminal")
        return 0
    if argv == ["--qt-selftest"]:  # the release build's check of the Qt window; not in --help
        from gitfurl.qt.selftest import main as qt_selftest

        return qt_selftest()
    if argv == ["--qt"] or (not argv and os.environ.get("GITFURL_UI") == "qt"):
        from gitfurl.qt import main as qt_main

        return qt_main()
    if not argv and os.environ.get("GITFURL_UI") != "tk" and booklet_saved():
        from gitfurl.qt import available, main as qt_main

        if available():
            return qt_main()
        print("gitfurl: the saved setting asks for the Qt window, but PySide6 is not "
              "installed; opening the classic window.", file=sys.stderr)
    if argv:
        print("gitfurl opens the graphical app. For the command line use: gitfurl cli "
              + " ".join(argv), file=sys.stderr)
        return 2
    from gitfurl.gui import main as gui_main

    return gui_main()
