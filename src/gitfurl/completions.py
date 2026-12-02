"""Shell completion scripts for `gitfurl cli completions fish|bash|zsh`.

The scripts are generated from the argparse parser itself (cli.build_parser): every
subcommand, option and choice comes from walking its subparsers and actions, so they cannot
drift from the command line. Only the few words before `cli` (the window's own arguments,
which app.py reads without argparse) are listed here, in TOP.

What an option's value completes to:
- its choices, when it has them;
- `complete = "prefix"` set on the action (cli.py): the prefix names, read at completion time
  from `gitfurl cli _complete prefixes` (read-only; nothing printed when there are none);
- `complete = "file"` or "dir", or the metavar FILE or DIR: files or folders;
- otherwise nothing is suggested.

Printing a script writes no file. Nothing here runs a program.
"""
from __future__ import annotations

import argparse
import re
from dataclasses import dataclass, field

from gitfurl import __version__

SHELLS = ("fish", "bash", "zsh")

# The words before `cli` (app.main reads them without argparse): (word, help, positional).
TOP_COMMANDS = (("cli", "use the command line", None), ("tui", "preview a plan in the terminal",
                                                         "file"))
TOP_OPTIONS = ((("--classic",), "open the classic window (deprecated)"),
               (("--qt",), "open the booklet window"),
               (("-h", "--help"), "show the short usage"))

PREFIXES_CALL = "command gitfurl cli _complete prefixes 2>/dev/null"


@dataclass
class Option:
    flags: list[str]
    help: str
    value: bool  # takes a value
    kind: str | None = None  # "prefix", "file", "dir" or None
    choices: list[str] = field(default_factory=list)


@dataclass
class Level:
    path: str  # "" for gitfurl itself, "/cli", "/cli/prefix/create", ...
    options: list[Option] = field(default_factory=list)
    commands: list[tuple[str, str]] = field(default_factory=list)  # (name, help)
    positional: str | None = None  # the kind of its first positional


def short_help(text: str | None) -> str:
    """The first clause of a help text, at most about 60 characters, on one line."""
    text = " ".join((text or "").split())
    if text == argparse.SUPPRESS:
        return ""
    for stop in ("; ", ". "):
        cut = text.find(stop)
        if cut > 0:
            text = text[:cut]
    if len(text) > 60:
        text = text[:60].rsplit(" ", 1)[0] + "..."
    return text


def _kind(action) -> str | None:
    tag = getattr(action, "complete", None)
    if tag:
        return tag
    meta = action.metavar if isinstance(action.metavar, str) else None
    return {"DIR": "dir", "FILE": "file"}.get(meta or "")


def walk(parser: argparse.ArgumentParser) -> list[Level]:
    """The levels of `gitfurl` (TOP), `gitfurl cli` and every subcommand below it."""
    top = Level("", [Option(list(f), h, False) for f, h in TOP_OPTIONS],
                [(name, h) for name, h, _ in TOP_COMMANDS])
    levels = [top]
    for name, _h, pos in TOP_COMMANDS:
        if name != "cli":
            levels.append(Level(f"/{name}", [Option(["-h", "--help"], "show help", False)],
                                positional=pos))
    _walk(parser, "/cli", levels)
    return levels


def _walk(parser: argparse.ArgumentParser, path: str, out: list[Level]) -> None:
    level = Level(path)
    out.append(level)
    below = []
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            helps = {a.dest: a.help for a in action._choices_actions}
            for name, sub in action.choices.items():
                level.commands.append((name, short_help(helps.get(name))))
                below.append((name, sub))
        elif action.option_strings:
            if action.help == argparse.SUPPRESS:
                continue
            value = action.nargs != 0
            choices = [str(c) for c in action.choices] if action.choices and value else []
            level.options.append(Option(list(action.option_strings), short_help(action.help),
                                        value, _kind(action) if value else None, choices))
        elif level.positional is None:
            level.positional = _kind(action) or ("choice" if action.choices else "none")
            if action.choices:
                level.commands.extend((str(c), "") for c in action.choices)
    for name, sub in below:
        _walk(sub, f"{path}/{name}", out)


