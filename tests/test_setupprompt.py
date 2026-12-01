"""Setup's own message boxes (gitfurl.setupprompt): the log parser, the safe log read, the
answer through a fake xdotool, the watcher and the runner. Synthetic logs and fakes only."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from gitfurl import setupprompt as sp
from gitfurl.detect import detect
from gitfurl.runner import RunControl, RunOptions, build_plan, execute
from gitfurl.timeline import Timeline
from gitfurl.unattended import plan_unattended

INNO = b"MZ" + b"\0" * 200 + b"Inno Setup Setup Data (6.4.0) (u)" + b"\0" * 40
PAD = " " * 26


def entry(text: str, ms: int = 0) -> str:
    return f"2026-11-30 20:19:07.{ms:03d}   {text}\n"


def box(kind: str, *lines: str) -> str:
    return entry(f"Message box ({kind}):") + "".join(f"{PAD}{ln}\n" for ln in lines)


HEAD = (entry("Installation process succeeded.") + entry("Need to restart Windows? No"))
FINISHED = ("Setup has finished installing Example on your computer. The application may be "
            "launched by selecting the installed shortcuts.")


class ParserTests(unittest.TestCase):
    def test_the_real_runs_box_is_pending(self):
        data = (HEAD + box("OK", FINISHED)).encode()
        p = sp.pending_prompt(data)
        self.assertIsNotNone(p)
        self.assertEqual(p.kind, "OK")
        self.assertEqual(p.buttons, ("OK",))
        self.assertEqual(p.text, FINISHED)
        self.assertEqual(p.offset, len(HEAD.encode()))

    def test_every_button_kind(self):
        for kind, buttons in (("OK", ("OK",)), ("OK/Cancel", ("OK", "Cancel")),
                              ("Yes/No", ("Yes", "No")),
                              ("Yes/No/Cancel", ("Yes", "No", "Cancel")),
                              ("Retry/Cancel", ("Retry", "Cancel")),
                              ("Abort/Retry/Ignore", ("Abort", "Retry", "Ignore"))):
            with self.subTest(kind=kind):
                p = sp.pending_prompt((HEAD + box(kind, "Go on?")).encode())
                self.assertEqual(p.buttons, buttons)
                self.assertEqual(p.choices()[0], f"[1] {buttons[0]}")
                self.assertEqual(p.pick("1"), buttons[0])
                self.assertEqual(p.pick(buttons[-1].upper()), buttons[-1])
                self.assertIsNone(p.pick(str(len(buttons) + 1)))
                self.assertIsNone(p.pick("maybe"))

    def test_an_unknown_kind_is_reported_without_buttons(self):
        p = sp.pending_prompt((HEAD + box("6", "Custom")).encode())
        self.assertEqual((p.kind, p.buttons), ("6", ()))

    def test_answered_box_is_not_pending(self):
        data = (HEAD + box("Yes/No", "Install the extra?") + entry("User chose No.")).encode()
        self.assertIsNone(sp.pending_prompt(data))
        offset = len(HEAD.encode())
        self.assertEqual(sp.answer_after(data, 0, offset), "No")

    def test_failed_and_moved_on_and_nothing_yet(self):
        b = HEAD + box("OK", "x")
        offset = len(HEAD.encode())
        self.assertEqual(sp.answer_after((b + entry("MsgBox failed.")).encode(), 0, offset),
                         "failed")
        self.assertEqual(sp.answer_after((b + entry("Log closed.")).encode(), 0, offset), "")
        self.assertIsNone(sp.answer_after(b.encode(), 0, offset))

    def test_suppressed_box_is_not_pending(self):
        data = (HEAD + entry("Defaulting to OK for suppressed message box (OK):")
                + f"{PAD}Done.\n").encode()
        self.assertIsNone(sp.pending_prompt(data))

    def test_box_followed_by_any_entry_is_not_pending(self):
        data = (HEAD + box("OK", "x") + entry("Deinitializing Setup.")).encode()
        self.assertIsNone(sp.pending_prompt(data))
        # a line that is neither a stamped entry nor indented also ends the box
        self.assertIsNone(sp.pending_prompt((HEAD + box("OK", "x") + "stray\n").encode()))

    def test_text_cannot_fake_an_answer_or_another_box(self):
        lines = ["Click OK.", "2026-11-30 20:19:08.000   User chose OK.",
                 "2026-11-30 20:19:08.000   Message box (Yes/No):"]
        p = sp.pending_prompt((HEAD + box("OK", *lines)).encode())
        self.assertEqual(p.buttons, ("OK",))  # indented: part of the text, not entries
        self.assertIn("User chose OK.", p.text)

    def test_hostile_overlong_text_is_capped_and_cleaned(self):
        lines = ["\x1b[31mred\x07" + "A" * 5000] + [f"line {i}" for i in range(500)]
        p = sp.pending_prompt((HEAD + box("Yes/No", *lines)).encode())
        self.assertLessEqual(len(p.text), sp.MAX_TEXT + 4)
        self.assertNotIn("\x1b", p.text)
        self.assertNotIn("\x07", p.text)
        self.assertTrue(p.text.endswith(" ..."))
        self.assertLessEqual(len(p.one_line), sp.MAX_TEXT + 4)

    def test_invalid_utf8_and_crlf(self):
        data = (HEAD.encode() + entry("Message box (OK):").encode().replace(b"\n", b"\r\n")
                + PAD.encode() + b"caf\xe9 \xff\r\n")
        p = sp.pending_prompt(data)
        self.assertEqual(p.buttons, ("OK",))
        self.assertTrue(p.text.startswith("caf"))

    def test_unicode_and_ansi_builds_with_crlf(self):
        """A Unicode build's log starts with a UTF-8 BOM; an ANSI build's is in Wine's ANSI
        code page. Both have CRLF line ends."""
        log = (HEAD + box("Yes/No", "Möchten Sie die Installation fortsetzen?")).replace(
            "\n", "\r\n")
        for data in (b"\xef\xbb\xbf" + log.encode("utf-8"), log.encode("cp1252")):
            p = sp.pending_prompt(data)
            self.assertEqual(p.buttons, ("Yes", "No"))
            self.assertEqual(p.text, "Möchten Sie die Installation fortsetzen?")
        answered = (log + entry("User chose No.", 2).replace("\n", "\r\n")).encode("cp1252")
        self.assertIsNone(sp.pending_prompt(b"\xef\xbb\xbf" + answered))

    def test_empty_and_garbage(self):
        self.assertIsNone(sp.pending_prompt(b""))
        self.assertIsNone(sp.pending_prompt(os.urandom(4096).replace(b"Message", b"x")))

    def test_answers_are_normalized(self):
        self.assertEqual(sp.normalize_answer("yes"), "Yes")
        self.assertEqual(sp.normalize_answer(" OK "), "OK")
        with self.assertRaises(ValueError):
            sp.normalize_answer("Maybe")


class LogReaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "setup.log"

    def tearDown(self):
        self.tmp.cleanup()

    def test_truncated_tail_drops_the_clipped_line_and_finds_the_box(self):
        filler = "".join(entry(f"-- File entry -- {i} " + "x" * 50) for i in range(4000))
        self.path.write_text(filler + box("Yes/No", "Keep going?"))
        reader = sp.LogReader(self.path, limit=4096)
        data, base = reader.read()
        self.assertGreater(base, 0)
        self.assertTrue(data.startswith(b"2026-"))
        p = sp.pending_prompt(data, base)
        self.assertEqual(p.buttons, ("Yes", "No"))
        self.assertEqual(p.offset, self.path.read_bytes().rfind(b"2026-11-30 20:19:07.000   M"))

    def test_a_box_whose_header_is_cut_off_is_not_guessed(self):
        self.path.write_text(HEAD + box("OK", *["y" * 80] * 100))
        data, base = sp.LogReader(self.path, limit=2048).read()
        self.assertIsNone(sp.pending_prompt(data, base))

    def test_a_line_still_being_written_is_left_out(self):
        self.path.write_text(HEAD + "2026-11-30 20:19:07.397   Message box (OK")
        data, _base = sp.LogReader(self.path).read()
        self.assertEqual(data, HEAD.encode())

    def test_links_and_replacements_are_not_read(self):
        real = Path(self.tmp.name) / "real.log"
        real.write_text(HEAD + box("OK", "x"))
        self.path.symlink_to(real)
        self.assertIsNone(sp.LogReader(self.path).read())
        self.path.unlink()
        self.path.write_text(HEAD + box("OK", "x"))
        reader = sp.LogReader(self.path)
        self.assertIsNotNone(reader.read())
        os.replace(real, self.path)  # another file in its place
        self.assertIsNone(reader.read())
        self.assertIn("replaced", reader.problem)

    def test_missing_log(self):
        self.assertIsNone(sp.LogReader(self.path).read())


FAKE_XDOTOOL = r"""#!{python}
import os, sys
state = os.environ["FAKE_XDO_STATE"]
with open(os.path.join(state, "argv.txt"), "a") as fh:
    fh.write(" ".join(sys.argv[1:]) + "\n")
