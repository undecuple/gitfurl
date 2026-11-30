"""The Qt booklet window, offscreen (QT_QPA_PLATFORM=offscreen, no Xvfb). Synthetic installers
only (tests/inno_writer.py-style header and tests/farc_writer.py archives); no Wine, no real
installer, nothing is started except the native unpack of synthetic archives. Skipped when
PySide6 is not installed."""

import os
import stat
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QBoxLayout, QLabel
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    from test_route import Base, chain_blocks, lzma_blocks
except ImportError:  # python -m unittest tests.test_qt_window
    from tests.test_route import Base, chain_blocks, lzma_blocks

from gitfurl import route
from gitfurl.extract import ExtractResult
from gitfurl.qt import window as qw

APP = None


def setUpModule():
    global APP
    APP = qw.application()


def fake_which(name):
    return f"/nonexistent/{name}" if name in ("wine", "umu-run") else None


def made_prefix(plan, memory_limit, env=None, run=None, should_stop=None):
    """Stands in for wineboot: makes the prefix's drive_c, starts nothing."""
    (plan.prefix / "drive_c").mkdir(parents=True)
    return 0


def wait_for(cond, seconds=30.0):
    end = time.monotonic() + seconds
    while not cond():
        if time.monotonic() > end:
            raise AssertionError("timed out")
        QTest.qWait(20)


def texts(layout_owner) -> list[str]:
    return [w.text() for w in layout_owner.findChildren(QLabel) if w.text()]


class QtBase(Base):
    def setUp(self):
        super().setUp()
        self.arc("NAME-01.bin", lzma_blocks())
        self.arc("NAME-02.bin", chain_blocks())
        self.win = qw.BookletWindow(which=fake_which)
        self.win.create_prefix = made_prefix
        self.win.resize(1440, 900)
        self.addCleanup(self.win.close)
        self.seen = []
        self.answer = False

        def confirm(dialog):
            self.seen.append(dialog)
            return self.answer(dialog) if callable(self.answer) else self.answer

        self.win.confirm = confirm
        self.win.opts.memory_limit = False  # no memory scope on a test machine

    def needed(self):
        return [r[1] for r in self.win.page.needed()]

    def strip(self):
        return [w.text() for w in self.win.findChildren(QLabel, "stagename")
                if w.isVisibleTo(self.win)]


class PageTests(QtBase):
    def test_empty_page_offers_only_the_choice(self):
        self.assertEqual(self.win.page.problems, [])
        self.assertFalse(self.win.install.isEnabled())
        self.assertFalse(self.win.needed.isVisibleTo(self.win))
        self.assertTrue(self.win.house_state.faint)
        self.assertEqual(self.win.house_label.text(), qw.EMPTY_LEAD)

    def test_needed_box_native(self):
        self.win.set_installer(str(self.setup))
        page = self.win.page
        self.assertEqual(page.route, "native")
        self.assertEqual(page.prefix, "name-game")
        self.assertEqual(self.needed(), ["setup.exe", "archives", 'new prefix "name-game"',
                                         "→ Games/name-game"])
        self.assertEqual(page.needed()[1][0], "2x")
        self.assertTrue(self.win.install.isEnabled(), page.problems)
        build = self.win.summary.text()
        self.assertTrue(build.startswith('Into Games/name-game in prefix "name-game"'), build)
        self.assertNotIn(self.win.how.text(), build)  # Check says how; Build it does not
        self.assertNotIn("drive_c", " ".join(texts(self.win)))

    def test_auto_prefix_skips_a_taken_name(self):
        (self.data / "gitfurl" / "prefixes" / "name-game").mkdir(parents=True)
        self.win.set_installer(str(self.setup))
        self.assertEqual(self.win.page.prefix, "name-game-2")

    def test_needed_box_wine(self):
        self.win.opts.setup_instead = True
        self.win.set_installer(str(self.setup))
        self.assertEqual(self.win.page.route, "wine")
        self.assertEqual(self.needed(), ["setup.exe", "archives", 'new prefix "name-game"',
                                         "→ the folder Setup chooses"])

    def test_stage_strip_shows_only_this_routes_stages(self):
        self.win.set_installer(str(self.setup))
        self.assertEqual(self.strip(), ["Create the prefix", "Unpack the archives", "Ready"])
        self.make_prefix()
        self.win.opts.existing_prefix = "p1"
        self.win.refresh()
        self.assertEqual(self.strip(), ["Unpack the archives", "Ready"])
        self.win.opts.setup_instead = True
        self.win.opts.existing_prefix = ""
        self.win.refresh()
        self.assertEqual(self.strip(), ["Create the prefix", "Run Setup", "Ready"])

    def test_advanced_is_collapsed_and_scrolls_in_its_own_area(self):
        self.win.set_installer(str(self.setup))
        self.assertTrue(self.win.advanced.isHidden())
        self.win.toggle_advanced()
        self.assertFalse(self.win.advanced.isHidden())
        self.assertEqual(self.win.advanced.minimumHeight(), self.win.advanced.maximumHeight())

    def test_check_and_approve_stack_on_a_narrow_window(self):
        self.win.show()
        self.assertEqual(self.win.sections.direction(), QBoxLayout.LeftToRight)
        self.win.resize(900, 800)
        QTest.qWait(10)
        self.assertEqual(self.win.sections.direction(), QBoxLayout.TopToBottom)

    def test_page_fits_without_scrolling(self):
        self.win.set_installer(str(self.setup))
        self.win.show()
        for size in ((1440, 900), (900, 800)):
            self.win.resize(*size)
            QTest.qWait(30)
            self.assertEqual(self.win.scroll.verticalScrollBar().maximum(), 0, size)

    def test_house_while_running_lifts_the_stage_piece(self):
        self.win.set_installer(str(self.setup))
        self.win.run = {"page": self.win.page, "stopping": False, "stage": 0}
        self.win._show_stage(0)
        self.assertEqual(self.win.house_state, qw.model.House(1, False,
                                                              label="Create the prefix"))
        self.win._show_stage(1)
        self.assertEqual((self.win.house_state.stage, self.win.house_state.plain), (2, False))
        self.win.run = None

    def test_wine_missing_keeps_install_off(self):
        self.win.which = lambda _n: None
        self.win.opts.setup_instead = True
        self.win.set_installer(str(self.setup))
        self.assertFalse(self.win.install.isEnabled())
        self.assertTrue(any("Wine is not installed" in p for p in self.win.page.problems))


