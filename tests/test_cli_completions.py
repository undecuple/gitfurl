"""`gitfurl cli completions fish|bash|zsh` and the `_complete prefixes` callback.

The scripts are generated from the argparse parser; these tests check that every subcommand
and long option reaches each script, that each script parses in its shell (skipped when the
shell is not installed), that bash and fish complete as expected with a stand-in `gitfurl`,
and that the callback lists prefix names read-only, also in portable mode. Temp folders
only; nothing runs Wine."""
from __future__ import annotations

import argparse
import io
import os
import shutil
import subprocess
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from gitfurl import cli, completions, gamesfolder, paths


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


def _parser_words(parser: argparse.ArgumentParser, path=()):
    """(subcommand paths, long options) of the parser, walked independently of the module."""
    commands, longs = [], set()
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                commands.append((*path, name))
                more, more_longs = _parser_words(sub, (*path, name))
                commands += more
                longs |= more_longs
        else:
            longs |= {o for o in action.option_strings if o.startswith("--")}
    return commands, longs


@pytest.mark.parametrize("shell", completions.SHELLS)
def test_every_subcommand_and_long_option_is_in_the_script(shell):
    code, text, err = run_cli("completions", shell)
    assert code == 0 and err == ""
    commands, longs = _parser_words(cli.build_parser())
    assert len(commands) > 10 and len(longs) > 40
    for path in commands:
        assert "/cli/" + "/".join(path) in text, path  # the path table
        assert path[-1] in text
    for opt in longs:
        word = f"-l {opt[2:]}" if shell == "fish" else opt
        assert word in text, (shell, opt)
    for choice in ("wine", "proton", "native", "folder", "fish", "zsh"):
        assert choice in text
    assert "_complete prefixes" in text
    assert "_complete" not in [c[0] for c in commands]  # the callback is hidden


def test_the_callback_is_not_in_help():
    out = cli.build_parser().format_help()
    assert "completions" in out and "_complete" not in out


@pytest.mark.parametrize("shell,argv", [("fish", ["fish", "--no-execute"]),
                                        ("bash", ["bash", "-n"]), ("zsh", ["zsh", "-n"])])
