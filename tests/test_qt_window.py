"""The Qt booklet window, offscreen (QT_QPA_PLATFORM=offscreen, no Xvfb). Synthetic installers
only (tests/inno_writer.py-style header and tests/farc_writer.py archives); no Wine, no real
installer, nothing is started except the native unpack of synthetic archives. Skipped when
PySide6 is not installed."""

import os
import stat
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtGui import QFontInfo
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QBoxLayout, QLabel
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    from history_fixtures import make_runs
    from test_route import Base, chain_blocks, lzma_blocks
except ImportError:  # python -m unittest tests.test_qt_window
    from tests.history_fixtures import make_runs
    from tests.test_route import Base, chain_blocks, lzma_blocks

from gitfurl import doctor, route
from gitfurl.extract import ExtractResult
from gitfurl.qt import window as qw

APP = None


def setUpModule():
    global APP
    APP = qw.application()


def fake_which(name):
    return f"/nonexistent/{name}" if name in ("wine", "umu-run") else None


def fake_doctor() -> dict:
    """Stands in for doctor.run_doctor on Settings' Environment card: no tool is probed."""
    tool = doctor.ToolReport
    return {"platform": "Linux 6.0 (x86_64)",
            "wine": tool("wine", "/nonexistent/wine", "wine-10.0", None),
            "bwrap": tool("bwrap", None, None, "not found on PATH"),
            "umu": tool("umu-run", "/nonexistent/umu-run", "umu-run-1.0", None)}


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
        self.config = self.base / "config"
        patcher = mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": str(self.config)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.arc("NAME-01.bin", lzma_blocks())
        self.arc("NAME-02.bin", chain_blocks())
        self.win = qw.BookletWindow(which=fake_which)
        self.win.create_prefix = made_prefix
        self.win.doctor = fake_doctor  # Settings' Environment card probes no real tool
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
        self.assertNotIn(self.win.card.native_line.text(), build)  # Check says how; Build not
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
        """Without ClamAV (tests/conftest.py hides any clamscan: the "Not available" line is
        shown), and with a clamscan whose database is stale (its "Off at the start" line)."""
        self.win.set_installer(str(self.setup))
        self.win.show()

        def check(state):
            for size in ((1440, 900), (900, 800)):
                self.win.resize(*size)
                QTest.qWait(30)
                self.assertEqual(self.win.scroll_area.verticalScrollBar().maximum(), 0,
                                 (state, size))
            # narrow: why it is off is still shown, beside the switch
            self.assertTrue(self.win.scan_side.isVisible(), state)
            self.assertEqual(self.win.scan_side.text(), self.win.scan_note.text())

        self.assertIn("not found", self.win.scan_note.text())
        check("no clamscan")
        stale = qw.scanmod.DbInfo("ClamAV 1.4.3/27780/x", "1.4.3", "27780",
                                  datetime.now() - timedelta(days=30))
        with mock.patch("gitfurl.scan.find_clamscan", return_value="/nonexistent/clamscan"):
            self.win.scan_start = qw.core.scan_start_state(None, "/nonexistent/clamscan",
                                                           lambda _path: stale)
            self.win.refresh()
            self.assertIn("30 days old", self.win.scan_note.text())
            check("stale database")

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
                         ["Build", "Library", "History", "Settings"])
        self.assertIs(self.win.stack.currentWidget(), self.win.pages["build"])
        self.assertTrue(self.win.nav["build"].isChecked())
        for key in ("library", "history", "settings", "build"):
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


class PortableModeTests(Base):
    """Portable mode on (GITFURL_PORTABLE at a temp folder of yours): the footer line under the
    window and the Settings paragraph."""

    def test_footer_line_and_settings_paragraph(self):
        data = self.base / "gitfurl-data"
        data.mkdir(mode=0o700)
        patcher = mock.patch.dict("os.environ", {"GITFURL_PORTABLE": str(data)})
        patcher.start()
        self.addCleanup(patcher.stop)
        win = qw.BookletWindow(which=fake_which)
        self.addCleanup(win.close)
        win.resize(1440, 900)
        self.assertTrue(win.portable_line.isVisibleTo(win))
        self.assertRegex(win.portable_line.text(), rf"^portable: {data} \(.+\)$")
        note = win.settings.portable_note
        self.assertTrue(note.isVisibleTo(win.settings.widget))
        self.assertIn(f"Portable mode is on: settings, logs and the default games folder are "
                      f"in {data}", note.text())

    def test_nothing_shows_when_it_is_off(self):
        with mock.patch.dict("os.environ", {}):
            os.environ.pop("GITFURL_PORTABLE", None)
            win = qw.BookletWindow(which=fake_which)
            self.addCleanup(win.close)
            self.assertFalse(win.portable_line.isVisibleTo(win))
            self.assertFalse(win.settings.portable_note.isVisibleTo(win.settings.widget))