class ApprovalTests(QtBase):
    def test_native_approval_short_text_full_plan_and_cancel(self):
        self.win.set_installer(str(self.setup))
        with mock.patch("gitfurl.route.perform_native", side_effect=AssertionError("ran")):
            self.win.install_clicked()
        dialog = self.seen[-1]
        self.assertEqual(dialog.lead.text(), self.win.page.summary)
        self.assertLessEqual(len(dialog.lead.text().splitlines()), 4)
        full = dialog.box.toPlainText()
        self.assertIn("Setup is not run", full)
        self.assertGreater(len(full), 3 * len(dialog.lead.text()))
        self.assertTrue(dialog.cancel.isDefault())
        self.assertFalse(dialog.ok.isDefault())
        self.assertEqual(dialog.minimumHeight(), dialog.maximumHeight())
        self.assertIsNone(self.win.run)
        self.assertFalse((self.data / "gitfurl" / "prefixes" / "name-game").exists())

    def test_approval_plan_is_in_labelled_sections(self):
        self.win.set_installer(str(self.setup))
        self.win.install_clicked()
        dialog = self.seen[-1]
        plan = dialog.plan
        self.assertEqual([s.kind for s in plan.sections],
                         ["what", "where", "skipped", "check", "details"])
        self.assertEqual({k: t.text() for k, t in plan.titles.items()},
                         {"what": "What happens", "where": "Where it goes",
                          "skipped": "Skipped", "check": "Check after"})
        self.assertIn("Setup is not run.", [w.text() for w in plan.items["what"]])
        self.assertIn("Games/name-game", [w.text() for w in plan.items["where"]])
        # proportional 14 px body text, charcoal on the light box; colour only on the blocks
        item = plan.items["skipped"][0]
        item.ensurePolished()
        self.assertGreaterEqual(item.font().pixelSize(), 14)
        self.assertFalse(item.font().fixedPitch())
        self.assertEqual(item.palette().color(item.foregroundRole()).name().upper(),
                         qw.theme.CHARCOAL.upper())
        for surface in (qw.theme.PAPER_INPUT, qw.theme.CREAM):  # the zebra rows
            self.assertGreaterEqual(qw.theme.contrast_ratio(qw.theme.CHARCOAL, surface), 4.5)
        # the technical lines are last and collapsed until asked for
        self.assertFalse(plan.details.isVisibleTo(dialog))
        plan.details_toggle.setChecked(True)
        self.assertTrue(plan.details.isVisibleTo(dialog))
        self.assertIn("wineboot", plan.details.toPlainText())
        self.assertEqual(plan.minimumHeight(), plan.maximumHeight())  # fixed, it scrolls
        self.assertTrue(dialog.cancel.isDefault())
        self.assertEqual(dialog.ok.text(), "Install")

    def test_wine_approval_cancel_runs_nothing(self):
        self.win.opts.setup_instead = True
        self.win.set_installer(str(self.setup))
        with mock.patch("gitfurl.runner.run_tracked", side_effect=AssertionError("ran")):
            self.win.install_clicked()
        dialog = self.seen[-1]
        self.assertIn("runs under Wine", dialog.lead.text())
        self.assertIn("command:", dialog.box.toPlainText())
        self.assertIsNone(self.win.run)
        self.assertFalse(self.win.footer.isVisibleTo(self.win))


