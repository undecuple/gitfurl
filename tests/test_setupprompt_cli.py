"""The command line and Setup's own message boxes, end to end with fakes only: a fake `wine`
(a Python script that writes an Inno Setup log with a message box and waits until the log
records an answer) and a fake `xdotool` (records its argv; its `key` appends Inno's
"User chose" line). One run under a pseudo-terminal (the question is asked there), one with
--setup-answer and no terminal, one with neither. No Wine, no installer, no display."""

import os
import select
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from test_setupprompt import FAKE_XDOTOOL, INNO

ROOT = Path(__file__).resolve().parent.parent

FAKE_WINE = r"""#!{python}
import os, sys, time
args = sys.argv[1:]
if "wineboot" in args or "--version" in args:
    print("wine-9.0")
    sys.exit(0)
name = next(a for a in args if a.startswith("/LOG=")).split("\\")[-1]
log = os.path.join(os.environ["WINEPREFIX"], "drive_c", name)
stamp = "2026-11-30 20:19:07.397   "
with open(log, "w") as fh:
    fh.write(stamp + "Installation process succeeded.\n")
    fh.write(stamp + "Message box (Yes/No/Cancel):\n")
    fh.write(" " * 26 + "Install the extra part?\n")
state = os.environ["FAKE_XDO_STATE"]
os.symlink(log, os.path.join(state, "inno.log"))
end = time.monotonic() + float(os.environ.get("FAKE_WAIT", "30"))
while time.monotonic() < end:
    if "User chose" in open(log).read():
        break
    time.sleep(0.05)
sys.exit(0)
"""


class CliPromptTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        for name, text in (("wine", FAKE_WINE), ("xdotool", FAKE_XDOTOOL)):
            tool = self.bin / name
            tool.write_text(text.format(python=sys.executable))
            tool.chmod(0o755)
        (self.dir / "mode").write_text("any")
        self.setup = self.dir / "setup.exe"
        self.setup.write_bytes(INNO)
        prefix = self.dir / "data" / "gitfurl" / "prefixes" / "p1"
        (prefix / "drive_c").mkdir(parents=True)
        self.env = {"PATH": f"{self.bin}:/usr/bin:/bin", "HOME": str(self.dir),
                    "XDG_DATA_HOME": str(self.dir / "data"),
                    "XDG_STATE_HOME": str(self.dir / "state"),
                    "XDG_CONFIG_HOME": str(self.dir / "config"), "DISPLAY": ":97",
                    "FAKE_XDO_STATE": str(self.dir), "PYTHONPATH": str(ROOT / "src"),
                    "LANG": "C.UTF-8"}

    def tearDown(self):
        self.tmp.cleanup()

    def argv(self, *extra):
        return [sys.executable, "-m", "gitfurl", "cli", "install", str(self.setup),
                "--prefix", "p1", "--yes", "--unattended", "--no-memory-limit", *extra]

    def xdo(self) -> list[str]:
        path = self.dir / "argv.txt"
        return path.read_text().splitlines() if path.exists() else []

    def timeline(self) -> str:
        return next((self.dir / "state" / "gitfurl" / "logs").glob("p1-*.timeline.txt")) \
            .read_text()

    def run_piped(self, *extra, wait="30"):
        proc = subprocess.run(self.argv(*extra), env={**self.env, "FAKE_WAIT": wait},
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=90, start_new_session=True)
        return proc.returncode, proc.stdout + proc.stderr

    def test_setup_answer_is_used_and_logged(self):
        code, out = self.run_piped("--setup-answer", "no")
        self.assertEqual(code, 0, out[-3000:])
        self.assertIn("they are answered in order with No (--setup-answer)", out)
        self.assertIn("Setup asks: Install the extra part?", out)
        self.assertIn("[1] Yes", out)
        self.assertIn("[3] Cancel", out)
        self.assertIn("[note] answering No (from --setup-answer)", out)
        self.assertIn("You answered: No (your answer); Sent No to Setup's window (Setup's "
                      "log: User chose No)", out)
        xdo = self.xdo()
        self.assertTrue(any(a.startswith("search --onlyvisible --pid ") for a in xdo), xdo)
        self.assertIn("windowactivate --sync 4242", xdo)
        self.assertEqual(xdo[-1], "key --clearmodifiers n")
        tl = self.timeline()
        self.assertIn("Setup asked: Install the extra part?", tl)
        self.assertIn("You answered: No", tl)

    def test_setup_answer_that_does_not_fit_is_not_sent(self):
        code, out = self.run_piped("--setup-answer", "retry", wait="8")
        self.assertIn("--setup-answer Retry is not one of this box's answers", out)
        self.assertFalse(any(a.startswith("key") for a in self.xdo()))

    def test_without_terminal_or_answer_it_is_only_reported(self):
        code, out = self.run_piped(wait="8")
        self.assertIn("gitfurl only reports them", out)
        self.assertIn("[note] Setup is waiting for an answer: Install the extra part?", out)
        self.assertFalse(any(a.startswith("key") for a in self.xdo()))
        self.assertIn("Setup asked: Install the extra part?", self.timeline())

    def test_setup_answer_needs_unattended_and_a_known_button(self):
        argv = [a for a in self.argv("--setup-answer", "ok") if a != "--unattended"]
        proc = subprocess.run(argv, env=self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("--setup-answer needs --unattended", proc.stderr)
        proc = subprocess.run(self.argv("--setup-answer", "maybe"), env=self.env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=60)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("not a message box answer", proc.stderr)
        self.assertEqual(self.xdo(), [])

    def test_the_question_is_asked_on_a_terminal(self):
        import pty

        fd, slave = pty.openpty()  # gitfurl's stdin and stdout are the pseudo-terminal
        proc = subprocess.Popen(self.argv(), env=self.env, stdin=slave, stdout=slave,
                                stderr=slave, start_new_session=True)
        os.close(slave)
        out = b""
        answered = False
        end = time.monotonic() + 60
        try:
            while time.monotonic() < end:
                ready, _w, _x = select.select([fd], [], [], 0.2)
                if ready:
                    try:
                        chunk = os.read(fd, 4096)
                    except OSError:
                        break
                    if not chunk:
                        break
                    out += chunk
                if not answered and b"Your answer (1-3 or its name): " in out:
                    os.write(fd, b"maybe\n")  # not an answer: asked again
                    time.sleep(0.3)
                    os.write(fd, b"2\n")
                    answered = True
            code = proc.wait(timeout=30)
        finally:
            if proc.poll() is None:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
            os.close(fd)
        text = out.decode("utf-8", errors="replace")
        self.assertEqual(code, 0, text[-3000:])
        self.assertIn("gitfurl asks you here", text)
        self.assertIn("Setup asks: Install the extra part?", text)
        self.assertIn("type a number from 1 to 3", text)
        self.assertIn("You answered: No", text)
        self.assertEqual(self.xdo()[-1], "key --clearmodifiers n")
        self.assertIn("You answered: No", self.timeline())


if __name__ == "__main__":
    unittest.main()