args = sys.argv[1:]
mode = open(os.path.join(state, "mode")).read().strip() if os.path.exists(
    os.path.join(state, "mode")) else ""
if args[0] == "search":
    pid = args[args.index("--pid") + 1]
    wins = {{"one": "4242", "two": "4242\n4343", "none": ""}}.get(mode, "4242")
    if (pid == "1234" or mode == "any") and wins:
        print(wins)
        sys.exit(0)
    sys.exit(1)
if args[0] == "getwindowgeometry":
    size = "113x2" if args[1] == "4343" else "420x160"
    print(f"Window {{args[1]}}\n  Position: 10,10 (screen: 0)\n  Geometry: {{size}}")
    sys.exit(0)
if args[0] == "windowactivate" and mode == "noactivate":
    sys.exit(1)
if args[0] == "getwindowfocus":
    if mode == "nofocus":
        sys.exit(1)
    print({{"elsewhere": "5555", "child": "6666", "garbage": "no window"}}.get(mode, "4242"))
    sys.exit(0)
if args[0] == "getwindowpid":
    print({{"5555": "777", "6666": "99999", "4242": "1234"}}.get(args[1], "1"))
    sys.exit(0)
if args[0] == "key":
    log = os.path.join(state, "inno.log")
    if os.path.exists(log):
        answer = {{"Return": "OK", "Escape": "Cancel", "y": "Yes", "n": "No", "r": "Retry",
                   "i": "Ignore", "a": "Abort"}}[args[-1]]
        with open(log, "a") as fh:
            fh.write("2026-11-30 20:19:09.000   User chose " + answer + ".\n")
