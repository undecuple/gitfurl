"""The Qt booklet window's games folder, Setup's message boxes and Install folder, offscreen
(or under xvfb-run -a). Synthetic installers and folders only; no Wine, no real installer,
nothing is started: the Wine route's run is a fake that only calls the run's on_prompt hook.
Skipped when PySide6 is not installed."""

import json
import os
import threading
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtWidgets import QLabel
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    from test_qt_window import QtBase, texts, wait_for
except ImportError:  # python -m unittest tests.test_qt_features
    from tests.test_qt_window import QtBase, texts, wait_for

from gitfurl import gamesfolder, planview
from gitfurl.qt import window as qw
from gitfurl.qt.prompt import SetupAsksDialog
from gitfurl.runner import ExecResult
from gitfurl.setupprompt import Prompt


def setUpModule():
    qw.application()


class GamesBase(QtBase):
    """A synthetic ext4 drive under the test folder (the mount table is a file here)."""

    def setUp(self):
        super().setUp()
        self.drive = self.base / "drive"
        self.games = self.drive / "games"
        self.games.mkdir(parents=True, mode=0o700)
        mountinfo = self.base / "mountinfo"
        mountinfo.write_text(
            "22 1 0:21 / / rw,relatime shared:1 - btrfs /dev/nvme0n1p2 rw\n"
            f"40 22 8:17 / {self.drive} rw,relatime shared:9 - ext4 /dev/sdb1 rw\n")
        for patcher in (mock.patch.object(gamesfolder, "MOUNTINFO", mountinfo),
                        mock.patch.object(gamesfolder, "SYSFS_BLOCK", self.base / "no-sysfs")):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.told: list[tuple[str, str]] = []
        self.win.notice = lambda title, lead, text="": self.told.append((title, lead))
        self.page = self.win.settings
        self.page.tell = lambda title, text: self.told.append((title, text))
        self.picked = ""
        self.page.choose_dir = lambda _parent, _start: self.picked
        self.defaults = self.config / "gitfurl" / "install-defaults.json"

    def save_games(self, folder):
        self.picked = str(folder)
        self.page.games_btns["Choose..."].click()
        self.page.games_btns["Save"].click()


class GamesFolderSettingsTests(GamesBase):
    def test_row_has_the_three_buttons_and_save_waits_for_a_choice(self):
        on_page = " ".join(texts(self.page.widget))
        for word in ("Where games go", planview.GAMES_TITLE, planview.GAMES_NOTE, "Now: "):
            self.assertIn(word, on_page)
        self.assertEqual(list(self.page.games_btns), ["Choose...", "Use the default", "Save"])
        self.assertFalse(self.page.games_btns["Save"].isEnabled())
        self.assertIn("(the default)", self.page.games_now.text())
        self.assertFalse(self.defaults.exists())

    def test_choose_check_then_save_writes_only_the_games_folder(self):
        self.picked = str(self.games)
        self.page.games_btns["Choose..."].click()
        check = self.page.games_check.text()
        self.assertIn("can hold games", check)
        self.assertIn("ext4", check)
        self.assertIn("Press Save to use this folder.", check)
        self.assertTrue(self.page.games_btns["Save"].isEnabled())
        self.assertFalse(self.defaults.exists())  # nothing written before Save
        self.page.games_btns["Save"].click()
        self.assertEqual(json.loads(self.defaults.read_text())["games_folder"], str(self.games))
        self.assertEqual(self.told[-1][0], "Games folder")
        self.assertTrue(self.told[-1][1].startswith("Saved. New prefixes go to "), self.told)
        self.assertIn("(chosen here)", self.page.games_now.text())
        self.assertFalse(self.page.games_btns["Save"].isEnabled())
        # the Build page names the folder, and new prefixes go there
        self.assertEqual(self.win.games_note.text(), "Games folder: ~/drive/games.")  # HOME=base
        self.win.set_installer(str(self.setup))
        self.assertTrue(any(str(self.games) in ln for ln in planview.plan_lines(
            self.games / self.win.page.prefix)))

    def test_a_refused_folder_cannot_be_saved(self):
        self.picked = str(self.base)  # the home folder itself
        self.page.games_btns["Choose..."].click()
        self.assertIn("cannot be used", self.page.games_check.text())
        self.assertEqual(self.page.games_check.property("state"), "error")
        self.assertFalse(self.page.games_btns["Save"].isEnabled())
        self.page.games_btns["Save"].click()
        self.assertFalse(self.defaults.exists())

    def test_use_the_default_clears_the_saved_folder(self):
        self.save_games(self.games)
        self.page.games_btns["Use the default"].click()
        self.assertIn("New prefixes will go to the default folder",
                      self.page.games_check.text())
        self.page.games_btns["Save"].click()
        self.assertNotIn("games_folder", json.loads(self.defaults.read_text()))
        self.assertIn("(the default)", self.page.games_now.text())
        self.assertEqual(self.win.games_note.text(), "")

    def test_nothing_changes_during_a_run(self):
        self.win.run = {"notes": []}
        self.addCleanup(setattr, self.win, "run", None)
        self.picked = str(self.games)
        self.page.games_btns["Choose..."].click()
        self.assertEqual(self.page.games_check.text(), "")