class SettingsTests(QtBase):
    def setUp(self):
        super().setUp()
        self.addCleanup(self.reset_scale)
        self.page = self.win.settings
        self.view = self.config / "gitfurl" / "view.json"
        self.install = self.config / "gitfurl" / "install-defaults.json"

    def reset_scale(self):
        qw.style.TEXT_SCALE = 1.0
        APP.setStyleSheet(qw.stylesheet())

    def test_groups_and_defaults(self):
        texts_on_page = texts(self.page.widget)
        for word in ("Where games go", "Running Setup", "Window", "Games folder",
                     "Which window gitfurl opens", "Setup's own message boxes"):
            self.assertTrue(any(word in t for t in texts_on_page + [
                b.text() for b in self.page.widget.findChildren(qw.QCheckBox)]), word)
        self.assertTrue(self.page.size_radio["normal"].isChecked())
        self.assertTrue(self.page.window_radio["booklet"].isChecked())  # the default window
        self.assertIn("gitfurl/prefixes (the default)", self.page.games_now.text())

    def test_nothing_is_written_or_applied_before_save(self):
        self.page.size_radio["larger"].setChecked(True)
        self.page.detailed.setChecked(True)
        self.assertEqual(self.page.status.text(), "Not saved yet.")
        self.assertFalse(self.view.exists())
        self.assertFalse(self.install.exists())
        self.assertEqual(qw.style.TEXT_SCALE, 1.0)
        self.assertFalse(self.win.opts.detailed_log)

    def test_save_round_trip_through_the_prefs_files(self):
        self.view.parent.mkdir(parents=True)
        self.view.write_text('{"language": "es"}')  # kept by Save
        self.page.load()
        self.page.size_radio["larger"].setChecked(True)
        self.page.remember.setChecked(True)
        self.page.window_radio["classic"].setChecked(True)
        self.page.detailed.setChecked(True)
        self.page.scan.setChecked(True)
        self.page.save_btn.click()
        self.assertTrue(self.page.status.text().startswith("Saved."))
        view, inst = qw.viewprefs.load(self.view), qw.installprefs.load(self.install)
        self.assertEqual((view.text_size, view.remember_size, view.window, view.language),
                         ("larger", True, "classic", "es"))
        self.assertEqual((inst.detailed_log, inst.scan, inst.show_changes), (True, True, False))
        for path in (self.view, self.install):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        # applied: the text size now, the detailed log for new runs
        self.assertEqual(qw.style.TEXT_SCALE, 1.2)
        self.assertTrue(self.win.opts.detailed_log)
        # a new window reads the same files back
        other = qw.BookletWindow(which=fake_which)
        self.addCleanup(other.close)
        self.assertTrue(other.settings.size_radio["larger"].isChecked())
        self.assertTrue(other.settings.window_radio["classic"].isChecked())
        self.assertTrue(other.settings.scan.isChecked())
        self.assertTrue(other.opts.detailed_log)

    def test_remember_size_writes_the_size_on_close_only_when_on(self):
        self.win.resize(1000, 700)
        self.win.close()
        self.assertFalse(self.view.exists())
        self.page.remember.setChecked(True)
        self.page.save()
        self.win.close()
        self.assertEqual(qw.viewprefs.load(self.view).size, "1000x700")


