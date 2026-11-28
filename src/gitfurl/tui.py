"""Optional terminal preview of the CLI's dry run."""

from __future__ import annotations

import argparse
import io
import sys
import textwrap
from contextlib import redirect_stderr, redirect_stdout

from gitfurl.detect import clean
from gitfurl.prefixes import list_prefixes, validate_prefix_name


def preview(installer: str, prefix: str) -> list[str]:
    """Use the CLI planner with a fixed dry-run argument and an explicit installer."""
    from gitfurl.cli import main as cli_main

    output, errors = io.StringIO(), io.StringIO()
    with redirect_stdout(output), redirect_stderr(errors):
        cli_main(["install", "--dry-run", f"--prefix={prefix}", "--", installer])
    return (output.getvalue() + errors.getvalue()).rstrip("\n").split("\n")


def _loop(screen, curses, installer: str, prefixes: list[str]) -> None:
    index, offset = 0, 0
    plan = preview(installer, prefixes[index])
    while True:
        height, width = screen.getmaxyx()
        screen.erase()

        def draw(row: int, text: str) -> None:
            try:
                screen.addnstr(row, 0, text, max(0, width - 1))
            except curses.error:
                # A wide character or resize can run past the available cells.
                pass

        if width < 20 or height < 7:
            draw(0, "Resize or press q")
            key = screen.getch()
            if key in (ord("q"), 27, curses.ERR):
                return
            continue
        lines = [part for line in plan
                 for part in (textwrap.wrap(clean(line, len(line)), width - 1) or [""])]
        visible = height - 4
        offset = min(offset, max(0, len(lines) - visible))
        draw(0, "Gitfurl plan preview")
        prefix = clean(prefixes[index], width)
        draw(1, f"Prefix: {prefix} ({index + 1}/{len(prefixes)})")
        draw(2, "Left/Right or n: prefix   Up/Down: scroll   q: close")
        for row, text in enumerate(lines[offset:offset + visible], start=4):
            draw(row, text)
        key = screen.getch()
        if key in (ord("q"), 27, curses.ERR):
            return
        if key in (curses.KEY_LEFT, curses.KEY_RIGHT, ord("n")) and len(prefixes) > 1:
            index = (index + (-1 if key == curses.KEY_LEFT else 1)) % len(prefixes)
            plan = preview(installer, prefixes[index])
            offset = 0
        elif key in (curses.KEY_DOWN, curses.KEY_UP):
            offset = max(0, offset + (1 if key == curses.KEY_DOWN else -1))


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="gitfurl tui", description="Preview an installer plan for an existing prefix."
    )
    parser.add_argument("installer", help="path to the local installer")
    args = parser.parse_args(argv)
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        print("A terminal is needed. Use gitfurl cli install --dry-run for plain text.",
              file=sys.stderr)
        return 2
    try:
        import curses
    except ImportError:
        print("Python's curses module is unavailable. Use gitfurl cli install --dry-run.",
              file=sys.stderr)
        return 2
    prefixes = []
    try:
        for name in list_prefixes():
            try:
                validate_prefix_name(name)
            except ValueError:
                continue
            prefixes.append(name)
    except OSError as exc:
        print(f"Could not list prefixes: {exc}", file=sys.stderr)
        return 1
    if not prefixes:
        print("Open or make a dedicated prefix in Gitfurl first.", file=sys.stderr)
        return 1
    try:
        curses.wrapper(_loop, curses, args.installer, prefixes)
    except curses.error as exc:
        print(f"Could not display the terminal preview: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