class GamesFolderBlockedTests(GamesBase):
    def setUp(self):
        super().setUp()
        self.save_games(self.games)
        self.games.rmdir()  # the drive is gone

    def test_build_refuses_with_the_blocked_message(self):
        self.win.set_installer(str(self.setup))
        with mock.patch("gitfurl.route.perform_native", side_effect=AssertionError("ran")):
            self.win.install_clicked()
        title, text = self.told[-1]
        self.assertEqual(title, "Games folder")
        self.assertEqual(text, f"{gamesfolder.blocked()}\n\nNothing was run.")
        self.assertIn("cannot be used now", text)
        self.assertIsNone(self.win.run)
        self.assertEqual(self.seen, [])  # no approval was asked for

    def test_build_and_history_pages_show_the_note(self):
        self.win.show_page("build")
        note = self.win.games_note.text()
        self.assertIn("The games folder saved in Settings", note)
        self.assertIn("cannot be used now", note)
        self.assertTrue(self.win.games_note.isVisibleTo(self.win))
        self.win.show_page("history")
        self.assertEqual(self.win.history.games_note.text(), note)
        self.assertFalse(self.win.history.games_note.isHidden())


class Relay(QObject):
    """Stands in for the run's worker signal: emitted on another thread, received on the
    window's thread."""

    sample = Signal(object)


class SetupAsksTests(QtBase):
    def ask_on_a_helper_thread(self, prompt):
        relay = Relay()
        relay.sample.connect(self.win._sample)
        self.win.run = {"notes": []}
        self.addCleanup(setattr, self.win, "run", None)
        out = {}
        bridge = planview.PromptBridge(relay.sample.emit, wait_s=0.05)
        t = threading.Thread(target=lambda: out.setdefault("answer", bridge(prompt)))
        t.start()
        wait_for(lambda: self.win.asks)
        return self.win.asks[-1], t, out

    def test_answer_goes_back_through_the_bridge(self):
        p = Prompt(100, "Yes/No/Cancel", ("Yes", "No", "Cancel"),
                   "Install the extra part?\nIt needs 2 GB.")
        dialog, t, out = self.ask_on_a_helper_thread(p)
        self.assertEqual(dialog.windowTitle(), "Setup asks")
        self.assertFalse(dialog.isModal())
        on = [w.text() for w in dialog.findChildren(QLabel)]
        self.assertIn("Setup asks:", on)
        self.assertIn(p.text, on)
        self.assertIn(planview.PROMPT_SENT_NOTE, on)
        self.assertEqual(list(dialog.buttons), ["Yes", "No", "Cancel"])
        for b in dialog.buttons.values():  # Enter answers nothing
            self.assertFalse(b.isDefault())
            self.assertFalse(b.autoDefault())
        self.assertIn("Setup asks: Install the extra part? It needs 2 GB.",
                      self.win.stage_line.text())
        self.assertTrue(t.is_alive())  # waits for you: nothing is answered on its own
        dialog.buttons["No"].click()
        t.join(5)
        self.assertEqual(out["answer"], "No")
        self.assertFalse(dialog.isVisible())

    def test_closing_or_a_box_that_went_away_sends_nothing(self):
        dialog, t, out = self.ask_on_a_helper_thread(Prompt(1, "OK", ("OK",), "Done."))
        dialog.close()
        t.join(5)
        self.assertIsNone(out["answer"])
        p = Prompt(2, "Yes/No", ("Yes", "No"), "Again?")
        dialog, t, out = self.ask_on_a_helper_thread(p)
        p.gone.set()  # answered in Setup's own window
        wait_for(lambda: not dialog.isVisible())
        t.join(5)
        self.assertIsNone(out["answer"])

    def test_a_box_gitfurl_cannot_press_says_so(self):
        answers = []
        dialog = SetupAsksDialog(self.win, Prompt(3, "Abort/Ignore", (), "Odd."), answers.append)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.buttons, {})
        self.assertTrue(any("cannot press this box's buttons (Abort/Ignore)" in w.text()
                            for w in dialog.findChildren(QLabel)))
        dialog.reject()
        self.assertEqual(answers, [None])

    def test_wine_run_passes_the_bridge_and_shows_each_box(self):
        self.win.opts.setup_instead = True
        self.win.opts.unattended = True
        self.win.set_installer(str(self.setup))
        self.assertTrue(self.win.page.ready, self.win.page.problems)
        hooks, results, release = [], [], threading.Event()
        log = self.base / "fake.log"

        def fake_run_tracked(plan, tool, create, track, env=None, run=None, options=None):
            hooks.append((plan, options.on_prompt))
            results.append(options.on_prompt(Prompt(5, "Yes/No", ("Yes", "No"), "Go on?")))
            release.wait(30)
            return ExecResult(0, log, exit_status=0)

        self.answer = True
        with mock.patch("gitfurl.runner.run_tracked", fake_run_tracked):
            self.win.install_clicked()
            wait_for(lambda: self.win.asks)
            plan, hook = hooks[0]
            self.assertIsInstance(hook, planview.PromptBridge)
            self.assertIsNotNone(plan.unattended)
            self.win.asks[-1].buttons["Yes"].click()
            wait_for(lambda: results)
            self.assertEqual(results, ["Yes"])
            release.set()
            wait_for(lambda: self.win.run is None)
        self.assertIn("Setup was told to install into Games/name-game", self.win.where.text())


