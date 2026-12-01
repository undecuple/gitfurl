"""Setup's own message boxes during an unattended Inno Setup run: see them, ask you, answer.

/SUPPRESSMSGBOXES makes Inno Setup take the default answer of its own suppressible boxes, but
a setup script's plain MsgBox ignores it: the box opens and Setup waits for a click. In a
headless run nobody can click it. This module reads the question from Setup's own log (the
/LOG file gitfurl passes), hands it to the caller's hook (the window's dialog, a terminal
question, or a --setup-answer given in advance) and, when the hook returns an answer, presses
that button's key in the box's window with `xdotool`.

Only boxes Setup logged are handled, and only while the log's last entry is the box
(nothing is guessed). The wording is Inno Setup's own (Setup.MainFunc.pas, read 2026-11-30):

    <time>   Message box (<buttons>):
                <text, one or more lines, indented>
    <time>   User chose <answer>.            (after a click)
    <time>   MsgBox failed.                  (the box could not be shown)
    <time>   Defaulting to <answer> for suppressed message box (<buttons>):   (suppressed)

with <buttons> one of OK, OK/Cancel, Yes/No, Yes/No/Cancel, Retry/Cancel and
Abort/Retry/Ignore. A box with any other buttons is reported but never answered.

Nothing here answers on its own: an answer is always the one the hook returns (the user's,
or one the user gave with --setup-answer). The window is found by the process ids of the
run's own processes (_NET_WM_PID), never by a title search across the desktop, and only
when exactly one such window is shown (windows under MIN_SIDE pixels are left out). The
key goes to the focused window, so it is sent only when the focus, read back after
activating, is on that window or on another window of the run's own processes; otherwise
nothing is sent. After the key, the log is read again to see what Setup recorded; when it
records nothing, whether the window closed is reported.

The hook (for the Tk window, the terminal and a later Qt window):

    on_prompt(prompt: Prompt) -> str | None

It is called on a helper thread once per box, after the box has waited PENDING_S seconds.
It may block until the user decides; it returns one of `prompt.buttons` to send, or None to
leave the box alone. `prompt.gone` (a threading.Event) is set when the box is answered some
other way (in Setup's own window) or the run ends; a hook that waits should then stop
waiting (and close its dialog) and return None. The hook must not touch toolkit objects
from its own thread: it hands the question to its toolkit's thread and waits for the reply
(planview.PromptBridge does that with a queue, for both windows).
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from gitfurl.detect import clean

READ_MAX = 64 * 1024  # the most of Setup's log read per look (the end of it)
MAX_TEXT = 600  # characters of a box's text kept for display
MAX_LINES = 12  # lines of a box's text kept for display
POLL_S = 1.0  # seconds between two looks at Setup's log
PENDING_S = 5.0  # a box must wait this long before the hook is asked
VERIFY_S = 6.0  # how long the log is watched for Setup's own record of the answer
PROBE_TIMEOUT_S = 3.0  # each xdotool call
RETRY_S = 1.0  # wait before the window search is tried a second time
MIN_SIDE = 8  # pixels: a smaller window is a hidden helper window, never the box
NO_FOCUS = ("Setup's window did not get the keyboard focus, so nothing was sent; answer in "
            "Setup's own window")

# Inno Setup's GetButtonsText and the answers each box offers, in its own order.
BUTTONS = {
    "OK": ("OK",),
    "OK/Cancel": ("OK", "Cancel"),
    "Yes/No": ("Yes", "No"),
    "Yes/No/Cancel": ("Yes", "No", "Cancel"),
    "Retry/Cancel": ("Retry", "Cancel"),
    "Abort/Retry/Ignore": ("Abort", "Retry", "Ignore"),
}
ANSWERS = ("OK", "Cancel", "Yes", "No", "Retry", "Ignore", "Abort")
# The key that presses each button in a Windows (and Wine) message box: Return the default
# button (OK), Escape Cancel, and the underlined letter (&Yes, &No, &Retry, &Ignore, &Abort)
# for the others. The letters are those of English button labels.
KEYS = {"OK": "Return", "Cancel": "Escape", "Yes": "y", "No": "n", "Retry": "r",
        "Ignore": "i", "Abort": "a"}

_STAMP = re.compile(rb"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3} +")
_HEADER = re.compile(r"^Message box \(([A-Za-z/]{1,40}|\d{1,6})\):$")
_CHOSE = re.compile(r"^User chose ([A-Za-z ]{1,20})\.$")
_FAILED = ("MsgBox failed.", "TaskDialogMsgBox failed.")


def normalize_answer(value: str) -> str:
    """An answer as given on the command line ("ok", "YES") as Inno names it ("OK", "Yes").
    ValueError when it is not one of ANSWERS."""
    low = str(value).strip().casefold()
    for name in ANSWERS:
        if name.casefold() == low:
            return name
    raise ValueError(f"not a message box answer: {clean(str(value), 20)!r} "
                     f"(use one of {', '.join(ANSWERS)})")


@dataclass(frozen=True)
class Prompt:
    """One message box Setup logged and is waiting on."""
    offset: int  # byte offset of its "Message box" line in Setup's log: its identity
    kind: str  # Inno's buttons text, e.g. "Yes/No"
    buttons: tuple  # the answers it offers ("Yes", "No"); () for a kind not handled
    text: str  # its text, printable only, capped (lines joined with "\n")
    gone: threading.Event = field(default_factory=threading.Event, compare=False,
                                  repr=False)

    @property
    def one_line(self) -> str:
        return " ".join(self.text.split())

    def choices(self) -> list[str]:
        """'[1] Yes', '[2] No' for a terminal."""
        return [f"[{i}] {b}" for i, b in enumerate(self.buttons, 1)]

    def pick(self, typed: str) -> str | None:
        """A typed reply (a number or a button's name) as one of this box's answers."""
        typed = typed.strip()
        if typed.isdigit() and 1 <= int(typed) <= len(self.buttons):
            return self.buttons[int(typed) - 1]
        for b in self.buttons:
            if b.casefold() == typed.casefold():
                return b
        return None


@dataclass(frozen=True)
class _Entry:
    offset: int
    head: str  # the first line's text after its time stamp ("" for a line without one)
    lines: tuple  # the continuation lines' text (leading blanks removed)


def _entries(data: bytes, base: int) -> list[_Entry]:
    """Inno's log entries in `data` (which starts at byte `base` of the log, on a line
    start). A line with a time stamp starts an entry; an indented line continues it; any
    other line starts an entry without a head, so text that only looks like an entry can
    never close or open a box."""
    from gitfurl.unattended import UTF8_BOM, log_text

    out: list[_Entry] = []
    pos = 0
    if base == 0 and data.startswith(UTF8_BOM):  # a Unicode build's log starts with it
        data, pos = data[len(UTF8_BOM):], len(UTF8_BOM)
    head, start, cont = None, 0, []
    for raw in data.split(b"\n"):
        line_at = pos
        pos += len(raw) + 1
        raw = raw.rstrip(b"\r")
        m = _STAMP.match(raw)
        if m or (raw and not raw[:1].isspace()):
            if head is not None:
                out.append(_Entry(base + start, head, tuple(cont)))
            text = raw[m.end():] if m else b""
            head, start, cont = log_text(text).strip(), line_at, []
            if not m:
                head = ""
        elif head is not None:
            cont.append(log_text(raw).strip())
    if head is not None:
        out.append(_Entry(base + start, head, tuple(cont)))
    return out


def _text(lines) -> str:
    kept = [clean(ln, MAX_TEXT) for ln in lines][:MAX_LINES]
    while kept and not kept[-1]:
        kept.pop()
    text = "\n".join(kept)
    if len(text) > MAX_TEXT or len(lines) > MAX_LINES:
        text = text[:MAX_TEXT].rstrip() + " ..."
    return text


def pending_prompt(data: bytes, base: int = 0) -> Prompt | None:
    """The box Setup is waiting on: the log's last entry is a "Message box (...):" line with
    its text, and nothing came after it. None otherwise."""
    entries = _entries(data, base)
    if not entries:
        return None
    last = entries[-1]
    m = _HEADER.match(last.head)
    if not m:
        return None
    kind = m.group(1)
    return Prompt(last.offset, kind, BUTTONS.get(kind, ()), _text(last.lines))


def answer_after(data: bytes, base: int, offset: int) -> str | None:
    """What Setup's log recorded after the box at `offset`: the answer of a "User chose X."
    line ("OK"), "failed" for "MsgBox failed.", "" when some other entry followed (the box
    is no longer the last entry), or None when nothing followed yet."""
    entries = _entries(data, base)
    after = [e for e in entries if e.offset > offset]
    if not any(e.offset == offset for e in entries) and not after:
        return None
    for e in after:
        m = _CHOSE.match(e.head)
        if m:
            return m.group(1)
        if e.head in _FAILED:
            return "failed"
        return ""
    return None


class LogReader:
    """The end of Setup's log, read the safe way: no link is followed (O_NOFOLLOW), it must
    be a regular file of this user, at most READ_MAX bytes are read, and once opened it must
    stay the same file (device and inode): a file put in its place is not read."""

    def __init__(self, path: Path, limit: int = READ_MAX):
        self.path, self.limit = Path(path), limit
        self.identity: tuple[int, int] | None = None
        self.problem: str | None = None

    def read(self) -> tuple[bytes, int] | None:
        """(data, the log offset it starts at), whole lines only; None when it cannot be
        read (not there yet, a link, replaced, not a regular file of this user)."""
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError:
            return None
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid():
                self.problem = "Setup's log is not a regular file of this user"
                return None
            ident = (st.st_dev, st.st_ino)
            if self.identity is None:
                self.identity = ident
            elif ident != self.identity:
                self.problem = "Setup's log was replaced by another file"
                return None
            start = max(0, st.st_size - self.limit)
            partial = False
            if start:
                os.lseek(fd, start - 1, os.SEEK_SET)
                partial = os.read(fd, 1) != b"\n"
            os.lseek(fd, start, os.SEEK_SET)
            data = b""
            want = st.st_size - start
            while len(data) < want:
                chunk = os.read(fd, want - len(data))
                if not chunk:
                    break
                data += chunk
        except OSError:
            return None
        finally:
            os.close(fd)
        if partial:  # a clipped first line is left out
            cut = data.find(b"\n")
            if cut < 0:
                return b"", start + len(data)
            data, start = data[cut + 1:], start + cut + 1
        end = data.rfind(b"\n")  # a line still being written is left out
        return data[:end + 1], start


# ---- answering: xdotool on the run's own display ---------------------------------------------

@dataclass(frozen=True)
class Sent:
    sent: bool  # the key was pressed in the box's window
    reason: str = ""  # why not, or how
    window: str | None = None


class XdoAnswerer:
    """Presses one button's key in the box's window with xdotool (argument lists, short
    timeouts). `env` is the run's environment (its DISPLAY: the one the run uses, Xvfb under
    xvfb-run or your own); `run` is subprocess.run (tests inject a fake)."""

    def __init__(self, env: dict[str, str], run=None):
        self.env, self.run = dict(env), run or subprocess.run
        self.xdotool = shutil.which("xdotool", path=self.env.get("PATH"))

    def unavailable(self) -> str | None:
        if not self.env.get("DISPLAY"):
            return "the run has no display (DISPLAY is not set)"
        if self.xdotool is None:
            return "xdotool is not on PATH"
        return None

    def _call(self, *args: str) -> str | None:
        try:
            proc = self.run([self.xdotool, *args], capture_output=True, text=True,
                            errors="replace", timeout=PROBE_TIMEOUT_S, check=False,
                            stdin=subprocess.DEVNULL, env=self.env)
        except (OSError, subprocess.SubprocessError):
            return None
        return proc.stdout if proc.returncode == 0 else None

    def windows(self, pids) -> list[str]:
        """The shown windows of `pids` (by _NET_WM_PID), in xdotool's order, leaving out any
        window narrower or lower than MIN_SIDE pixels (a hidden helper window)."""
        found: list[str] = []
        for pid in sorted({int(p) for p in pids}):
            out = self._call("search", "--onlyvisible", "--pid", str(pid))
            for wid in (out or "").split():
                if not wid.isdigit() or wid in found:
                    continue
                geo = self._call("getwindowgeometry", wid) or ""
                m = re.search(r"Geometry: (\d+)x(\d+)", geo)
                if m and min(int(m.group(1)), int(m.group(2))) < MIN_SIDE:
                    continue
                found.append(wid)
        return found

    def send(self, button: str, pids) -> Sent:
        problem = self.unavailable()
        if problem:
            return Sent(False, problem)
        key = KEYS.get(button)
        if key is None:
            return Sent(False, f"no key is known for {button}")
        if not pids:
            return Sent(False, "none of the run's own processes was found (to look for "
                        "their windows)")
        wins = self.windows(pids)
        if not wins:  # once more after a moment: a slow probe or a window not shown yet
            time.sleep(RETRY_S)
            wins = self.windows(pids)
        if not wins:
            return Sent(False, "the box's window was not found among the windows of the "
                        "run's own processes")
        if len(wins) > 1:
            return Sent(False, f"the run's processes show {len(wins)} windows, so which one "
                        "is the box is not certain")
        wid = wins[0]
        if self._call("windowactivate", "--sync", wid) is None \
                and self._call("windowfocus", "--sync", wid) is None:
            return Sent(False, "the box's window could not be activated", wid)
        # `key` goes to the focused window (synthetic keys sent with --window are often
        # ignored by Wine), so the focus is read back first: a window manager may refuse
        # the activation, or the focus may move. XGetInputFocus works without one.
        if not self.focus_is_ours(wid, pids):
            return Sent(False, NO_FOCUS, wid)
        if self._call("key", "--clearmodifiers", key) is None:
            return Sent(False, f"xdotool could not press {key}", wid)
        return Sent(True, f"pressed {key} in window {wid}", wid)

    def focus_is_ours(self, wid: str, pids) -> bool:
        """Whether the keyboard focus is on `wid` or on another window of `pids` (False
        when the focus cannot be read)."""
        focus = (self._call("getwindowfocus") or "").strip()
        if not focus.isdigit():
            return False
        if focus == wid:
            return True
        pid = (self._call("getwindowpid", focus) or "").strip()
        return pid.isdigit() and int(pid) in {int(p) for p in pids}

    def window_open(self, wid: str, pids) -> bool | None:
        """Whether window `wid` is still shown (None when that cannot be read)."""
        if self.unavailable():
            return None
        return wid in self.windows(pids)


# ---- the watcher ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Outcome:
    """What became of one box."""
    prompt: Prompt
    answer: str | None  # the answer the hook gave (None: none)
    sent: Sent | None = None
    recorded: str | None = None  # what Setup's log recorded ("OK"; "" other entry; None)
    closed: bool | None = None  # the window was gone afterwards (None: not known)
    elsewhere: bool = False  # answered in Setup's own window, not through gitfurl


class PromptWatcher:
    """Looks at Setup's log every `poll_s` seconds while the run goes on. When a box has
    waited `pending_s` seconds it calls `on_asked(prompt)` and then the hook on a helper
    thread; with an answer, the answerer presses its key and the log is watched for up to
    `verify_s` seconds. `on_outcome(outcome)` gets the end of each box. `pids()` gives the
    run's own process ids (the window search uses them); `can_answer` is False when the
    windows cannot be matched to them (a portable run), and then nothing is sent."""

    def __init__(self, log_path: Path, on_prompt, pids, answerer=None, *, on_asked=None,
                 on_outcome=None, can_answer: bool = True, why_not: str = "",
                 poll_s: float = POLL_S, pending_s: float = PENDING_S,
                 verify_s: float = VERIFY_S, clock=time.monotonic):
        self.reader = LogReader(log_path)
        self.on_prompt, self.pids, self.answerer = on_prompt, pids, answerer
        self.on_asked, self.on_outcome = on_asked, on_outcome
        self.can_answer, self.why_not = can_answer, why_not
        self.poll_s, self.pending_s, self.verify_s, self.clock = poll_s, pending_s, verify_s, clock
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._seen: dict[int, float] = {}  # box offset -> when first seen
        self._done: set[int] = set()
        self._sent: dict[int, tuple] = {}  # box offset -> (answer, Sent) not yet confirmed
        self._asking: Prompt | None = None
        self._reply: dict = {}
        self._helper: threading.Thread | None = None
        self.pending: Prompt | None = None  # the box asked about and not answered yet
        self.outcomes: list[Outcome] = []

    # -- the thread --
    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self, wait_s: float = 2.0) -> None:
        self._stop.set()
        if self._asking is not None:
            self._asking.gone.set()
        if self._thread is not None:
            self._thread.join(timeout=wait_s)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001, S110 - a look at the log must never break the run
                pass
            self._stop.wait(self.poll_s)

    def tick(self) -> None:
        """One look at the log (the thread calls it; tests call it directly)."""
        got = self.reader.read()
        if got is None:
            return
        data, base = got
        now = self.clock()
        current = pending_prompt(data, base)
        asking = self._asking
        if asking is not None:
            if current is None or current.offset != asking.offset:
                asking.gone.set()  # answered in Setup's own window (or Setup moved on)
                self._asking = None
                self.pending = None
                self._finish(Outcome(asking, None,
                                     recorded=answer_after(data, base, asking.offset),
                                     elsewhere=True))
                return
            if "answer" in self._reply:
                self._asking = None
                self._answer(asking, self._reply.pop("answer"))
            return
        left = self.pending
        if left is not None and (current is None or current.offset != left.offset):
            left.gone.set()  # the box nobody answered here was answered in Setup's window
            self.pending = None
            recorded = answer_after(data, base, left.offset)
            if left.offset in self._sent:  # Setup recorded the answer sent here, late
                answer, sent = self._sent[left.offset]
                self._finish(Outcome(left, answer, sent, recorded, closed=True))
            else:
                self._finish(Outcome(left, None, recorded=recorded, elsewhere=True))
        if current is None or current.offset in self._done:
            return
        first = self._seen.setdefault(current.offset, now)
        if now - first < self.pending_s:
            return
        self._done.add(current.offset)
        self.pending = current
        self._asking = current
        reply: dict = {}  # this box's own: a late reply to an earlier box never lands here
        self._reply = reply
        if self.on_asked is not None:
            self.on_asked(current)

        def ask(p=current):
            try:
                answer = self.on_prompt(p) if self.on_prompt is not None else None
            except Exception:  # noqa: BLE001 - a broken hook is no answer
                answer = None
            reply["answer"] = answer

        self._helper = threading.Thread(target=ask, daemon=True)
        self._helper.start()

    def _answer(self, prompt: Prompt, answer) -> None:
        if answer is None or answer not in prompt.buttons:
            self.pending = prompt  # still waiting in Setup's window
            self._finish(Outcome(prompt, None))
            return
        if not self.can_answer or self.answerer is None:
            self._finish(Outcome(prompt, answer, Sent(False, self.why_not or
                                                      "answering is not available")))
            return
        pids = list(self.pids() or ())
        sent = self.answerer.send(answer, pids)
        if not sent.sent:
            self._finish(Outcome(prompt, answer, sent))
            return
        recorded = None
        deadline = self.clock() + self.verify_s
        while True:
            got = self.reader.read()
            if got is not None:
                recorded = answer_after(got[0], got[1], prompt.offset)
                if recorded is not None:
                    break
            if self.clock() >= deadline or self._stop.wait(min(0.25, self.poll_s)):
                break
        closed = None
        if recorded is None and sent.window is not None:
            still = self.answerer.window_open(sent.window, pids)
            closed = None if still is None else not still
        if recorded is not None or closed:
            self.pending = None
            prompt.gone.set()
        else:
            self.pending = prompt
            self._sent[prompt.offset] = (answer, sent)
        self._finish(Outcome(prompt, answer, sent, recorded, closed))

    def _finish(self, outcome: Outcome) -> None:
        self.outcomes.append(outcome)
        if self.on_outcome is not None:
            self.on_outcome(outcome)


# ---- wording (the command line, the window and the timeline use the same) ----------------

def waiting_note(p: Prompt) -> str:
    """Replaces the stall advice while a box waits."""
    return f"Setup is waiting for an answer: {p.one_line}"


def asked_row(p: Prompt) -> tuple[str, str]:
    """(what, why) for the timeline."""
    return (f"Setup asked: {p.one_line}",
            f"a message box ({p.kind}) in Setup's own window, read from Setup's log")


def outcome_rows(o: Outcome) -> list[tuple[str, str]]:
    """(what, why) rows for the timeline, and the note text (the first row's what)."""
    if o.elsewhere:
        rec = f"Setup's log: User chose {o.recorded}" if o.recorded else \
            "Setup's log moved on"
        return [("The box was answered in Setup's own window", rec)]
    if o.answer is None:
        return [("No answer given", "the box still waits in Setup's own window; answer it "
                 "there or press Stop")]
    rows = [(f"You answered: {o.answer}", "your answer")]
    s = o.sent
    if s is None or not s.sent:
        why = s.reason if s is not None else "not sent"
        if why == NO_FOCUS:
            rows.append(("The answer was not sent", f"{why}: {o.prompt.one_line}"))
            return rows
        rows.append(("The answer was not sent", f"{why}; Setup is waiting for an answer in "
                     f"its own window: {o.prompt.one_line}"))
        return rows
    if o.recorded == o.answer:
        rows.append((f"Sent {o.answer} to Setup's window", f"Setup's log: User chose "
                     f"{o.recorded}"))
    elif o.recorded == "failed":
        rows.append((f"Sent {o.answer} to Setup's window", "Setup's log: MsgBox failed"))
    elif o.recorded:
        rows.append((f"Sent {o.answer}, but Setup recorded {o.recorded}",
                     f"Setup's log: User chose {o.recorded}"))
    elif o.recorded == "":
        rows.append((f"Sent {o.answer} to Setup's window", "Setup's log moved on without "
                     "a 'User chose' line"))
    elif o.closed:
        rows.append((f"Sent {o.answer} to Setup's window", "the box's window closed; Setup's "
                     "log has no 'User chose' line yet"))
    else:
        rows.append((f"Sent {o.answer} to Setup's window, not confirmed",
                     f"Setup's log shows no answer after {VERIFY_S:g} s and the window "
                     "may still be open; look at Setup's window"))
    return rows


def outcome_note(o: Outcome) -> str:
    rows = outcome_rows(o)
    return "; ".join(f"{what} ({why})" if why else what for what, why in rows)


# ---- the command line's hook ---------------------------------------------------------------

class TerminalPrompts:
    """The command line's on_prompt: answers given with --setup-answer (in order), else a
    question on the terminal when stdin is one, else no answer (the run's notes then say
    that Setup is waiting). `read_line(prompt)` returns a typed line or None when the box
    went away (tests inject one)."""

    def __init__(self, answers=(), tty: bool = False, write=None, read_line=None):
        self.answers = list(answers)
        self.tty = tty
        self.write = write or (lambda text: print(text, flush=True))
        self.read_line = read_line or _read_terminal_line
        self.used: list[str] = []

    def __call__(self, p: Prompt):
        self.write(f"Setup asks: {p.text}")
        for line in p.choices():
            self.write(f"  {line}")
        if not p.buttons:
            self.write(f"[note] this box's buttons ({p.kind}) are not ones gitfurl can "
                       "press; answer it in Setup's own window")
            return None
        if self.answers:
            given = self.answers.pop(0)
            if given in p.buttons:
                self.used.append(given)
                self.write(f"[note] answering {given} (from --setup-answer)")
                return given
            self.write(f"[note] --setup-answer {given} is not one of this box's answers "
                       f"({', '.join(p.buttons)}); it was not sent. "
                       + waiting_note(p))
            return None
        if not self.tty:
            self.write(f"[note] {waiting_note(p)}. Answer it in Setup's own window, give "
                       "--setup-answer next time, or press Ctrl-C to stop the run")
            return None
        while True:
            line = self.read_line(f"Your answer (1-{len(p.buttons)} or its name): ", p)
            if line is None:
                return None
            picked = p.pick(line)
            if picked is not None:
                return picked
            self.write(f"  type a number from 1 to {len(p.buttons)}, or one of "
                       f"{', '.join(p.buttons)}")


def _read_terminal_line(text: str, p: Prompt) -> str | None:
    """One line from stdin, checking every half second whether the box went away."""
    import select
    import sys

    sys.stdout.write(text)
    sys.stdout.flush()
    fd = sys.stdin.fileno()
    buf = b""
    while not p.gone.is_set():
        ready, _w, _x = select.select([fd], [], [], 0.5)
        if not ready:
            continue
        chunk = os.read(fd, 1024)
        if not chunk:
            return None
        buf += chunk
        if b"\n" in buf:
            return buf.split(b"\n", 1)[0].decode("utf-8", errors="replace")
    sys.stdout.write("\n")
    return None
