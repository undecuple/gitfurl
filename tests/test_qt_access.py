"""The booklet window from the keyboard and for screen readers, offscreen: the shortcuts (and
that Ctrl+Return still opens the approval), Return never approving a dialog, the tab order and
the first control of each page, the focus moving to the result when a run ends, a visible
focus ring, and an accessible name on every control that takes the focus. Synthetic installers,
prefixes and logs only; the one run is the native unpack of synthetic archives. No screen
reader runs here: the names are read through Qt's accessibility interface. Skipped when PySide6
is not installed."""

import os
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QAccessible, QColor
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QWidget
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    import inno_writer as iw
    from history_fixtures import make_runs
    from test_qt_window import QtBase, wait_for
except ImportError:  # python -m unittest tests.test_qt_access
    from tests import inno_writer as iw
    from tests.history_fixtures import make_runs
    from tests.test_qt_window import QtBase, wait_for

from gitfurl import planview, theme
from gitfurl.qt import access
from gitfurl.qt import window as qw
from gitfurl.qt.blocks import BlockBand, KnobBlock
from gitfurl.qt.checkdialog import CheckDialog
from gitfurl.qt.house import HouseView
from gitfurl.qt.prompt import SetupAsksDialog
from gitfurl.qt.support import SupportDialog
from gitfurl.setupprompt import Prompt


def setUpModule():
    qw.application()


def unnamed(root: QWidget) -> list[str]:
    """Every widget in `root` that takes the keyboard focus but has no accessible name."""
    found = []
    for w in [root, *root.findChildren(QWidget)]:
        if not w.focusPolicy() & Qt.TabFocus or w.window() is not root.window():
            continue  # a combo box's popup list is a window of its own, not in the Tab order
        if not access.accessible_text(w).strip():
            found.append(f"{type(w).__name__} {w.objectName()!r}")
    return found


def press_return(dialog: QDialog, focus: QWidget | None = None) -> int:
    """Show `dialog` without its own event loop, press Return (on `focus`, else on what has
    the focus) and give its result."""
    dialog.setModal(False)
    dialog.show()
    QTest.qWait(10)
    target = focus or dialog.focusWidget() or dialog
    if focus is not None:
        focus.setFocus()
    QTest.keyClick(target, Qt.Key_Return)
    QTest.qWait(10)
    result = dialog.result()
    dialog.close()
    return result


class AccessBase(QtBase):
    def setUp(self):
        super().setUp()
        self.win.show()
        self.win.raise_()
        self.win.activateWindow()
        QTest.qWaitForWindowActive(self.win)

    def key(self, key, mods=Qt.NoModifier, widget=None):
        QTest.keyClick(widget or self.win, key, mods)
        QTest.qWait(10)

    def with_tasks(self):
        """An Inno Setup installer that asks for tasks: step 2b shows its answers."""
        spec = iw.Spec(tasks=[("desktopicon", 0), ("quicklaunch", 2)])
        self.setup.write_bytes(iw.build(spec)[0])