sys.exit(0)
"""


def fake_xdotool(folder: Path) -> Path:
    bin_dir = folder / "bin"
    bin_dir.mkdir()
    tool = bin_dir / "xdotool"
    tool.write_text(FAKE_XDOTOOL.format(python=sys.executable))
    tool.chmod(0o755)
    return bin_dir


class XdotoolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.bin = fake_xdotool(self.dir)
        self.env = {"PATH": f"{self.bin}:/usr/bin:/bin", "DISPLAY": ":97",
                    "FAKE_XDO_STATE": str(self.dir)}

    def tearDown(self):
        self.tmp.cleanup()

    def argv(self):
        return (self.dir / "argv.txt").read_text().splitlines()

    def test_window_by_pid_then_activate_then_key(self):
        sent = sp.XdoAnswerer(self.env).send("Yes", [1234, 99999])
        self.assertTrue(sent.sent, sent.reason)
        self.assertEqual(sent.window, "4242")
        self.assertEqual(self.argv(), [
            "search --onlyvisible --pid 1234", "getwindowgeometry 4242",
            "search --onlyvisible --pid 99999",
            "windowactivate --sync 4242", "getwindowfocus", "key --clearmodifiers y"])

    def test_focus_on_another_window_of_the_run_is_accepted(self):
        (self.dir / "mode").write_text("child")  # 6666 belongs to pid 99999, one of ours
        sent = sp.XdoAnswerer(self.env).send("Yes", [1234, 99999])
        self.assertTrue(sent.sent, sent.reason)
        self.assertIn("getwindowpid 6666", self.argv())
        self.assertEqual(self.argv()[-1], "key --clearmodifiers y")

    def test_focus_elsewhere_sends_nothing(self):
        (self.dir / "mode").write_text("elsewhere")  # 5555 belongs to pid 777, not ours
        sent = sp.XdoAnswerer(self.env).send("Yes", [1234])
        self.assertFalse(sent.sent)
        self.assertEqual(sent.reason, sp.NO_FOCUS)
        self.assertEqual(sent.window, "4242")
        self.assertIn("getwindowpid 5555", self.argv())
        self.assertFalse(any(a.startswith("key") for a in self.argv()))
        p = sp.pending_prompt((HEAD + box("Yes/No", "Install the extra part?")).encode())
        o = sp.Outcome(p, "Yes", sent)
        rows = sp.outcome_rows(o)
        self.assertEqual(rows[-1], ("The answer was not sent", f"{sp.NO_FOCUS}: Install the "
                                    "extra part?"))

    def test_a_focus_that_cannot_be_read_sends_nothing(self):
        for mode in ("nofocus", "garbage"):
            (self.dir / "argv.txt").unlink(missing_ok=True)
            (self.dir / "mode").write_text(mode)
            sent = sp.XdoAnswerer(self.env).send("OK", [1234])
            self.assertFalse(sent.sent, mode)
            self.assertEqual(sent.reason, sp.NO_FOCUS)
            self.assertIn("getwindowfocus", self.argv())
            self.assertFalse(any(a.startswith(("key", "getwindowpid")) for a in self.argv()))

    def test_each_button_has_its_key(self):
        for button, key in sp.KEYS.items():
            (self.dir / "argv.txt").unlink(missing_ok=True)
            self.assertTrue(sp.XdoAnswerer(self.env).send(button, [1234]).sent)
            self.assertEqual(self.argv()[-1], f"key --clearmodifiers {key}")

    def test_hidden_helper_windows_are_left_out(self):
        (self.dir / "mode").write_text("two")  # 4343 is 113x2, like Inno's loader window
        sent = sp.XdoAnswerer(self.env).send("OK", [1234])
        self.assertTrue(sent.sent)
        self.assertEqual(sent.window, "4242")

    def test_no_window_sends_nothing(self):
        (self.dir / "mode").write_text("none")
        sent = sp.XdoAnswerer(self.env).send("OK", [1234])
        self.assertFalse(sent.sent)
        self.assertIn("not found", sent.reason)
        self.assertFalse(any(a.startswith(("key", "windowactivate")) for a in self.argv()))

    def test_several_windows_send_nothing(self):
        (self.dir / "mode").write_text("one")
        sent = sp.XdoAnswerer(self.env).send("OK", [1234, 1234])  # one pid, one window
        self.assertTrue(sent.sent)
        ans = sp.XdoAnswerer(self.env)
        with mock.patch.object(ans, "windows", return_value=["1", "2"]):
            sent = ans.send("OK", [1234])
        self.assertFalse(sent.sent)
        self.assertIn("2 windows", sent.reason)

    def test_activate_falls_back_to_focus(self):
        (self.dir / "mode").write_text("noactivate")
        sent = sp.XdoAnswerer(self.env).send("No", [1234])
        self.assertTrue(sent.sent)
        self.assertIn("windowfocus --sync 4242", self.argv())

    def test_without_xdotool_or_display(self):
        sent = sp.XdoAnswerer({"PATH": "/nonexistent", "DISPLAY": ":97"}).send("OK", [1])
        self.assertFalse(sent.sent)
        self.assertIn("xdotool is not on PATH", sent.reason)
        sent = sp.XdoAnswerer({"PATH": str(self.bin)}).send("OK", [1])
        self.assertIn("no display", sent.reason)
        self.assertFalse((self.dir / "argv.txt").exists())


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class WatcherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.log = self.dir / "inno.log"
        self.clock = FakeClock()
        self.asked, self.outcomes = [], []

    def tearDown(self):
        self.tmp.cleanup()

    def watcher(self, hook, answerer=None, **kw):
        return sp.PromptWatcher(self.log, hook, lambda: [1234], answerer,
                                on_asked=self.asked.append, on_outcome=self.outcomes.append,
                                clock=self.clock, verify_s=0.5, poll_s=0.01, **kw)

    def settle(self, w):
        if w._helper is not None:
            w._helper.join(5)
        w.tick()

    def test_waits_five_seconds_then_asks_once_and_sends_the_answer(self):
        self.log.write_text(HEAD + box("Yes/No", "Install the extra?"))
        hook_calls = []

        class Answerer:
            def send(s, button, pids):
                with open(self.log, "a") as fh:
                    fh.write(entry(f"User chose {button}.", 900))
                return sp.Sent(True, "pressed", "4242")

            def window_open(s, wid, pids):
                return False

        w = self.watcher(lambda p: hook_calls.append(p) or "Yes", Answerer())
        w.tick()
        self.clock.t = 4.9
        w.tick()
        self.assertEqual(hook_calls, [])
        self.clock.t = 5.0
        w.tick()
        self.assertEqual(len(self.asked), 1)
        self.assertIs(w.pending, self.asked[0])
        self.settle(w)
        self.assertEqual(len(hook_calls), 1)
        o = self.outcomes[-1]
        self.assertEqual((o.answer, o.recorded), ("Yes", "Yes"))
        self.assertIsNone(w.pending)
        self.assertTrue(hook_calls[0].gone.is_set())
        rows = sp.outcome_rows(o)
        self.assertEqual(rows[0][0], "You answered: Yes")
        self.assertIn("User chose Yes", rows[1][1])
        self.clock.t = 60
        w.tick()
        self.assertEqual(len(hook_calls), 1)  # never asked twice

    def test_no_answer_sends_nothing_and_the_box_stays_pending(self):
        self.log.write_text(HEAD + box("OK", FINISHED))
        answerer = mock.Mock()
        w = self.watcher(lambda p: None, answerer)
        w.tick()
        self.clock.t = 6
        w.tick()
        self.settle(w)
        answerer.send.assert_not_called()
        self.assertIsNotNone(w.pending)
        self.assertEqual(sp.waiting_note(w.pending), f"Setup is waiting for an answer: {FINISHED}")
        # answered later in Setup's own window: the pending box is cleared and recorded
        with open(self.log, "a") as fh:
            fh.write(entry("User chose OK.", 999))
        w.tick()
        self.assertIsNone(w.pending)
        self.assertTrue(self.outcomes[-1].elsewhere)
        self.assertEqual(self.outcomes[-1].recorded, "OK")

    def test_box_answered_elsewhere_while_the_hook_waits(self):
        self.log.write_text(HEAD + box("Yes/No", "Go?"))
        release = threading.Event()

        def hook(p):
            p.gone.wait(5)
            release.set()
            return None

        answerer = mock.Mock()
        w = self.watcher(hook, answerer)
        w.tick()
        self.clock.t = 5
        w.tick()
        with open(self.log, "a") as fh:
            fh.write(entry("User chose No.", 500))
        w.tick()
        self.assertTrue(release.wait(5))
        self.assertTrue(self.outcomes[-1].elsewhere)
        answerer.send.assert_not_called()

    def test_an_answer_the_box_does_not_offer_is_not_sent(self):
        self.log.write_text(HEAD + box("OK", "x"))
        answerer = mock.Mock()
        w = self.watcher(lambda p: "Yes", answerer)
        w.tick()
        self.clock.t = 5
        w.tick()
        self.settle(w)
        answerer.send.assert_not_called()
        self.assertIsNone(self.outcomes[-1].answer)

    def test_portable_runs_do_not_send(self):
        self.log.write_text(HEAD + box("OK", "x"))
        answerer = mock.Mock()
        w = self.watcher(lambda p: "OK", answerer, can_answer=False, why_not="portable")
        w.tick()
        self.clock.t = 5
        w.tick()
        self.settle(w)
        answerer.send.assert_not_called()
        rows = sp.outcome_rows(self.outcomes[-1])
        self.assertEqual(rows[1][0], "The answer was not sent")
        self.assertIn("portable", rows[1][1])
        self.assertIn("Setup is waiting for an answer in its own window", rows[1][1])

    def test_sent_but_not_confirmed(self):
        self.log.write_text(HEAD + box("OK", "x"))
        answerer = mock.Mock()
        answerer.send.return_value = sp.Sent(True, "pressed", "4242")
        answerer.window_open.return_value = True
        w = self.watcher(lambda p: "OK", answerer)
        w.tick()
        self.clock.t = 5
        w.tick()
        w._helper.join(5)
        real = time.monotonic
        w.clock = real  # the verification waits in real time (0.5 s here)
        w.tick()
        o = self.outcomes[-1]
        self.assertIsNone(o.recorded)
        self.assertFalse(o.closed)
        self.assertIn("not confirmed", sp.outcome_rows(o)[1][0])
        self.assertIsNotNone(w.pending)


class RunnerTests(unittest.TestCase):
    """execute() with a fake launcher that writes Inno's log and waits for the answer."""

    def run_setup(self, hook, kind="Yes/No", answerer=None, stall=None):
        d = self.tmp.name
        base = Path(d)
        setup = base / "setup.exe"
        setup.write_bytes(INNO)
        env = {"XDG_DATA_HOME": str(base / "data"), "XDG_STATE_HOME": str(base / "state"),
               "HOME": d, "PATH": "/nonexistent"}
        up = plan_unattended("p1", detect(setup), datetime(2026, 11, 30, 20, 0, 0))
        with mock.patch.dict("os.environ", env):
            plan = build_plan(setup, "p1", unattended=up)
        (plan.prefix / "drive_c").mkdir(parents=True)
        log = up.log_path(plan.prefix)
        notes = []

        class Answerer:
            def __init__(s):
                s.calls = []

            def send(s, button, pids):
                s.calls.append((button, list(pids)))
                with open(log, "a") as fh:
                    fh.write(entry(f"User chose {button}.", 900))
                return sp.Sent(True, "pressed", "4242")

            def window_open(s, wid, pids):
                return False

        answerer = answerer or Answerer()

        def fake_run(argv, **kw):
            log.write_text(HEAD + box(kind, "Install the extra part?"))
            end = time.monotonic() + 10
            while time.monotonic() < end and "User chose" not in log.read_text():
                time.sleep(0.02)
            if stall is not None:
                time.sleep(stall)
            return subprocess.CompletedProcess(argv, 0)

        tl = Timeline()
        opts = RunOptions(control=RunControl(), detailed_log=True, on_note=notes.append,
                          on_prompt=hook, prompt_answerer=answerer, prompt_poll_s=0.02,
                          prompt_pending_s=0.1, timeline=tl)
        res = execute(plan, "wine", env, run=fake_run, options=opts)
        events = [json.loads(ln) for ln in
                  Path(str(res.log_path)[:-4] + ".events.jsonl").read_text().splitlines()]
        rows = [f"{e.kind}: {e.what} | {e.why}" for e in tl._entries]
        return res, answerer, notes, events, rows

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def test_the_users_answer_reaches_setup_and_the_timeline(self):
        res, answerer, notes, events, rows = self.run_setup(lambda p: "No")
        self.assertEqual(res.status, 0)
        self.assertEqual([c[0] for c in answerer.calls], ["No"])
        self.assertIn("prompt: Setup asked: Install the extra part? | a message box (Yes/No) "
                      "in Setup's own window, read from Setup's log", rows)
        self.assertIn("prompt: You answered: No | your answer", rows)
        self.assertTrue(any(r.startswith("prompt: Sent No to Setup's window | Setup's log: "
                                         "User chose No") for r in rows), rows)
        asked = next(e for e in events if e["event"] == "setup_prompt")
        self.assertEqual(asked["buttons"], "Yes/No")
        result = next(e for e in events if e["event"] == "setup_prompt_result")
        self.assertEqual((result["answer"], result["sent"], result["recorded"]),
                         ("No", True, "No"))
        self.assertTrue(any(n.startswith("You answered: No") for n in notes), notes)

    def test_without_a_hook_the_box_is_only_reported(self):
        class Never:
            def send(s, *a):
                raise AssertionError("nothing may be sent without an answer")

        # The fake Setup waits for "User chose": a click in Setup's own window is simulated
        # a moment after the hook gave no answer.
        notes_seen = threading.Event()

        def hook(p):
            notes_seen.set()
            log = Path(self.tmp.name) / "data" / "gitfurl" / "prefixes" / "p1" / "drive_c"
            target = next(log.glob("gitfurl-setup-*.log"))

            def click():  # later, the user clicks in Setup's own window
                with open(target, "a") as fh:
                    fh.write(entry("User chose Yes.", 950))

            threading.Timer(0.2, click).start()
            return None

        res, _a, notes, events, rows = self.run_setup(hook, answerer=Never(), stall=0.5)
        self.assertTrue(notes_seen.is_set())
        self.assertIn("prompt: No answer given | the box still waits in Setup's own window; "
                      "answer it there or press Stop", rows)
        self.assertTrue(any("answered in Setup's own window" in r for r in rows), rows)

    def test_a_stall_while_a_box_waits_says_so_instead_of_possibly_stalled(self):
        from gitfurl.progress import Sample

        d = Path(self.tmp.name)
        setup = d / "setup.exe"
        setup.write_bytes(INNO)
        env = {"XDG_DATA_HOME": str(d / "data"), "XDG_STATE_HOME": str(d / "state"),
               "HOME": str(d), "PATH": "/nonexistent"}
        up = plan_unattended("p1", detect(setup), datetime(2026, 11, 30, 20, 0, 0))
        with mock.patch.dict("os.environ", env):
            plan = build_plan(setup, "p1", unattended=up)
        (plan.prefix / "drive_c").mkdir(parents=True)
        log = up.log_path(plan.prefix)
        notes = []
        clock = FakeClock()
        samples = []

        class Monitor:
            def __init__(s, installer, prefix, on_sample, *a, **k):
                s.on_sample = on_sample

            def start(s):
                samples.append(s)

            def stop(s):
                return Sample(0, 0, 0, 0, 0.0)

        def fake_run(argv, **kw):
            log.write_text(HEAD + box("OK", FINISHED))
            end = time.monotonic() + 5
            while time.monotonic() < end and not notes:
                time.sleep(0.02)  # the watcher reports the box first
            m = samples[0]
            for t in (0, 700):
                clock.t = t
                m.on_sample(Sample(t, 0, 0, 0, 0.0, procs=3, cpu_pct=0.0))
            return subprocess.CompletedProcess(argv, 0)

        tl = Timeline()
        opts = RunOptions(control=RunControl(), on_note=notes.append, stall_after_s=600,
                          clock=clock, prompt_poll_s=0.02, prompt_pending_s=0.0, timeline=tl,
                          prompt_answerer=mock.Mock(), window_list=lambda *a, **k: [])
        with mock.patch("gitfurl.runner.ProgressMonitor", Monitor):
            execute(plan, "wine", env, run=fake_run, options=opts)
        self.assertFalse(any("possibly stalled" in n for n in notes), notes)
        self.assertTrue(any(n.startswith(f"Setup is waiting for an answer: {FINISHED} "
                                         "(quiet for") for n in notes), notes)
        rows = [f"{e.kind}: {e.what} | {e.why}" for e in tl._entries]
        self.assertIn(f"stall: Setup is waiting for an answer | {FINISHED}", rows)

    def test_run_pids_leave_wine_background_processes_out(self):
        from gitfurl import runner

        with tempfile.TemporaryDirectory() as proc:
            for pid, name, pgid in ((10, "Setup.tmp", 7), (11, "wineserver", 7),
                                    (12, "explorer.exe", 7), (13, "bash", 99)):
                os.makedirs(f"{proc}/{pid}")
                stat_line = f"{pid} ({name}) S 1 {pgid} {pgid} 0 -1 0 0 0 0 0 1 1 0 0 20 0 1 0 " \
                            "0 0 100 0"
                Path(f"{proc}/{pid}/stat").write_text(stat_line)
                Path(f"{proc}/{pid}/environ").write_bytes(b"A=1\0")
            control = mock.Mock(group_id=lambda: 7)
            self.assertEqual(runner._run_pids(control, Path("/p"), proc), [10])