class InstallFolderTests(QtBase):
    def test_wine_route_passes_the_folder_to_setup(self):
        self.win.opts.setup_instead = True
        self.win.opts.destination = "C:\\Spiele\\Mein Spiel"
        self.win.set_installer(str(self.setup))
        page = self.win.page
        self.assertEqual(page.route, "wine")
        self.assertTrue(page.ready, page.problems)
        self.assertEqual(self.needed()[-1], "→ Spiele/Mein Spiel (suggested to Setup)")
        self.assertTrue(self.win.dest_wine.isVisibleTo(self.win.advanced.widget()))
        with mock.patch("gitfurl.runner.run_tracked", side_effect=AssertionError("ran")):
            self.win.install_clicked()
        full = self.seen[-1].plan.details.toPlainText()
        self.assertIn("/DIR=C:\\Spiele\\Mein Spiel", full)
        self.assertIn("install folder: C:\\Spiele\\Mein Spiel", full)
        self.assertIsNone(self.win.run)

    def test_unattended_uses_the_folder_and_asks_about_message_boxes(self):
        self.win.opts.setup_instead = True
        self.win.opts.unattended = True
        self.win.opts.destination = "C:\\Spiele\\X"
        self.win.set_installer(str(self.setup))
        self.assertEqual(self.needed()[-1], "→ Spiele/X")
        self.assertIn("without its windows and takes its own default answers",
                      self.win.page.summary)
        self.assertNotIn("chosen here", self.win.page.summary)  # no Setup-choices card here
        self.assertIn("without its own windows", self.win.how.text())
        self.win.install_clicked()
        full = self.seen[-1].plan.details.toPlainText()
        self.assertIn("/VERYSILENT", full)
        self.assertIn("/DIR=C:\\Spiele\\X", full)
        self.assertIn(planview.PROMPT_PLAN_LINE.split(" (")[0], full)

    def test_an_existing_folder_or_a_non_inno_installer_is_refused(self):
        self.make_prefix()
        (self.prefix / "drive_c" / "Spiele" / "X").mkdir(parents=True)
        self.win.opts.setup_instead = True
        self.win.opts.existing_prefix = "p1"
        self.win.opts.destination = "C:\\Spiele\\X"
        self.win.set_installer(str(self.setup))
        self.assertFalse(self.win.install.isEnabled())
        self.assertTrue(any("exists" in p for p in self.win.page.problems),
                        self.win.page.problems)
        other = self.base / "other" / "setup.exe"
        other.parent.mkdir()
        other.write_bytes(b"MZ" + bytes(4094))
        self.win.opts.existing_prefix = ""
        self.win.set_installer(str(other))
        problems = " ".join(self.win.page.problems)
        self.assertIn("only works with Inno Setup", problems)
        self.assertFalse(self.win.install.isEnabled())

    def test_native_route_unpacks_into_the_folder(self):
        self.win.opts.destination = "C:\\Spiele\\Y"
        self.win.set_installer(str(self.setup))
        self.assertEqual(self.win.page.route, "native")
        self.assertEqual(self.needed()[-1], "→ Spiele/Y")
        self.assertFalse(self.win.dest_wine.isVisibleTo(self.win.advanced.widget()))
        self.assertEqual(Path(self.win.page.choice.extract.target), Path("C:\\Spiele\\Y"))