class ShortcutTests(AccessBase):
    def test_ctrl_o_chooses_an_installer(self):
        with mock.patch.object(self.win, "choose_installer") as choose:
            self.win.show_page("settings")
            self.key(Qt.Key_O, Qt.ControlModifier)
        choose.assert_called_once()
        self.assertEqual(self.win.current_page, "build")

    def test_ctrl_return_opens_the_approval_and_never_skips_it(self):
        self.win.set_installer(str(self.setup))
        self.win.show_page("history")
        with mock.patch("gitfurl.route.perform_native", side_effect=AssertionError("ran")):
            self.key(Qt.Key_Return, Qt.ControlModifier)
        self.assertEqual(self.win.current_page, "build")
        self.assertEqual([d.windowTitle() for d in self.seen], ["Install this game?"])
        self.assertIsNone(self.win.run)  # the approval was declined: nothing started
        self.seen.clear()
        with mock.patch("gitfurl.route.perform_native", side_effect=AssertionError("ran")):
            self.key(Qt.Key_Enter, Qt.ControlModifier)
        self.assertEqual([d.windowTitle() for d in self.seen], ["Install this game?"])

    def test_ctrl_return_does_nothing_while_build_it_is_off(self):
        self.assertFalse(self.win.install.isEnabled())  # no installer yet
        self.key(Qt.Key_Return, Qt.ControlModifier)
        self.assertEqual(self.seen, [])
        self.win.set_installer(str(self.setup))
        self.win.run = {"page": self.win.page}  # a run goes on
        self.addCleanup(setattr, self.win, "run", None)
        self.key(Qt.Key_Return, Qt.ControlModifier)
        self.assertEqual(self.seen, [])

    def test_ctrl_1_to_4_switch_pages(self):
        for key, page in ((Qt.Key_2, "library"), (Qt.Key_3, "history"),
                          (Qt.Key_4, "settings"), (Qt.Key_1, "build")):
            self.key(key, Qt.ControlModifier)
            self.assertEqual(self.win.current_page, page)

    def test_f1_shows_the_shortcut_list_in_a_fixed_size_dialog(self):
        self.key(Qt.Key_F1)
        dialog = self.seen[-1]
        self.assertEqual(dialog.windowTitle(), "Keyboard shortcuts")
        self.assertEqual(dialog.minimumSize(), dialog.maximumSize())
        text = dialog.box.toPlainText()
        for what, key in planview.BOOKLET_SHORTCUTS.items():
            if what not in ("library", "history", "settings"):  # "Ctrl+1 ... Ctrl+4"
                self.assertIn(key, text)
        for line in ("Ctrl+Return", "Ctrl+L", "Esc", "Enter alone never approves"):
            self.assertIn(line, text)

    def test_help_menu(self):
        acts = self.win.menu_actions
        self.assertEqual([a.text() for a in self.win.help_menu.actions()],
                         ["Keyboard shortcuts", "About gitfurl"])
        self.assertEqual(acts["keys"].shortcut().toString(), "F1")
        self.assertEqual(acts["log"].shortcut().toString(), "Ctrl+L")

    def test_tooltips_name_the_keys(self):
        self.assertIn("Ctrl+O", self.win.choose.toolTip())
        self.assertIn("Ctrl+Return", self.win.install.toolTip())
        for key, n in (("build", 1), ("library", 2), ("history", 3), ("settings", 4)):
            self.assertIn(f"Ctrl+{n}", self.win.nav[key].toolTip())

    def test_ctrl_l_without_a_log(self):
        self.key(Qt.Key_L, Qt.ControlModifier)
        self.assertEqual(self.seen[-1].windowTitle(), "Run log")
        self.assertEqual(self.seen[-1].lead.text(), qw.NO_LOG)

    def test_ctrl_l_shows_the_last_runs_log(self):
        files = make_runs(self.state / "gitfurl" / "logs", self.data / "gitfurl" / "prefixes")
        self.key(Qt.Key_L, Qt.ControlModifier)
        dialog = self.seen[-1]
        self.assertEqual(dialog.windowTitle(), "Run log")
        self.assertIn("the last run of", dialog.lead.text())
        self.assertTrue(dialog.cancel.isDefault())
        self.assertIsNone(dialog.ok)
        self.assertTrue(files)
        # this window's own last run comes first
        log = self.base / "own.log"
        log.write_text("own run log line\n")
        log.chmod(0o600)
        self.win.last = {"log": str(log)}
        self.addCleanup(setattr, self.win, "last", None)
        self.key(Qt.Key_L, Qt.ControlModifier)
        self.assertIn("own run log line", self.seen[-1].box.toPlainText())

    def test_ctrl_l_during_a_run_focuses_its_log_box(self):
        self.win.set_installer(str(self.setup))
        self.win.runview.begin(self.win.page.stages)
        self.win.run = {"page": self.win.page}
        self.addCleanup(setattr, self.win, "run", None)
        self.win.show_page("settings")
        self.key(Qt.Key_L, Qt.ControlModifier)
        self.assertEqual(self.win.current_page, "build")
        self.assertIs(self.win.focusWidget(), self.win.runview.log)
        self.assertEqual(self.seen, [])

    def test_esc_in_the_window_does_nothing_also_during_a_run(self):
        self.win.set_installer(str(self.setup))
        self.win.run = {"page": self.win.page, "stopping": False, "kind": "native",
                        "plan": None}
        self.addCleanup(setattr, self.win, "run", None)
        with mock.patch.object(self.win, "stop_clicked") as stop:
            self.key(Qt.Key_Escape)
            self.key(Qt.Key_Escape, widget=self.win.stop)
        stop.assert_not_called()
        self.assertEqual(self.seen, [])
        self.assertFalse(self.win.run["stopping"])
        self.assertTrue(self.win.isVisible())

    def test_esc_closes_a_dialog_as_cancel(self):
        dialog = qw.TextDialog(self.win, "Stop the run?", "lead", "text", ok="Stop",
                               cancel="Keep running")
        dialog.setModal(False)
        dialog.show()
        QTest.qWait(10)
        QTest.keyClick(dialog, Qt.Key_Escape)
        self.assertEqual(dialog.result(), QDialog.Rejected)
        self.assertFalse(dialog.isVisible())