class HistoryTests(QtBase):
    def setUp(self):
        super().setUp()
        self.files = make_runs(self.state / "gitfurl" / "logs",
                               self.data / "gitfurl" / "prefixes")
        self.page = self.win.history
        self.win.show_page("history")  # reads the log folder

    def test_cards_show_how_far_each_run_got(self):
        cards = self.page.card_widgets
        self.assertEqual([c.name.text() for c in cards], ["bad-game", "wine-game", "built-game"])
        self.assertEqual([c.state.text() for c in cards], ["Failed", "Stopped", "Built"])
        failed, stopped, built = (c.house.house for c in cards)
        self.assertEqual(built, qw.model.House(3, True, label="Built"))
        self.assertTrue(failed.failed)
        self.assertFalse(stopped.failed)
        self.assertEqual(stopped.stage, 2)
        self.assertIn("Setup under Wine", cards[1].meta.text())
        self.assertIn("Native unpack", cards[2].meta.text())
        self.assertEqual(cards[1].outcome.text(), "You stopped Setup before it finished.")
        self.assertFalse(self.page.detail.isVisibleTo(self.win))

    def test_detail_plain_timeline_then_the_full_log(self):
        self.page.card_widgets[2].click()  # the built run
        self.assertTrue(self.page.detail.isVisibleTo(self.win))
        self.assertFalse(self.page.list_box.isVisibleTo(self.win))
        steps = self.page.steps.toPlainText()
        self.assertIn("10:15  Started the unpack with gitfurl's own reader", steps)
        self.assertNotIn("RAW LOG LINE", steps)
        self.assertFalse(self.page.log_box.isVisibleTo(self.win))
        self.page.log_toggle.click()
        self.assertTrue(self.page.log_box.isVisibleTo(self.win))
        self.assertIn("RAW LOG LINE 1", self.page.log_box.toPlainText())
        self.assertTrue(QFontInfo(self.page.log_box.font()).fixedPitch())
        self.assertEqual(self.page.log_box.minimumHeight(), self.page.log_box.maximumHeight())
        self.page.log_toggle.click()
        self.assertFalse(self.page.log_box.isVisibleTo(self.win))
        self.page.back.click()
        self.assertTrue(self.page.list_box.isVisibleTo(self.win))

    def test_a_run_without_its_own_log_shows_the_timeline_file(self):
        self.page.card_widgets[1].click()
        self.page.log_toggle.click()
        self.assertIn("You stopped Setup", self.page.log_box.toPlainText())

    def test_open_folder_and_copy_log_path(self):
        self.page.card_widgets[2].click()
        with mock.patch.object(self.page, "open_folder_fn", return_value=None) as opened:
            self.page.open_btn.click()
        opened.assert_called_once()
        self.assertTrue(str(opened.call_args[0][0]).endswith("drive_c/Games/built-game"))
        self.page.copy_btn.click()
        self.assertEqual(APP.clipboard().text(),
                         str(self.files["built"].with_name("built-game-20261128-101500.log")))
        self.page.back.click()
        self.page.card_widgets[1].click()  # its prefix folder is not there
        self.assertFalse(self.page.open_btn.isEnabled())

    def test_nothing_is_deleted(self):
        before = sorted(p.name for p in self.files["built"].parent.iterdir())
        for card in list(self.page.card_widgets):
            card.click()
            self.page.log_toggle.click()
            self.page.back.click()
        self.assertEqual(sorted(p.name for p in self.files["built"].parent.iterdir()), before)
        self.assertFalse(any("Delete" in b.text() for b in
                             self.page.widget.findChildren(qw.QPushButton)))

    def test_empty_folder(self):
        for path in self.files["built"].parent.iterdir():
            path.unlink()
        self.win.show_page("build")
        self.win.show_page("history")
        self.assertTrue(self.page.empty.isVisibleTo(self.win))
        self.assertEqual(self.page.card_widgets, [])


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


class SelftestTests(unittest.TestCase):
    """`gitfurl --qt-selftest`, the release build's check of the bundled Qt window."""

    def run_check(self, art_dir=None):
        import contextlib
        import io
        import tempfile

        from gitfurl import app
        from gitfurl.qt import art

        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict("os.environ", {"XDG_CONFIG_HOME": tmp}), \
                mock.patch.object(art, "ART", Path(art_dir or art.ART)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = app.main(["--qt-selftest"])
            self.assertEqual(os.listdir(tmp), [])  # nothing saved
        return code, out.getvalue(), err.getvalue()

    def test_passes_with_the_art(self):
        code, out, err = self.run_check()
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("Qt window check: ok (PySide6 "))

    def test_missing_art_fails(self):
        import tempfile

        with tempfile.TemporaryDirectory() as empty:
            code, out, err = self.run_check(empty)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("house picture house-1-plain.svg did not load", err)


if __name__ == "__main__":
    unittest.main()