class PayloadClosedTests(unittest.TestCase):
    """The payload read stays at the last position seen once Setup closes its archives
    (the run of 2026-11-30 fell from 62.23 GB back to "0.00 GB")."""

    def test_last_position_is_kept_after_the_file_is_closed(self):
        from gitfurl.progress import ProgressMonitor

        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as proc:
            setup = Path(d) / "setup.exe"
            setup.write_bytes(b"x")
            payload = Path(d) / "Setup-1.bin"
            payload.write_bytes(b"x" * (3 << 20))
            prefix = Path(d) / "prefix"
            prefix.mkdir()
            fd_dir, info = Path(proc) / "50" / "fd", Path(proc) / "50" / "fdinfo"
            fd_dir.mkdir(parents=True)
            info.mkdir()
            (fd_dir / "9").symlink_to(payload)
            m = ProgressMonitor(setup, prefix, lambda s: None, proc_root=proc)
            (info / "9").write_text("pos:\t1048576\nflags:\t0\n")
            first = m.sample()
            (info / "9").write_text(f"pos:\t{3 << 20}\nflags:\t0\n")
            done = m.sample()
            self.assertEqual(done.read_bytes, 3 << 20)
            self.assertFalse(done.payload_closed)
            (fd_dir / "9").unlink()  # Setup closed the archive
            (info / "9").unlink()
            closed = m.sample()
        self.assertEqual(first.read_bytes, 1 << 20)
        self.assertEqual(closed.read_bytes, 3 << 20)
        self.assertTrue(closed.payload_closed)
        self.assertEqual(closed.rate_bps, 0.0)
        self.assertIn("(100.0%)", closed.line())
        self.assertIn("the payload files are closed now (last position seen)", closed.line())
        self.assertNotIn("left (estimate)", closed.line())