class DefaultButtonTests(AccessBase):
    """Return alone never approves: in every approval the default is Cancel (or Keep), and
    the approve button is not an auto-default, so Return on it presses Cancel."""

    def assert_safe(self, dialog):
        self.assertIsNotNone(dialog.ok, dialog.windowTitle())
        self.assertTrue(dialog.cancel.isDefault(), dialog.windowTitle())
        self.assertFalse(dialog.ok.isDefault(), dialog.windowTitle())
        self.assertFalse(dialog.ok.autoDefault(), dialog.windowTitle())
        self.assertEqual(press_return(dialog), QDialog.Rejected, dialog.windowTitle())
        self.assertEqual(press_return(dialog, dialog.ok), QDialog.Rejected,
                         dialog.windowTitle())

    def test_every_approval_in_the_window(self):
        self.win.set_installer(str(self.setup))
        with mock.patch("gitfurl.route.perform_native", side_effect=AssertionError("ran")):
            self.win.install_clicked()  # the install approval
        self.win.create_now("fresh")  # Create prefix?
        self.make_prefix()
        self.win.delete_prefix("p1")  # Delete prefix?
        self.win.run = {"page": self.win.page, "stopping": False, "kind": "native",
                        "plan": None, "control": mock.Mock(), "timeline": mock.Mock(),
                        "worker": mock.Mock()}
        self.addCleanup(setattr, self.win, "run", None)
        self.win.stop_clicked()  # Stop the run?
        self.win.close()  # Quit while running?
        self.win.task = {"control": mock.Mock(), "stopping": False, "proton": False}
        self.addCleanup(setattr, self.win, "task", None)
        self.win.task_stop_clicked()  # Stop creating the prefix?
        titles = [d.windowTitle() for d in self.seen]
        for title in ("Install this game?", "Create prefix?", "Delete prefix?", "Stop the run?",
                      qw.QUIT_TITLE, "Stop creating the prefix?"):
            self.assertIn(title, titles)
        for dialog in self.seen:
            self.assert_safe(dialog)

    def test_the_approve_word_never_is_the_default(self):
        """TextDialog itself, as every other approval uses it (Attach, Delete the disc image,
        Unpack anyway)."""
        for ok, cancel in (("Attach", "Cancel"), ("Delete", "Keep"),
                           ("Unpack anyway", "Cancel"), ("Run anyway", "Cancel")):
            self.assert_safe(qw.TextDialog(self.win, ok, "lead", "text", ok=ok, cancel=cancel))

    def test_the_other_dialogs(self):
        support = SupportDialog(self.win, None)
        self.assertTrue(support.close_btn.isDefault())
        for b in (support.copy_btn, support.save_btn):
            self.assertFalse(b.autoDefault())
        with mock.patch.object(support, "copy") as copy:
            self.assertEqual(press_return(support), QDialog.Rejected)
        copy.assert_not_called()
        check = CheckDialog(self.win, "p1", check=mock.Mock())
        self.assertTrue(check.close_btn.isDefault())
        self.assertFalse(check.stop_btn.autoDefault())
        answers = []
        prompt = Prompt(9, "Yes/No", ("Yes", "No"), "Install now?")
        asks = SetupAsksDialog(self.win, prompt, answers.append)
        self.assertFalse(any(b.isDefault() or b.autoDefault() for b in asks.buttons.values()))
        asks.show()
        QTest.keyClick(asks, Qt.Key_Return)
        QTest.keyClick(asks, Qt.Key_Escape)
        self.assertEqual(answers, [None])  # Escape sent nothing; Return answered nothing


