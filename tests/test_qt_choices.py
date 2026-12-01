"""The Qt booklet window's Setup's choices card (step 2b): Inno Setup's languages, setup types,
components and tasks from a synthetic installer (tests/inno_writer.py), shown with the
script's defaults, answered only when the route uses the answers, and passed to the plan as
the classic card does (planview.ChoicesState). Offscreen (or under xvfb-run -a); no Wine runs.
Skipped when PySide6 is not installed."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QCheckBox, QLabel, QRadioButton
except ImportError as exc:  # PySide6 is optional
    raise unittest.SkipTest(f"PySide6 is not installed: {exc}") from exc

try:
    import inno_writer as w
    from test_qt_parity import ParityBase
    from test_setup_choices import spec
except ImportError:  # python -m unittest tests.test_qt_choices
    from tests import inno_writer as w
    from tests.test_qt_parity import ParityBase
    from tests.test_setup_choices import spec

from gitfurl import planview
from gitfurl import setup_choices as sc
from gitfurl.qt import window as qw


def setUpModule():
    qw.application()


class ChoicesCardTests(ParityBase):
    def setUp(self):
        super().setUp()
        folder = self.base / "asks"
        folder.mkdir()
        self.asks = folder / "setup.exe"
        data, _ = w.build(spec())
        self.asks.write_bytes(data)

    def controls(self):
        inner = self.win.choices_scroll.widget()
        return [c for kind in (QCheckBox, QRadioButton) for c in inner.findChildren(kind)
                if not c.isHidden()]

    def test_no_questions_for_an_installer_without_them(self):
        self.win.set_installer(str(self.setup))
        self.assertFalse(self.win.choices_box.isVisibleTo(self.win))  # nothing to ask
        self.assertEqual(self.win.choices_note.text(), planview.NO_QUESTIONS)
        self.assertFalse(self.win.silent_btn.isEnabled())

    def test_shown_only_with_the_wizard(self):
        self.win.set_installer(str(self.asks))
        self.assertTrue(self.win.choices_box.isVisibleTo(self.win))
        self.assertEqual(self.win.page.route, "wine")
        self.assertEqual(self.win.choices.mode, sc.MODE_WIZARD)
        texts = [c.text() for c in self.controls()]
        self.assertIn("Create a desktop icon (desktopicon)", texts)
        self.assertTrue(all(not c.isEnabled() for c in self.controls()))
        self.assertTrue(self.win.silent_btn.isEnabled())
        self.assertFalse(self.win.wizard_btn.isEnabled())
        self.assertFalse(self.win.page.picked.applied)

    def test_choose_tasks_here_answers_them_and_the_plan_has_them(self):
        self.win.set_installer(str(self.asks))
        self.win.silent_btn.click()
        self.assertTrue(self.win.opts.setup_instead and self.win.opts.unattended)
        self.assertTrue(self.win.switches["unattended"].isChecked())
        self.assertEqual(self.win.choices.mode, sc.MODE_SWITCHES)
        quick = next(c for c in self.controls() if c.text().startswith("Create a Quick"))
        self.assertTrue(quick.isEnabled())
        self.assertFalse(quick.isChecked())
        quick.setChecked(True)
        self.assertIn("t:quicklaunch", self.win.choices.values)
        self.win.refresh()
        self.assertIn("quicklaunch", self.win.page.picked.choice.tasks)
        self.win.install_clicked()
        full = self.full(self.dialog("Install this game?"))
        self.assertIn("quicklaunch", full)
        self.assertIsNone(self.win.run)

    def test_another_installer_starts_again(self):
        self.win.set_installer(str(self.asks))
        self.win.silent_btn.click()
        self.win.set_installer(str(self.setup))
        self.assertFalse(self.win.opts.setup_instead or self.win.opts.unattended)
        self.assertEqual(self.win.page.route, "native")
        self.win.set_installer(str(self.asks))
        self.assertEqual(self.win.choices.values, {})

    def test_wizard_button_goes_back_to_setups_windows(self):
        self.win.set_installer(str(self.asks))
        self.win.silent_btn.click()
        self.win.wizard_btn.click()
        self.assertTrue(self.win.opts.setup_instead)
        self.assertFalse(self.win.opts.unattended)
        self.assertEqual(self.win.choices.mode, sc.MODE_WIZARD)

    def test_the_card_scrolls_in_a_fixed_box(self):
        self.win.set_installer(str(self.asks))
        self.assertEqual(self.win.choices_scroll.height(), qw.CHOICES_HEIGHT)

    def test_native_route_answers_the_language_and_says_what_is_left_out(self):
        from farc_writer import F, make_archive

        folder = self.base / "lang"
        folder.mkdir()
        lang = folder / "setup.exe"
        run = [w.WRun("{tmp}\\unarc.exe", parameters=f'x "{{src}}\\{name}"', languages=code)
               for name, code in (("setup-02.bin", "en"), ("setup-03.bin", "russian"))]
        data, _ = w.build(w.Spec(languages=[("en", 0x0409), ("russian", 0x0419)], run=run))
        lang.write_bytes(data)
        for k, name in enumerate(("setup-01.bin", "setup-02.bin", "setup-03.bin")):
            (folder / name).write_bytes(make_archive([("storing", [F(f"f{k}.dat", b"x")])],
                                                     ("",)))
        self.win.set_installer(str(lang))
        self.assertEqual(self.win.page.route, "native")
        self.assertEqual(self.win.choices.mode, sc.MODE_NATIVE)
        radios = {c.text(): c for c in self.controls()}
        self.assertTrue(radios["Russian"].isEnabled())
        self.assertIn("Language: En. Leaving out 1 file (archive setup-03.bin) marked for "
                      "Russian by the installer.", self.win.choices_note.text())
        radios["Russian"].setChecked(True)
        self.win.refresh()
        self.assertIn("Language: Russian. Leaving out 1 file (archive setup-02.bin) marked "
                      "for En by the installer.", self.win.choices_note.text())
        self.assertEqual([ap.path.name for ap in self.win.page.native_plan.extract.archives],
                         ["setup-01.bin", "setup-03.bin"])

    def test_rows_show_the_chosen_languages_entries_once(self):
        try:
            from test_native_language import paired_spec
        except ImportError:
            from tests.test_native_language import paired_spec

        folder = self.base / "paired"
        folder.mkdir()
        paired = folder / "setup.exe"
        paired.write_bytes(w.build(paired_spec())[0])
        self.win.set_installer(str(paired))
        self.win.silent_btn.click()  # the answers are used: the language buttons are live
        texts = [c.text() for c in self.controls()]
        self.assertEqual(texts.count("Main game files (text) (fixed)"), 1)
        self.assertNotIn("Game files RU (text) (fixed)", texts)
        self.assertIn("Showing Setup's entries for En; 5 entries for other languages are "
                      "hidden.", [lab.text() for lab in
                                  self.win.choices_scroll.widget().findChildren(QLabel)])
        radios = {c.text(): c for c in self.controls()}
        self.assertTrue(radios["Russian"].isEnabled())
        radios["Russian"].setChecked(True)
        self.win.refresh()
        texts = [c.text() for c in self.controls()]
        self.assertIn("Game files RU (text) (fixed)", texts)
        self.assertNotIn("Main game files (text) (fixed)", texts)
        self.assertEqual(self.win.page.picked.choice.language, "russian")
