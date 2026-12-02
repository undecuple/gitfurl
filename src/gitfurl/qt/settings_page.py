"""The Settings page: the classic window's settings, in the same two small files
(viewprefs: $XDG_CONFIG_HOME/gitfurl/view.json, installprefs: install-defaults.json beside it).
Nothing applies or is written until Save; Save says what it did."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)

from gitfurl import gamesfolder, installprefs, theme, viewprefs
from gitfurl.i18n import LANGUAGES, tr
from gitfurl import planview as core
from gitfurl.prefixes import prefixes_root
from gitfurl.qt.access import name as a11y_name
from gitfurl.qt.blocks import KnobBlock
from gitfurl.qt.common import label, restyle, scroll_page

LEAD = "Changes apply only when you press Save."
SCAN_NOTE = (f"{core.SCAN_NOTE} New runs start with this switch set (step 2 on the Build "
             "page).")
LAST_STEP = " New runs start with this switch set (step 3 on the Build page)."
ENV_NOT_YET = ("Checked when you open this page: each tool's version, read with a short "
               "time limit.")
RESET_NOTE = ("Return the switches above to their original defaults and save that now: the "
              "scan starts on again when ClamAV is usable and its database is at most 7 days "
              "old, Mute Setup's sound on, the others off. The plan and approval are still "
              "required.")
NOTIFY_TITLE = "Tell me when a run ends"
NOTIFY_NOTE = ("When a run ends while this window is not the one in front: a desktop "
               "notification, or the taskbar entry asks for attention where there is none. "
               "Never for a plan you only looked at.")
SIZES = (("smaller", "Smaller"), ("normal", "Normal"), ("larger", "Larger"))


def short_home(path: Path) -> str:
    """A path with the home folder as ~."""
    home = Path.home()
    try:
        return "~/" + str(Path(path).relative_to(home))
    except ValueError:
        return str(path)


def choose_folder(parent, start: str) -> str:
    """The folder dialog for the games folder ("" when cancelled)."""
    return QFileDialog.getExistingDirectory(parent, "Choose the games folder", start)


class SettingsPage:
    """The page (`widget`) and its controls. `apply(view, install)` is called after a good
    Save, so the window can use the new values."""

    def __init__(self, apply=None, open_folder=core.open_folder, tell=None, busy=None,
                 games_saved=None, choose_dir=choose_folder, check_env=None,
                 scan_default=None):
        """`tell(title, text)` shows a message (the window's dialog); `busy()` is True while a
        run is in progress (the games folder cannot change then); `games_saved()` is called
        after the games folder was saved; `choose_dir(parent, start)` is the folder dialog;
        `check_env()` asks the window to run the environment check (doctor's version
        probes) again; `scan_default()` is how the scan switch starts when you have not
        chosen (planview.scan_start_state), shown until you change it."""
        self.apply = apply
        self.scan_default = scan_default or (lambda: False)
        self.scan_shown = False  # what the scan box showed when the files were read
        self.open_folder_fn = open_folder
        self.tell = tell or (lambda _title, text: self._status(text, "error"))
        self.busy = busy or (lambda: False)
        self.games_saved = games_saved
        self.choose_dir = choose_dir
        self.games_pending = None  # None: nothing picked; "default"; or a gamesfolder.Check
        self.widget, lay = scroll_page("Settings", LEAD)
        self.loading = False

        # Where games go: the games folder, applied only by its own Save (as in the classic
        # window), with the same checks and words (gitfurl.gamesfolder, planview.games_*).
        where = self._group(lay, "Where games go", theme.FOREST_SLATE)
        where.addWidget(label(core.GAMES_TITLE, "settingname"))
        n = label(core.GAMES_NOTE, "muted")
        n.setContentsMargins(0, 0, 0, 4)
        where.addWidget(n)
        row = QHBoxLayout()
        self.games_btns: dict[str, QPushButton] = {}
        for text, slot in (("Choose...", self.games_choose),
                           ("Use the default", self.games_default),
                           ("Save", self.games_save)):
            b = a11y_name(QPushButton(text), {"Choose...": "Choose the games folder",
                                              "Use the default": "Use the default games folder",
                                              "Save": "Save the games folder"}[text])
            b.clicked.connect(slot)
            row.addWidget(b)
            self.games_btns[text] = b
        row.addStretch(1)
        self.open_btn = a11y_name(QPushButton("Open folder"), "Open the prefixes folder")
        self.open_btn.clicked.connect(self.open_prefixes)
        row.addWidget(self.open_btn, 0, Qt.AlignTop)
        where.addLayout(row)
        self.games_now = label("", "settingvalue")
        where.addWidget(self.games_now)
        self.games_check = label("", "gamescheck")
        where.addWidget(self.games_check)

        setup = self._group(lay, "Running Setup", theme.WORKSHOP_BLUE)
        self.detailed = self._check(setup, "Write a detailed log",
                                    "Also writes a JSON event log with progress samples next "
                                    "to the log. New runs start with this switch set.")
        self.scan = self._check(setup, core.SCAN_TITLE, SCAN_NOTE)
        self.changes = self._check(setup, core.CHANGES_TITLE, core.CHANGES_NOTE + LAST_STEP)
        self.find_box = self._check(setup, core.FIND_TITLE, core.FIND_NOTE + LAST_STEP)
        self.mute = self._check(setup, "Mute Setup's sound",
                                "Wine's audio drivers are off while Setup runs, so music it "
                                "plays is not heard; the installed program keeps its sound. "
                                "On by default.")
        self._info(setup, "Limit memory", "On for every run. Turn it off for one installer "
                   "under Advanced on the Build page.")
        self._info(setup, "Install without the installer's windows",
                   "Chosen for each installer under Advanced on the Build page (Inno Setup "
                   "only).")
        self._info(setup, "Setup's own message boxes",
                   "In a run without Setup's windows, a box Setup opens is shown in a small "
                   "dialog with its own buttons; your answer is sent to Setup. Nothing is "
                   "answered without you.")
        reset_row = QHBoxLayout()
        self.reset_btn = QPushButton("Reset defaults")
        self.reset_btn.clicked.connect(self.reset_install)
        reset_row.addWidget(self.reset_btn, 0, Qt.AlignTop)
        reset_row.addWidget(label(RESET_NOTE, "muted"), 1)
        setup.addLayout(reset_row)

        env = self._group(lay, "Environment", theme.WORKSHOP_LIME)
        self.env_rows = QVBoxLayout()
        self.env_rows.setSpacing(2)
        env.addLayout(self.env_rows)
        self.env_previews = label("", "muted")
        self.env_previews.hide()
        env.addWidget(self.env_previews)
        env_row = QHBoxLayout()
        self.env_btn = a11y_name(QPushButton("Check again"), "Check the environment again")
        self.env_btn.clicked.connect(lambda: check_env and check_env())
        env_row.addWidget(self.env_btn)
        self.env_status = label(ENV_NOT_YET, "muted")
        env_row.addWidget(self.env_status, 1)
        env.addLayout(env_row)

        window = self._group(lay, "Window", theme.WORKSHOP_YELLOW)
        window.addWidget(label("Text size", "settingname"))
        size_row = QHBoxLayout()
        self.size_group = QButtonGroup(self.widget)
        self.size_radio: dict[str, QRadioButton] = {}
        for key, text in SIZES:
            radio = a11y_name(QRadioButton(text), f"{text} text", "Text size")
            radio.toggled.connect(self.changed)
            self.size_group.addButton(radio)
            size_row.addWidget(radio)
            self.size_radio[key] = radio
        size_row.addStretch(1)
        window.addLayout(size_row)
        window.addWidget(label("Body text stays at least 14 px.", "muted"))
        # Language: as the classic window's row; only its own note is translated for now
        window.addWidget(label(tr("en", "language"), "settingname"))
        lang_row = QHBoxLayout()
        self.lang_group = QButtonGroup(self.widget)
        self.lang_radio: dict[str, QRadioButton] = {}
        for code, name in LANGUAGES.items():
            radio = a11y_name(QRadioButton(name), name, "Language")
            radio.toggled.connect(lambda on, c=code: on and self.language_picked(c))
            self.lang_group.addButton(radio)
            lang_row.addWidget(radio)
            self.lang_radio[code] = radio
        lang_row.addStretch(1)
        window.addLayout(lang_row)
        self.lang_note = label("", "muted")
        window.addWidget(self.lang_note)
        self.remember = self._check(window, "Remember window size",
                                    "gitfurl starts with the size it had when you closed it. "
                                    "Where it opens is up to your desktop.")
        self.motion = self._check(window, "Reduce motion",
                                  "The classic window's page glide. This window has no motion "
                                  "to reduce.")
        self.notify = self._check(window, NOTIFY_TITLE, NOTIFY_NOTE)
        # Which window plain gitfurl opens: the same words as the classic window's row
        window.addWidget(label(viewprefs.WINDOW_TITLE, "settingname"))
        win_row = QHBoxLayout()
        self.window_group = QButtonGroup(self.widget)
        self.window_radio: dict[str, QRadioButton] = {}
        for key, text in (("booklet", viewprefs.WINDOW_BOOKLET),
                          ("classic", viewprefs.WINDOW_CLASSIC)):
            radio = a11y_name(QRadioButton(text), text, viewprefs.WINDOW_TITLE)
            radio.toggled.connect(self.changed)
            self.window_group.addButton(radio)
            win_row.addWidget(radio)
            self.window_radio[key] = radio
        win_row.addStretch(1)
        window.addLayout(win_row)
        window.addWidget(label(viewprefs.WINDOW_NOTE, "muted"))

        save_row = QHBoxLayout()
        self.save_btn = a11y_name(QPushButton("Save", objectName="primary"), "Save settings")
        self.save_btn.clicked.connect(self.save)
        save_row.addWidget(self.save_btn)
        self.status = label("", "savestatus")
        save_row.addWidget(self.status, 1)
        lay.addLayout(save_row)
        self.files_note = label("", "muted")
        lay.addWidget(self.files_note)
        portable = core.portable_settings_text()  # portable mode (gitfurl.paths), else None
        self.portable_note = label(portable or "", "muted")
        self.portable_note.setVisible(bool(portable))
        lay.addWidget(self.portable_note)
        lay.addStretch(1)
        self.load()

    # --- building --------------------------------------------------------------------------
    def _group(self, lay, title: str, colour: str) -> QVBoxLayout:
        box = QFrame(objectName="section")
        col = QVBoxLayout(box)
        col.setContentsMargins(16, 12, 16, 16)
        col.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(KnobBlock(colour, 2, "", 26))
        head.addWidget(label(title, "grouptitle"), 1)
        col.addLayout(head)
        lay.addWidget(box)
        return col

    def _check(self, col, text: str, note: str) -> QCheckBox:
        box = QCheckBox(text)
        box.setAccessibleDescription(note)
        box.toggled.connect(self.changed)
        col.addWidget(box)
        n = label(note, "muted")
        n.setContentsMargins(28, 0, 0, 4)
        col.addWidget(n)
        return box

    def _info(self, col, title: str, note: str) -> None:
        col.addWidget(label(title, "settingname"))
        n = label(note, "muted")
        n.setContentsMargins(0, 0, 0, 4)
        col.addWidget(n)

    # --- the files -------------------------------------------------------------------------
    def load(self) -> None:
        """The controls from the files as they are now (a missing file gives the defaults)."""
        self.loading = True
        view, inst = viewprefs.load(), installprefs.load()
        self.size_radio[view.text_size].setChecked(True)
        self.lang_radio.get(view.language, self.lang_radio["en"]).setChecked(True)
        self.lang_note.setText(tr(view.language, "language_note"))
        self.remember.setChecked(view.remember_size)
        self.motion.setChecked(view.reduced_motion)
        self.notify.setChecked(view.notify_end)
        self.window_radio[view.window].setChecked(True)
        self.detailed.setChecked(inst.detailed_log)
        self.scan_shown = inst.scan if inst.scan is not None else bool(self.scan_default())
        self.scan.setChecked(self.scan_shown)
        self.changes.setChecked(inst.show_changes)
        self.find_box.setChecked(inst.find_program)
        self.mute.setChecked(inst.mute_setup)
        self.games_pending = None
        self.games_show()
        view_path = viewprefs.prefs_path()
        self.files_note.setText(f"Saved in {short_home(view_path)} and "
                                f"{installprefs.path_for().name} beside it.")
        self.loading = False
        self._status("", "")

    def chosen(self) -> tuple[viewprefs.ViewPrefs, installprefs.InstallPrefs]:
        """The settings the controls show, over what the files hold (other keys are kept)."""
        size = next(k for k, r in self.size_radio.items() if r.isChecked())
        lang = next((k for k, r in self.lang_radio.items() if r.isChecked()), "en")
        view = replace(viewprefs.load(), text_size=size, remember_size=self.remember.isChecked(),
                       reduced_motion=self.motion.isChecked(),
                       notify_end=self.notify.isChecked(),
                       window="classic" if self.window_radio["classic"].isChecked()
                       else "booklet",
                       language=lang)
        saved = installprefs.load()
        # the scan is saved as a choice only when you changed its box (or chose before)
        scan = self.scan.isChecked() if self.scan.isChecked() != self.scan_shown else saved.scan
        inst = replace(saved, detailed_log=self.detailed.isChecked(), scan=scan,
                       show_changes=self.changes.isChecked(),
                       find_program=self.find_box.isChecked(), mute_setup=self.mute.isChecked())
        return view, inst

    def scan_chosen(self, on: bool) -> None:
        """The window's scan switch was turned and saved as your choice: the box follows."""
        self.loading = True
        self.scan_shown = bool(on)
        self.scan.setChecked(self.scan_shown)
        self.loading = False

    def scan_start_known(self, on: bool) -> None:
        """The window's start check ended (no saved choice): the box shows the result, unless
        you changed the box here meanwhile."""
        if self.scan.isChecked() != self.scan_shown:
            return
        self.scan_chosen(on)

    def language_picked(self, code: str) -> None:
        self.lang_note.setText(tr(code, "language_note"))
        self.changed()

    def changed(self, *_a) -> None:
        if not self.loading:
            self._status("Not saved yet.", "pending")

    def save(self) -> bool:
        view, inst = self.chosen()
        problem = viewprefs.save(view) or installprefs.save(inst)
        if problem:
            self._status(f"Not saved: {problem}", "error")
            return False
        if inst.scan is not None:
            self.scan_shown = inst.scan
        if self.apply is not None:
            self.apply(view, inst)
        self._status("Saved. Text size applies now; the window choice at the next start.",
                     "saved")
        return True

    def reset_install(self) -> bool:
        """Reset defaults (as the classic window's): the Running Setup switches back to
        installprefs' defaults, saved at once (the games folder is kept); other changes on this
        page stay as they are, not saved."""
        if self.busy():
            self._status("Not reset: wait until the run ends.", "error")
            return False
        inst = installprefs.InstallPrefs()
        problem = installprefs.save(inst)
        if problem:
            self._status(f"Not reset: {problem}", "error")
            return False
        self.loading = True
        for box, key in ((self.detailed, "detailed_log"), (self.changes, "show_changes"),
                         (self.find_box, "find_program"), (self.mute, "mute_setup")):
            box.setChecked(getattr(inst, key))
        self.loading = False
        if self.apply is not None:
            self.apply(viewprefs.load(), inst)  # the window works out the scan's start again
        self.loading = True
        self.scan_shown = bool(self.scan_default())
        self.scan.setChecked(self.scan_shown)
        self.loading = False
        self._status("Defaults reset.", "saved")
        return True

    def show_text_size(self, size: str) -> None:
        """The text size radio after the window changed it (its keys or its menu): already
        saved, so it is not marked as a change."""
        loading, self.loading = self.loading, True
        self.size_radio[size].setChecked(True)
        self.loading = loading

    def _status(self, text: str, state: str) -> None:
        self.status.setText(text)
        restyle(self.status, state=state)

    # --- the environment -------------------------------------------------------------------
    def show_environment(self, report: dict | None, checking: bool = False) -> None:
        """The Environment group from doctor.run_doctor() (None: not checked yet)."""
        from gitfurl.qt.common import clear

        self.env_btn.setEnabled(not checking)
        if checking:
            self.env_status.setText("Checking\u2026")
            return
        if report is None:
            self.env_status.setText(ENV_NOT_YET)
            return
        clear(self.env_rows)
        for name, text, ok in core.environment_rows(report):
            row = QHBoxLayout()
            row.addWidget(label(name, "settingname", wrap=False))
            value = label(text, "ok" if ok else "muted" if ok is None else "fail")
            value.setAlignment(Qt.AlignRight)
            row.addWidget(value, 1)
            self.env_rows.addLayout(row)
        previews = core.package_preview_lines(report)
        self.env_previews.setText("\n".join(previews))
        self.env_previews.setVisible(bool(previews))
        self.env_status.setText("Checked. gitfurl installs nothing; the previews are commands "
                                "for your terminal." if previews else "Checked.")

    # --- the games folder --------------------------------------------------------------------
    def games_show(self) -> None:
        """The "Now:" line, and the folder picked but not saved with its check."""
        self.games_now.setText(core.games_now_text(short_home))
        text, can_save, problem = core.games_pending_text(self.games_pending, short_home)
        self.games_check.setText(text)
        self.games_check.setVisible(bool(text))
        restyle(self.games_check, state="error" if problem else "")
        self.games_btns["Save"].setEnabled(can_save)

    def games_choose(self) -> None:
        if self.busy():
            return
        start = str(gamesfolder.current().root)
        chosen = self.choose_dir(self.widget, start if Path(start).is_dir() else str(Path.home()))
        if not chosen:
            return
        self.games_pending = gamesfolder.check(chosen)
        self.games_show()

    def games_default(self) -> None:
        if self.busy():
            return
        self.games_pending = "default"
        self.games_show()

    def games_save(self) -> None:
        p = self.games_pending
        if self.busy() or p is None or (p != "default" and not p.ok):
            return
        checked, problem = gamesfolder.save(None if p == "default" else p.path)
        if problem:
            self.tell("Games folder", problem)
            if checked is not None:
                self.games_pending = checked
                self.games_show()
            return
        self.games_pending = None
        self.games_show()
        if self.games_saved is not None:
            self.games_saved()
        self.tell("Games folder", core.games_saved_text(short_home))

    def open_prefixes(self) -> None:
        root = prefixes_root()
        problem = (self.open_folder_fn(root) if root.is_dir()
                   else "The folder does not exist yet; the first run creates it.")
        if problem:
            self._status(problem, "error")