class FocusTests(AccessBase):
    def chain(self, page):
        return access.chain(self.win.pages[page])

    def test_each_page_opens_on_its_first_control(self):
        make_runs(self.state / "gitfurl" / "logs", self.data / "gitfurl" / "prefixes")
        self.make_prefix()
        expect = {"settings": lambda: self.win.settings.games_btns["Choose..."],
                  "library": lambda: self.win.library.name,
                  "history": lambda: self.win.history.card_widgets[0],
                  "build": lambda: self.win.choose}
        for page, widget in expect.items():
            self.win.show_page(page)
            QTest.qWait(20)
            self.assertIs(self.win.focusWidget(), widget(), page)

    def test_build_tab_order(self):
        self.with_tasks()
        self.win.set_installer(str(self.setup))
        self.win.choose_setup_mode(True)  # Setup takes the answers: they can be changed
        self.assertTrue(self.win.choices_box.isVisible())
        self.win.toggle_advanced()
        order = self.chain("build")
        answers = [w for w in order if w in self.win.choice_controls.values()]
        self.assertEqual(len(answers), 2, [w.text() for w in order if isinstance(w, QCheckBox)])
        seq = [self.win.choose, self.win.title, self.win.scan_check, self.win.silent_btn,
               self.win.wizard_btn, *answers, self.win.cleanup_pick, self.win.changes_check,
               self.win.find_check, self.win.install, self.win.adv_toggle,
               self.win.switches["create_prefix"], self.win.prefix_pick, self.win.dest,
               self.win.switches["detailed_log"]]
        positions = [order.index(w) for w in seq if w.isEnabled()]
        self.assertEqual(positions, sorted(positions))
        # the answers come right after the mode buttons, before step 3
        i = order.index(self.win.wizard_btn)
        self.assertEqual(order[i + 1:i + 1 + len(answers)], answers)

    def test_library_tab_order(self):
        for name in ("alpha", "beta"):
            (self.data / "gitfurl" / "prefixes" / name / "drive_c").mkdir(parents=True)
        self.win.show_page("library")
        lib = self.win.library
        order = self.chain("library")
        seq = [lib.name, lib.create_btn, lib.cards["alpha"],
               *lib.cards["alpha"].buttons.values(), lib.cards["beta"],
               *lib.cards["beta"].buttons.values()]
        self.assertEqual([order.index(w) for w in seq], sorted(order.index(w) for w in seq))

    def test_settings_tab_order(self):
        s = self.win.settings
        order = self.chain("settings")
        seq = [s.games_btns["Choose..."], s.open_btn, s.detailed, s.scan, s.mute, s.reset_btn,
               s.env_btn, s.size_radio["smaller"], s.remember, s.notify,
               s.window_radio["booklet"], s.save_btn]
        self.assertEqual([order.index(w) for w in seq if w.isEnabled()],
                         sorted(order.index(w) for w in seq if w.isEnabled()))

    def test_history_cards_then_back_to_the_list(self):
        make_runs(self.state / "gitfurl" / "logs", self.data / "gitfurl" / "prefixes")
        self.win.show_page("history")
        page = self.win.history
        order = self.chain("history")
        self.assertEqual([w for w in order if w in page.card_widgets], page.card_widgets)
        QTest.qWait(20)
        card = page.card_widgets[1]
        card.click()
        self.assertIs(self.win.focusWidget(), page.back)
        page.back.click()
        self.assertIs(self.win.focusWidget(), card)

    def test_a_run_ending_moves_the_focus_to_the_result(self):
        self.win.set_installer(str(self.setup))
        self.answer = True
        self.win.install_clicked()
        wait_for(lambda: self.win.run is None)
        self.assertIs(self.win.focusWidget(), self.win.what)
        self.assertEqual(access.accessible_text(self.win.what), "What happened")
        description = access.accessible_text(self.win.what, QAccessible.Description)
        self.assertIn("The game files are unpacked", description)
        self.assertEqual(self.win.what.focusPolicy() & Qt.TabFocus, Qt.TabFocus)

    def test_the_focus_ring_is_drawn(self):
        """Grabbed offscreen: a focused control shows the ring colour, an unfocused one not."""
        self.win.set_installer(str(self.setup))
        QTest.qWait(20)
        ring, cream = QColor(theme.PAPER_FOCUS_RING), QColor(theme.CREAM)
        self.assertTrue(self.win.isActiveWindow(), QApplication.activeWindow())
        for w, colour in ((self.win.choose, ring), (self.win.title, ring),
                          (self.win.cleanup_pick, ring), (self.win.changes_check, ring),
                          (self.win.adv_toggle, ring), (self.win.nav["library"], cream),
                          (self.win.menu_btn, cream)):
            with self.subTest(widget=access.accessible_text(w)):
                self.win.install.setFocus()
                QTest.qWait(10)
                before = edge_pixels(w.grab().toImage(), colour)
                w.setFocus()
                QTest.qWait(10)
                self.assertTrue(w.hasFocus())
                after = edge_pixels(w.grab().toImage(), colour)
                self.assertGreaterEqual(after - before, min(w.width(), w.height()), (before, after))
        self.win.install.setFocus()  # Build it: a charcoal ring on the yellow
        QTest.qWait(10)
        self.assertGreaterEqual(edge_pixels(self.win.install.grab().toImage(),
                                            QColor(theme.FOCUS_RING_ON_ACCENT)),
                                self.win.install.height())