def test_the_script_parses_in_its_shell(shell, argv, tmp_path):
    if shutil.which(argv[0]) is None:
        pytest.skip(f"{argv[0]} is not installed")
    f = tmp_path / f"gitfurl.{shell}"
    f.write_text(completions.script(shell, cli.build_parser()))
    done = subprocess.run([*argv, str(f)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr


def test_printing_a_script_writes_no_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for shell in completions.SHELLS:
        assert run_cli("completions", shell)[0] == 0
    assert list(tmp_path.iterdir()) == []


def test_an_unknown_shell_is_refused():
    with pytest.raises(SystemExit) as stop, redirect_stderr(io.StringIO()):
        cli.main(["completions", "tcsh"])
    assert stop.value.code == 2


def test_option_kinds_come_from_the_parser():
    levels = {lv.path: lv for lv in completions.walk(cli.build_parser())}
    opts = {f: o for o in levels["/cli/install"].options for f in o.flags}
    assert opts["--prefix"].kind == "prefix"
    assert opts["--runtime"].choices == ["wine", "proton"]
    assert opts["--proton-path"].kind == "dir"
    assert opts["--dry-run"].value is False
    assert levels["/cli/install"].positional == "file"
    assert levels["/cli/prefix/delete"].positional == "prefix"
    assert levels["/cli/prefix/create"].positional == "none"  # a new name: nothing to offer
    assert levels["/cli/log"].positional == "prefix"
    assert {f: o for o in levels["/cli/report"].options for f in o.flags}["-o"].kind == "file"


# ---- completing with a stand-in gitfurl ------------------------------------------------------

def _stand_in(tmp_path: Path) -> dict:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "gitfurl"
    fake.write_text('#!/bin/sh\n[ "$*" = "cli _complete prefixes" ] && printf "alpha\\nbeta\\n"\n')
    fake.chmod(0o755)
    return {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}


BASH_CASES = [
    ("gitfurl cli pre", "prefix"),
    ("gitfurl cli prefix delete ", "alpha beta"),
    ("gitfurl cli install --prefix ", "alpha beta"),
    ("gitfurl cli install --runtime p", "proton"),
    ("gitfurl cli --games-folder /x ins", "install"),
    ("gitfurl cli install --prefix alpha --dry", "--dry-run"),
    ("gitfurl cli completions ", "fish bash zsh"),
]


def test_bash_completes_subcommands_choices_and_prefixes(tmp_path):
    if shutil.which("bash") is None:
        pytest.skip("bash is not installed")
    script = tmp_path / "gitfurl.bash"
    script.write_text(completions.script("bash", cli.build_parser()))
    lines = [f"source {script}"]
    for line, _ in BASH_CASES:
        lines.append(f"read -ra COMP_WORDS <<<'{line}'")
        if line.endswith(" "):
            lines.append('COMP_WORDS+=("")')
        lines += ["COMP_CWORD=$((${#COMP_WORDS[@]} - 1))", "COMPREPLY=()", "_gitfurl",
                  'echo "${COMPREPLY[*]}"']
    # --prefix=al, split by bash at the '='
    lines += ["COMP_WORDS=(gitfurl cli install --prefix = al)", "COMP_CWORD=5", "COMPREPLY=()",
              "_gitfurl", 'echo "${COMPREPLY[*]}"']
    done = subprocess.run(["bash", "-c", "\n".join(lines)], capture_output=True, text=True,
                          env=_stand_in(tmp_path), timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == [want for _, want in BASH_CASES] + ["alpha"]


def test_fish_completes_subcommands_choices_and_prefixes(tmp_path):
    if shutil.which("fish") is None:
        pytest.skip("fish is not installed")
    script = tmp_path / "gitfurl.fish"
    script.write_text(completions.script("fish", cli.build_parser()))
    cases = [("gitfurl cli prefix delete ", {"alpha", "beta"}),
             ("gitfurl cli install --prefix ", {"alpha", "beta"}),
             ("gitfurl cli install --prefix=", {"--prefix=alpha", "--prefix=beta"}),
             ("gitfurl cli install --runtime ", {"wine", "proton"}),
             ("gitfurl cli --games-folder /x ins", {"install"}),
             ("gitfurl cli prefix ", {"create", "list", "delete"}),
             ("gitfurl ", {"cli", "tui"})]
    body = [f"source {script}"] + [f"echo '== {line}'; complete -C'{line}'" for line, _ in cases]
    done = subprocess.run(["fish", "--no-config", "-c", "\n".join(body)], capture_output=True,
                          text=True, env=_stand_in(tmp_path), timeout=60)
    assert done.returncode == 0, done.stderr
    got: dict[str, set] = {}
    for row in done.stdout.splitlines():
        if row.startswith("== "):
            key = got.setdefault(row[3:], set())
        else:
            key.add(row.split("\t")[0])
    for line, want in cases:
        assert got[line] == want, line


# ---- gitfurl cli _complete prefixes ----------------------------------------------------------

@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    for key in ("XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME",
                paths.ENV):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(paths, "program_dir", lambda: None)
    gamesfolder.clear_run()
    return home


def test_complete_prefixes_lists_the_prefix_folders(home):
    root = home / ".local/share/gitfurl/prefixes"
    for name in ("beta", "alpha"):
        (root / name).mkdir(parents=True)
    (root / "not-a-prefix.txt").write_text("x")
    code, out, err = run_cli("_complete", "prefixes")
    assert (code, out, err) == (0, "alpha\nbeta\n", "")


def test_complete_prefixes_without_a_folder_prints_nothing(home):
    assert run_cli("_complete", "prefixes") == (0, "", "")
    assert not (home / ".local").exists()  # read-only: nothing was made


def test_complete_prefixes_in_portable_mode(home, tmp_path, monkeypatch):
    (home / ".local/share/gitfurl/prefixes/at-home").mkdir(parents=True)
    data = tmp_path / "stick" / "gitfurl-data"
    data.mkdir(parents=True, mode=0o700)
    monkeypatch.setenv(paths.ENV, str(data))
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text("22 1 0:20 / / rw,relatime shared:1 - btrfs /dev/sda2 rw\n")
    monkeypatch.setattr(gamesfolder, "MOUNTINFO", mountinfo)
    assert run_cli("_complete", "prefixes") == (0, "", "")  # no prefixes/ in it yet
    (data / "prefixes" / "on-stick").mkdir(parents=True, mode=0o700)
    assert run_cli("_complete", "prefixes") == (0, "on-stick\n", "")


def test_complete_prefixes_with_a_refused_portable_folder_prints_nothing(home, tmp_path,
                                                                         monkeypatch):
    monkeypatch.setenv(paths.ENV, str(tmp_path / "missing"))
    code, out, _ = run_cli("_complete", "prefixes")
    assert (code, out) == (0, "")


def test_complete_knows_only_prefixes(home):
    code, out, err = run_cli("_complete", "other")
    assert code == 2 and out == "" and "prefixes" in err