def _transitions(levels: list[Level]) -> list[str]:
    return [f"{lv.path}/{name}" for lv in levels for name, _ in lv.commands
            if any(other.path == f"{lv.path}/{name}" for other in levels)]


def _value_options(levels: list[Level]) -> list[tuple[str, Option]]:
    return [(f"{lv.path}/{flag}", opt) for lv in levels for opt in lv.options if opt.value
            for flag in opt.flags]


# The fixed words (subcommands, options, choices) go unquoted into bash and zsh case patterns
# and into bash's `compgen -W '...'`, which expands its words. They must stay plain words; only
# the prefix names are read at Tab time, and those never go through compgen -W.
FIXED_WORD = re.compile(r"-{0,2}[A-Za-z0-9][A-Za-z0-9_.=-]*")


def check_words(levels: list[Level]) -> None:
    """Raise ValueError when a subcommand, option or choice is not a plain word."""
    for lv in levels:
        words = [name for name, _ in lv.commands]
        for opt in lv.options:
            words += [*opt.flags, *opt.choices]
        for word in words:
            if not FIXED_WORD.fullmatch(word):
                raise ValueError(f"completion word {word!r} at {lv.path or 'gitfurl'} is not "
                                 "a plain word")


def script(shell: str, parser: argparse.ArgumentParser) -> str:
    levels = walk(parser)
    check_words(levels)
    return {"fish": _fish, "bash": _bash, "zsh": _zsh}[shell](levels)


def _header(shell: str) -> str:
    return (f"# gitfurl {__version__} completions for {shell}, printed by "
            f"`gitfurl cli completions {shell}`.\n"
            "# Prefix names are read when you press Tab: `gitfurl cli _complete prefixes`.\n")


# ---- fish ------------------------------------------------------------------------------------

