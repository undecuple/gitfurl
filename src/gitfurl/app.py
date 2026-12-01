"""Entry point. The graphical interface is the default; the command line is opt-in.

Which window plain `gitfurl` opens, first match wins:
  --classic | --qt          the classic (Tk) window | the booklet (Qt) window
  GITFURL_UI=tk | qt        the same, when no argument is given
  the saved setting         Settings > Window (view.json "window": "classic" or "booklet")
  otherwise                 the booklet window
When the booklet window was not asked for by name (the saved setting or the default) and Qt
cannot be loaded or cannot start, gitfurl prints one line saying why and opens the classic
window instead. --qt and GITFURL_UI=qt print that line and stop (status 2). Only Qt's own
loading and start are caught, before the booklet window exists; the classic window's errors
are its own, and it never goes back to Qt.
"""

from __future__ import annotations

import os
import sys

TK, QT = "tk", "qt"
FALLBACK = "gitfurl: the booklet window could not {why}; opening the classic window."


def saved_window() -> str:
    """The window saved in Settings > Window ("classic" or "booklet"; "booklet" when nothing
    was saved). Reads only the small view settings file."""
    from gitfurl import viewprefs

    return viewprefs.load().window


def choose(argv: list[str], env) -> tuple[str, bool]:
    """(TK or QT, whether it was asked for by name: an argument or GITFURL_UI)."""
    if argv == ["--classic"]:
        return TK, True
    if argv == ["--qt"]:
        return QT, True
    ui = env.get("GITFURL_UI", "")
    if ui in (TK, QT):
        return ui, True
    return (TK if saved_window() == "classic" else QT), False


def one_line(text: str) -> str:
    first = next((s.strip() for s in str(text).splitlines() if s.strip()), "")
    return first[:200] or "no reason given"


def open_classic() -> int:
    from gitfurl.gui import main as gui_main

    return gui_main()


def open_booklet(named: bool) -> int:
    """The booklet window, or (not named) the classic one when Qt cannot load or start."""
    from gitfurl import qt

    def give_up(why: str) -> int:
        if named:
            print(f"gitfurl: the booklet window could not {why}.", file=sys.stderr)
            return 2
        print(FALLBACK.format(why=why), file=sys.stderr)
        return open_classic()

    problem = qt.load_problem()
    if problem is not None:
        return give_up(f"load ({problem})")
    problem = qt.start_problem(os.environ)
    if problem is not None:
        return give_up(f"start ({problem})")

    def failed_to_start(message: str) -> None:
        """Called from Qt's fatal message while the application is made, before the window
        exists: Qt aborts the process when this returns, so this never returns."""
        code = give_up(f"start ({one_line(message)})")
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(code)

    return qt.main(on_start_failure=failed_to_start)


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
        print("usage: gitfurl             open the graphical app (the booklet window)\n"
              "       gitfurl --classic   open the classic window (also GITFURL_UI=tk;\n"
              "                           --qt or GITFURL_UI=qt ask for the booklet one)\n"
              "       gitfurl cli ...     use the command line (gitfurl cli --help)\n"
              "       gitfurl tui FILE    preview a plan in the terminal")
        return 0
    if argv == ["--qt-selftest"]:  # the release build's check of the Qt window; not in --help
        from gitfurl.qt.selftest import main as qt_selftest

        return qt_selftest()
    if argv and argv not in (["--classic"], ["--qt"]):
        print("gitfurl opens the graphical app. For the command line use: gitfurl cli "
              + " ".join(argv), file=sys.stderr)
        return 2
    window, named = choose(argv, os.environ)
    if window == TK:
        return open_classic()
    return open_booklet(named)