class RailTests(QtBase):
    def test_tabs_switch_pages(self):
        self.assertEqual([t.text() for t in self.win.nav.values()],
                         ["Build", "History", "Settings"])
        self.assertIs(self.win.stack.currentWidget(), self.win.pages["build"])
        self.assertTrue(self.win.nav["build"].isChecked())
        for key in ("history", "settings", "build"):
            self.win.nav[key].click()
            self.assertIs(self.win.stack.currentWidget(), self.win.pages[key])
            self.assertEqual([k for k, t in self.win.nav.items() if t.isChecked()], [key])

    def test_selected_tab_is_bold_and_every_tab_has_a_block(self):
        self.win.show()
        self.win.show_page("history")
        QTest.qWait(20)
        for key, tab in self.win.nav.items():
            self.assertFalse(tab.icon().isNull(), key)
            self.assertEqual(tab.font().bold(), key == "history", key)

    def test_rail_labels_are_readable(self):
        """At least 14 px, and at least 4.5:1 against the rail and the selected tab."""
        theme = qw.theme
        self.win.show()
        QTest.qWait(20)
        for tab in self.win.nav.values():
            tab.ensurePolished()
            self.assertGreaterEqual(tab.font().pixelSize(), 14)
            ink = tab.palette().color(tab.foregroundRole()).name().upper()
            self.assertEqual(ink, theme.CREAM.upper())
            for ground in (theme.CHARCOAL, theme.FOREST_SLATE):
                self.assertGreaterEqual(theme.contrast_ratio(ink, ground), 4.5)


class RunTests(QtBase):
    def test_native_unpack_end_to_end_shows_what_happened(self):
        self.win.set_installer(str(self.setup))
        self.answer = True
        self.win.install_clicked()
        self.assertIsNotNone(self.win.run)
        self.assertTrue(self.win.footer.isVisibleTo(self.win))
        wait_for(lambda: self.win.run is None)
        self.assertTrue(self.win.what.isVisibleTo(self.win))
        self.assertIn("The game files are unpacked", self.win.outcome.text())
        self.assertIn("Games/name-game", self.win.where.text())
        self.assertNotIn("drive_c", self.win.where.text())
        self.assertEqual(self.win.page.prefix, "name-game")  # the run's prefix, not a new one
        self.assertEqual(self.win.house_state, qw.model.House(3, True, label="Built"))
        self.assertTrue(self.win.small_house.isVisibleTo(self.win))
        self.assertFalse(self.win.install.isEnabled())
        dest = self.data / "gitfurl" / "prefixes" / "name-game" / "drive_c" / "Games" / "name-game"
        self.assertTrue((dest / "bin" / "Game.exe").is_file())
        tabs = dict(self.win.details_tabs())
        self.assertEqual(list(tabs), ["Summary", "Result", "Timeline", "Run log"])
        self.assertIn("Files written", tabs["Summary"])
        self.assertIn("You approved the plan", tabs["Timeline"])
        log = Path(self.win.last["log"])
        self.assertEqual(stat.S_IMODE(log.stat().st_mode), 0o600)
        self.seen.clear()
        self.answer = False
        self.win.show_details()
        self.assertEqual(self.seen[-1].tabs.count(), 4)
        with mock.patch("gitfurl.planview.open_folder", return_value=None) as opened:
            self.win.open_folder()
        opened.assert_called_once_with(dest)

    def test_stop_ends_a_long_run(self):
        started = []

        def waiting(plan, control, **_kw):
            started.append(True)
            assert control.event.wait(30), "Stop never arrived"
            return route.NativeOutcome(130, None, route.NativeResult(
                130, ExtractResult(plan.extract.dest, stopped=True), Path("native.log"), None,
                ["stopped"]))

        self.make_prefix()
        self.win.opts.existing_prefix = "p1"
        self.win.set_installer(str(self.setup))
        self.answer = True
        with mock.patch("gitfurl.route.perform_native", waiting):
            self.win.install_clicked()
            wait_for(lambda: started)
            self.answer = False  # the Stop dialog's Keep running
            self.win.stop_clicked()
            self.assertTrue(self.seen[-1].cancel.isDefault())
            self.assertIsNotNone(self.win.run)
            self.answer = True
            self.win.stop_clicked()
            self.assertIn("Stopping", self.win.stage_line.text())
            wait_for(lambda: self.win.run is None)
        self.assertIn("You stopped the unpack", self.win.outcome.text())
        house = self.win.house_state
        self.assertEqual((house.stage, house.failed, house.label), (2, True, "Stopped here"))
        self.assertFalse(self.win.small_house.isVisibleTo(self.win))
        self.assertTrue(self.win.install.isEnabled())  # a stopped run can be built again


if __name__ == "__main__":
    unittest.main()