def _fq(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _fish(levels: list[Level]) -> str:
    out = [_header("fish"),
           "function __gitfurl_path --description 'the gitfurl subcommand typed so far'",
           "    set -l tokens (commandline -xpc 2>/dev/null)",
           "    or set tokens (commandline -opc)",
           "    set -l path",
           "    set -l skip 0",
           "    for t in $tokens[2..-1]",
           "        if test $skip -eq 1",
           "            set skip 0",
           "            continue",
           "        end",
           '        switch "$path/$t"']
    out.append("            case " + " ".join(_fq(t) for t in _transitions(levels)))
    out.append('                set path "$path/$t"')
    values = [k for k, _ in _value_options(levels)]
    if values:
        out.append("            case " + " ".join(_fq(v) for v in values))
        out.append("                set skip 1")
    out += ["        end", "    end", '    echo "$path"', "end", "",
            "function __gitfurl_at --description 'whether the gitfurl subcommand is $argv[1]'",
            "    set -l path (__gitfurl_path)",
            '    test "$path" = "$argv[1]"',
            "end", "",
            "function __gitfurl_prefixes --description 'gitfurl prefix names'",
            f"    {PREFIXES_CALL}",
            "end", "",
            "complete -c gitfurl -f"]
    for lv in levels:
        cond = f"-n {_fq('__gitfurl_at ' + lv.path)}" if lv.path else "-n '__gitfurl_at \"\"'"
        for name, h in lv.commands:
            out.append(f"complete -c gitfurl {cond} -a {_fq(name)}"
                       + (f" -d {_fq(h)}" if h else ""))
        if lv.positional in ("file", "dir", "prefix"):
            out.append(f"complete -c gitfurl {cond} {_fish_value(lv.positional, [], False)}")
        for opt in lv.options:
            flags = " ".join(f"-l {f[2:]}" if f.startswith("--") else f"-s {f[1:]}"
                             for f in opt.flags)
            line = f"complete -c gitfurl {cond} {flags}"
            if opt.help:
                line += f" -d {_fq(opt.help)}"
            if opt.value:
                line += " " + _fish_value(opt.kind, opt.choices, True)
            out.append(line)
    return "\n".join(out) + "\n"


def _fish_value(kind, choices, option: bool) -> str:
    need = "-x " if option else ""
    if choices:
        return f"{need}-a {_fq(' '.join(choices))}"
    if kind == "file":
        return "-r -F" if option else "-F"
    if kind == "dir":
        return f"{need}-a '(__fish_complete_directories (commandline -ct))'"
    if kind == "prefix":
        return f"{need}-a '(__gitfurl_prefixes)'"
    return "-x" if option else ""


# ---- bash ------------------------------------------------------------------------------------

def _bash(levels: list[Level]) -> str:
    out = [_header("bash"),
           "_gitfurl_prefixes() {  # never through compgen -W, which expands its words",
           "    local name",
           "    COMPREPLY=()",
           "    while IFS= read -r name; do",
           '        [[ $name == "$1"* ]] && COMPREPLY+=("$name")',
           f"    done < <({PREFIXES_CALL})",
           "}", "",
           "_gitfurl_kind() {  # kind word: complete a value of this kind",
           '    case "$1" in',
           '        file) compopt -o filenames 2>/dev/null; COMPREPLY=($(compgen -f -- "$2")) ;;',
           '        dir) compopt -o filenames 2>/dev/null; COMPREPLY=($(compgen -d -- "$2")) ;;',
           '        prefix) _gitfurl_prefixes "$2" ;;',
           "        *) COMPREPLY=() ;;",
           "    esac",
           "}", "",
           "_gitfurl() {",
           '    local cur=${COMP_WORDS[COMP_CWORD]} path="" skip=0 opt="" i w',
           '    [[ $cur == = ]] && cur=""',
           "    for ((i = 1; i < COMP_CWORD; i++)); do",
           "        w=${COMP_WORDS[i]}",
           "        if ((skip)); then",
           "            [[ $w == = ]] && continue",
           "            skip=0",
           "            continue",
           "        fi",
           '        case "$path/$w" in',
           f"            {'|'.join(_transitions(levels))}) path=\"$path/$w\" ;;"]
    values = _value_options(levels)
    if values:
        out.append(f"            {'|'.join(k for k, _ in values)}) skip=1; opt=$w ;;")
    out += ["        esac", "    done",
            "    if ((skip)); then",
            '        case "$path/$opt" in']
    for key, opt in values:
        if opt.choices:
            out.append(f"            {key}) COMPREPLY=($(compgen -W '{' '.join(opt.choices)}'"
                       ' -- "$cur")) ;;')
        elif opt.kind:
            out.append(f'            {key}) _gitfurl_kind {opt.kind} "$cur" ;;')
    out += ["            *) COMPREPLY=() ;;", "        esac", "        return", "    fi",
            '    case "$path" in']
    for lv in levels:
        opts = " ".join(f for o in lv.options for f in o.flags)
        words = " ".join(name for name, _ in lv.commands)
        out.append(f"        {_bash_case(lv.path)})")
        out.append('            if [[ $cur == -* ]]; then')
        out.append(f"                COMPREPLY=($(compgen -W '{opts}' -- \"$cur\"))")
        if lv.positional in ("file", "dir", "prefix"):
            out.append("            else")
            out.append(f'                _gitfurl_kind {lv.positional} "$cur"')
            if words:
                out.append(f"                COMPREPLY+=($(compgen -W '{words}' -- \"$cur\"))")
        elif words:
            out.append("            else")
            out.append(f"                COMPREPLY=($(compgen -W '{words}' -- \"$cur\"))")
        out.append("            fi ;;")
    out += ["    esac", "}", "", "complete -F _gitfurl gitfurl"]
    return "\n".join(out) + "\n"


def _bash_case(path: str) -> str:
    return path if path else '""'


# ---- zsh -------------------------------------------------------------------------------------

def _zq(text: str) -> str:
    return "'" + text.replace("'", "'\\''") + "'"


def _zsh_item(word: str, h: str) -> str:
    return _zq(word.replace(":", "\\:") + (":" + h if h else ""))


def _zsh(levels: list[Level]) -> str:
    out = ["#compdef gitfurl", _header("zsh"),
           "_gitfurl_kind() {  # kind: complete a value of this kind",
           '    case "$1" in',
           "        (file) _files ;;",
           "        (dir) _directories ;;",
           f'        (prefix) compadd -- ${{(f)"$({PREFIXES_CALL})"}} ;;',
           "    esac",
           "}", "",
           "_gitfurl() {",
           '    local cur=${words[CURRENT]} gp="" skip=0 opt="" i w',
           "    local -a items",
           "    for ((i = 2; i < CURRENT; i++)); do",
           "        w=${words[i]}",
           "        if ((skip)); then",
           "            skip=0",
           "            continue",
           "        fi",
           '        case "$gp/$w" in',
           f"            ({'|'.join(_transitions(levels))}) gp=\"$gp/$w\" ;;"]
    values = _value_options(levels)
    if values:
        out.append(f"            ({'|'.join(k for k, _ in values)}) skip=1; opt=$w ;;")
    out += ["        esac", "    done",
            "    if [[ $cur == --*=* ]]; then",
            "        opt=${cur%%=*}",
            "        skip=1",
            "        compset -P '*='",
            "    fi",
            "    if ((skip)); then",
            '        case "$gp/$opt" in']
    for key, opt in values:
        if opt.choices:
            out.append(f"            ({key}) compadd -- {' '.join(_zq(c) for c in opt.choices)} ;;")
        elif opt.kind:
            out.append(f"            ({key}) _gitfurl_kind {opt.kind} ;;")
    out += ["        esac", "        return", "    fi",
            '    case "$gp" in']
    for lv in levels:
        out.append(f"        ({_bash_case(lv.path)})")
        out.append("            if [[ $cur == -* ]]; then")
        items = " ".join(_zsh_item(f, o.help) for o in lv.options for f in o.flags)
        out.append(f"                items=({items})")
        out.append("                _describe -t options option items")
        if lv.commands or lv.positional in ("file", "dir", "prefix"):
            out.append("            else")
            if lv.commands:
                items = " ".join(_zsh_item(n, h) for n, h in lv.commands)
                out.append(f"                items=({items})")
                out.append("                _describe -t commands command items")
            if lv.positional in ("file", "dir", "prefix"):
                out.append(f"                _gitfurl_kind {lv.positional}")
        out.append("            fi ;;")
    out += ["    esac", "}", "",
            'if [[ ${zsh_eval_context[-1]} == loadautofunc ]]; then',
            '    _gitfurl "$@"',
            "else",
            "    compdef _gitfurl gitfurl",
            "fi"]
    return "\n".join(out) + "\n"


# ---- `gitfurl cli _complete prefixes` --------------------------------------------------------

def prefix_names() -> list[str]:
    """The prefix names in the games folder in use (portable mode and the saved games folder
    included, as `prefix list`); empty when there is no such folder or it cannot be read.
    Only names a prefix can have (prefixes.validate_prefix_name, the rule for creating one)
    are given: a folder named like `$(cmd)`, or with a space, quote, newline or leading dash,
    is left out, so a shell never sees it. Reads folder names only."""
    from gitfurl.prefixes import list_prefixes, validate_prefix_name

    try:
        names = list_prefixes()
    except Exception:  # noqa: BLE001 - completion prints nothing rather than an error
        return []
    out = []
    for name in names:
        try:
            out.append(validate_prefix_name(name))
        except ValueError:
            continue
    return out