class DoctorTests(unittest.TestCase):
    def test_xdotool_is_listed_as_optional_and_previewed_when_missing(self):
        from gitfurl import doctor

        missing = doctor.ToolReport("xdotool", None, None, "not found on PATH")
        found = doctor.ToolReport("wine", "/bin/wine", "wine-9.0", None)
        base = {"platform": "Linux", "wine": found, "bwrap": found, "umu": found,
                "innoextract": found, "xdotool": missing}
        with mock.patch.object(doctor.shutil, "which", return_value="/usr/bin/apt-get"), \
                mock.patch.object(doctor.platform, "freedesktop_os_release",
                                  return_value={"ID": "debian"}):
            text = doctor.format_report(base)
            self.assertEqual(doctor.dependency_previews(base), (
                ("optional: send your answers to Setup's own message boxes",
                 "apt-get --simulate install xdotool"),))
        self.assertIn("xdotool: unavailable (not found on PATH) (optional, to send your answer "
                      "to a message box Setup shows in an unattended run)", text)
        with mock.patch.object(doctor, "probe_tool", side_effect=lambda n, a: missing), \
                mock.patch.object(doctor, "probe_tkinter", return_value=found), \
                mock.patch.object(doctor, "memory_limit_report", return_value="x"), \
                mock.patch.object(doctor, "native_decoders", return_value="x"):
            self.assertIn("xdotool", doctor.run_doctor())


if __name__ == "__main__":
    unittest.main()