def edge_pixels(image, colour: QColor, band: int = 3) -> int:
    """How many pixels within `band` of the image's edge are `colour` (within 8 of each
    channel): a ring is drawn there, the text is not."""
    target = (colour.red(), colour.green(), colour.blue())
    w, h = image.width(), image.height()
    hits = 0
    for y in range(h):
        for x in range(w):
            if band <= x < w - band and band <= y < h - band:
                continue
            c = image.pixelColor(x, y)
            if all(abs(a - b) <= 8 for a, b in zip((c.red(), c.green(), c.blue()), target)):
                hits += 1
    return hits


class NameTests(AccessBase):
    def fill(self):
        self.with_tasks()
        for name in ("alpha", "beta"):
            (self.data / "gitfurl" / "prefixes" / name / "drive_c").mkdir(parents=True)
        make_runs(self.state / "gitfurl" / "logs", self.data / "gitfurl" / "prefixes")
        self.win.set_installer(str(self.setup))
        self.win.toggle_advanced()
        self.win.runview.toggle_preview()
        for page in ("library", "history", "settings", "build"):
            self.win.show_page(page)

    def test_no_control_lacks_a_name(self):
        self.fill()
        self.assertEqual(unnamed(self.win), [])

    def test_no_dialog_control_lacks_a_name(self):
        self.win.set_installer(str(self.setup))
        self.win.install_clicked()
        self.win.show_keys()
        self.win.last = {"what": mock.Mock(outcome="done"), "log": None,
                         "result": "r", "timeline": mock.Mock(text=lambda: "t"),
                         "after": ""}
        self.win.last["what"].lines.return_value = ["a"]
        self.win.last["what"].inventory = []
        self.addCleanup(setattr, self.win, "last", None)
        self.win.show_details()
        dialogs = [*self.seen, SupportDialog(self.win, None),
                   CheckDialog(self.win, "p1", check=mock.Mock())]
        for dialog in dialogs:
            with self.subTest(dialog=dialog.windowTitle()):
                self.assertEqual(unnamed(dialog), [])
                self.assertTrue(access.accessible_text(dialog))

    def test_names_that_say_more_than_the_text(self):
        for name in ("alpha",):
            (self.data / "gitfurl" / "prefixes" / name / "drive_c").mkdir(parents=True)
        self.win.show_page("library")
        card = self.win.library.cards["alpha"]
        self.assertEqual(access.accessible_text(card), "Prefix alpha, ready")
        self.assertEqual(access.accessible_text(card.buttons["delete"]), "Delete: alpha")
        self.assertEqual(access.accessible_text(self.win.menu_btn), "Menu")
        self.assertEqual(access.accessible_text(self.win.adv_toggle), "Advanced options")
        self.assertEqual(access.accessible_text(self.win.title), "Game name")
        make_runs(self.state / "gitfurl" / "logs", self.data / "gitfurl" / "prefixes")
        self.win.show_page("history")
        card = self.win.history.card_widgets[0]
        self.assertTrue(access.accessible_text(card).startswith("Run of "))
        self.assertTrue(access.accessible_text(card, QAccessible.Description))

    def test_switches_carry_their_note(self):
        box = self.win.switches["memory_limit"]
        self.assertEqual(access.accessible_text(box), "Limit memory")
        self.assertIn("too much memory", access.accessible_text(box, QAccessible.Description))
        self.assertTrue(access.accessible_text(self.win.settings.mute, QAccessible.Description))

    def test_decorative_art_has_an_empty_name(self):
        self.win.set_installer(str(self.setup))
        art = [*self.win.findChildren(KnobBlock), *self.win.findChildren(BlockBand),
               self.win.small_house]
        self.assertTrue(art)
        for w in art:
            self.assertEqual(access.accessible_text(w), "")
            self.assertEqual(w.focusPolicy(), Qt.NoFocus)
        for w in self.win.findChildren(HouseView):
            if w is not self.win.house:
                self.assertEqual(access.accessible_text(w), "")

    def test_the_house_is_a_named_picture(self):
        self.assertEqual(access.accessible_text(self.win.house), "House picture")
        self.win.set_installer(str(self.setup))
        self.win.set_house(qw.model.House(2, False, label="Unpack the archives"))
        self.assertEqual(access.accessible_text(self.win.house, QAccessible.Description),
                         "Unpack the archives")

    def test_the_progress_words_are_its_accessible_value(self):
        self.win.set_installer(str(self.setup))
        page = self.win.page
        self.win.run = {"page": page, "stopping": False, "stage": 0, "notes": []}
        self.addCleanup(setattr, self.win, "run", None)
        self.win._show_stage(0)
        value = access.accessible_text(self.win.bar, QAccessible.Value)
        self.assertTrue(value.startswith(f"Stage 1 of {len(page.stages) - 1}: "), value)
        self.win._sample(planview.NativeSample(50, 100, 2.0))
        value = access.accessible_text(self.win.bar, QAccessible.Value)
        self.assertIn(self.win.rate.text(), value)
        self.assertIn(self.win.stage_line.text(), value)
        self.assertEqual(access.accessible_text(self.win.bar), "Progress")
        iface = QAccessible.queryAccessibleInterface(self.win.bar)
        self.assertEqual(iface.role(), QAccessible.ProgressBar)


class TextDialogPathTests(AccessBase):
    def test_last_log_path_is_a_path(self):
        log = self.base / "x.log"
        log.write_text("x")
        self.win.last = {"log": str(log)}
        self.addCleanup(setattr, self.win, "last", None)
        self.assertEqual(self.win.last_log()[0], Path(log))


if __name__ == "__main__":
    unittest.main()
