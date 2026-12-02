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
are its own, and it never goes back to Qt. A fatal Qt message while Qt starts arrives inside
Qt's message handler: there gitfurl replaces the process (os.execve) with a fresh
`gitfurl --classic` and GITFURL_UI=tk, so no Tk runs beside a half-made Qt.
The classic window is deprecated: every way of opening it (the argument, GITFURL_UI, the saved
setting, the fallback and the restart) prints one more line on stderr (deprecated_line(), after
any fallback line and before the window opens), and the window shows a short note of its own
(viewprefs.classic_notice).
"""

from __future__ import annotations

import os
import sys

TK, QT = "tk", "qt"
FALLBACK = "gitfurl: the booklet window could not {why}; opening the classic window."


def deprecated_line() -> str:
    """The line on stderr each time the classic window opens."""
    from gitfurl import viewprefs

    text = viewprefs.CLASSIC_DEPRECATED
    return f"gitfurl: {text[0].lower()}{text[1:]}"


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
    """The classic window, after its deprecation line on stderr."""
    print(deprecated_line(), file=sys.stderr)
    from gitfurl.gui import main as gui_main

    return gui_main()


def say_now(line: str) -> None:
    """One line on stderr, written straight to its file descriptor (os.write), for the
    paths that end in os.execve or os._exit: no Python buffer to lose. A stderr with no
    descriptor (a test's StringIO) gets a plain print."""
    sys.stdout.flush()
    try:
        sys.stderr.flush()
        fd = sys.stderr.fileno()
    except (AttributeError, OSError, ValueError):  # io.UnsupportedOperation is an OSError
        print(line, file=sys.stderr)
        return
    data = (line + "\n").encode("utf-8", "replace")
    while data:
        data = data[os.write(fd, data):]


def classic_argv() -> list[str]:
    """This program again, for the classic window: the release program itself, or this
    Python running the gitfurl package (never a PATH lookup, never argv[0]). -P keeps the
    current folder off sys.path, so a gitfurl/ folder there is not imported instead
    (Python 3.11+). The original arguments are dropped: the window path takes none apart
    from --qt or --classic (main refuses anything else), and --classic replaces them."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--classic"]
    return [sys.executable, "-P", "-m", "gitfurl", "--classic"]


def portable_env() -> dict[str, str]:
    """GITFURL_PORTABLE=<the portable folder> when portable mode is on, else nothing. The
    restarted process must find the same folder: from source, a `gitfurl-data` beside the
    `gitfurl` command is found through argv[0], which `python -m gitfurl` does not have, so
    without this the restart would quietly use the home folder. Raises PortableRefused
    when the folder became unusable after portable_stop checked it."""
    from gitfurl import paths

    root = paths.portable_root()
    return {} if root is None else {paths.ENV: str(root)}


def restart_env() -> dict[str, str]:
    """The restarted process's environment: this one, plus GITFURL_UI=tk, GITFURL_PORTABLE
    when portable mode is on (portable_env), and from source PYTHONPATH starting with the
    folder that holds this gitfurl package. -P keeps the current folder off sys.path, so a
    checkout started as `python -m gitfurl` from that folder (as the desktop entry does)
    would otherwise not find gitfurl; the folder named is the one this process imported
    gitfurl from, not the current folder. Raises PortableRefused (portable_env)."""
    env = {**os.environ, "GITFURL_UI": TK, **portable_env()}
    if not getattr(sys, "frozen", False):
        from pathlib import Path

        import gitfurl

        home = str(Path(gitfurl.__file__).resolve().parent.parent)
        rest = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = home + (os.pathsep + rest if rest else "")
    return env


def restart_classic() -> None:
    """Replace this process (Qt failed while starting, inside its message handler) with a
    fresh one that opens the classic window. GITFURL_UI=tk as well as --classic, so it can
    never come back here, and GITFURL_PORTABLE when portable mode is on (portable_env), so
    it keeps the same folder. Never returns."""
    argv = classic_argv()
    from gitfurl.paths import PortableRefused

    try:
        env = restart_env()
    except PortableRefused as exc:  # never restart into the home folder instead
        say_now(f"gitfurl: {exc}. Nothing was run.")
        os._exit(2)
    try:
        os.execve(argv[0], argv, env)
    except OSError as exc:
        say_now(f"gitfurl: could not start the classic window ({exc}).")
    os._exit(1)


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
        if library := qt.missing_library(problem):
            problem = f"{problem}; install {qt.library_hint(library)}"
        return give_up(f"load ({problem})")
    problem = qt.start_problem(os.environ)
    if problem is not None:
        return give_up(f"start ({problem})")

    def failed_to_start(message: str) -> None:
        """Called from Qt's fatal message while the application is made, before the window
        exists: Qt aborts the process when this returns, so this never returns. No Tk runs
        here: the classic window starts in a fresh process (restart_classic)."""
        why = f"start ({one_line(message)})"
        if named:
            say_now(f"gitfurl: the booklet window could not {why}.")
            os._exit(2)
        say_now(FALLBACK.format(why=why))
        restart_classic()

    return qt.main(on_start_failure=failed_to_start)


def refusal_dialog(text: str) -> None:
    """A refusal as a dialog: Qt's (a QMessageBox with no main window) when Qt can load and has
    a display, else Tk's, else none (the line on stderr stays)."""
    from gitfurl import qt

    if qt.load_problem() is None and qt.start_problem(os.environ) is None:
        try:
            qt.show_error("gitfurl", text)
            return
        except Exception:  # noqa: BLE001 - the Tk dialog below, or the line on stderr
            pass
    try:
        import tkinter
        from tkinter import messagebox

        tk_root = tkinter.Tk()
        tk_root.withdraw()
        messagebox.showerror("gitfurl", text, parent=tk_root)
        tk_root.destroy()
    except Exception:  # noqa: BLE001 - no display or no Tk: the message on stderr stays
        pass


def portable_stop(window: bool = False) -> int | None:
    """Portable mode (gitfurl.paths): when it is asked for but refused (a link, not a folder,
    another user's), say why and return 2, so nothing falls back to the home folder silently;
    when its drive cannot keep files private, say so once. None: go on."""
    from gitfurl import paths

    why = paths.refusal()
    if why is not None:
        print(f"gitfurl: {why}. Nothing was run.", file=sys.stderr)
        if window:  # also as a dialog, since a window start may have no terminal
            refusal_dialog(f"{why}.\n\nNothing was run.")
        return 2
    paths.warn_once()
    return None


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not (argv and argv[0] in ("-h", "--help")):
        stop = portable_stop(window=argv in ([], ["--classic"], ["--qt"]))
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
              "       gitfurl --classic   open the classic window (deprecated; also GITFURL_UI=tk;\n"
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
