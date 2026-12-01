"""The window's "Setup asks" dialog under Xvfb (tests/gui_prompt_driver.py): the real hook,
update queue, poll() and dialog; only the outside is patched. Skipped when xvfb-run or
tkinter is missing."""
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


class GuiPromptTests(unittest.TestCase):
    def run_scenario(self, name):
        if shutil.which("xvfb-run") is None:
            self.skipTest("xvfb-run not available")
        try:
            import tkinter  # noqa: F401
        except ImportError:
            self.skipTest("tkinter not installed")
        with tempfile.TemporaryDirectory() as home:
            bin_dir = Path(home) / "bin"
            bin_dir.mkdir()
            fake_wine = bin_dir / "wine"
            fake_wine.write_text("#!/bin/sh\necho wine-9.0\n")
            fake_wine.chmod(0o755)
            installer = Path(home) / "setup.exe"
            installer.write_bytes(b"not a real installer")
            env = {**os.environ, "PYTHONPATH": f"{HERE.parent / 'src'}:{HERE}", "HOME": home,
                   "XDG_DATA_HOME": home + "/d", "XDG_STATE_HOME": home + "/s",
                   "XDG_CONFIG_HOME": home + "/c", "PATH": f"{bin_dir}:{os.environ['PATH']}"}
            env.pop("PROTONPATH", None)
            proc = subprocess.Popen(
                ["xvfb-run", "-a", sys.executable, str(HERE / "gui_prompt_driver.py"), name,
                 str(installer)],
                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                start_new_session=True)
            try:
                out, err = proc.communicate(timeout=90)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.communicate()
                self.fail("GUI scenario timed out")
        self.assertEqual(proc.returncode, 0, (out + err)[-2000:])
        self.assertIn(f"OK {name}", out)

    def test_the_users_button_is_the_answer(self):
        self.run_scenario("answer")

    def test_closing_the_dialog_answers_nothing(self):
        self.run_scenario("close")


if __name__ == "__main__":
    unittest.main()
