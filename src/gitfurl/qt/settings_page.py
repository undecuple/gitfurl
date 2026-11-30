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
    QFrame,
    QHBoxLayout,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
)

from gitfurl import installprefs, theme, viewprefs
from gitfurl import planview as core
from gitfurl.prefixes import prefixes_root
from gitfurl.qt.blocks import KnobBlock
from gitfurl.qt.common import label, restyle, scroll_page

LEAD = "Changes apply only when you press Save."
SCAN_NOTE = ("Scans the installer and its folder first; a match or scan error stops the run. "
             "Used by the classic window; this window does not scan yet.")
CLASSIC_ONLY = " Used by the classic window."
SIZES = (("smaller", "Smaller"), ("normal", "Normal"), ("larger", "Larger"))


def short_home(path: Path) -> str:
    """A path with the home folder as ~."""
    home = Path.home()
    try:
        return "~/" + str(Path(path).relative_to(home))
    except ValueError:
        return str(path)


class SettingsPage:
    """The page (`widget`) and its controls. `apply(view, install)` is called after a good
    Save, so the window can use the new values."""

    def __init__(self, apply=None, open_folder=core.open_folder):
        self.apply = apply
        self.open_folder_fn = open_folder
        self.widget, lay = scroll_page("Settings", LEAD)
        self.loading = False

        where = self._group(lay, "Where games go", theme.FOREST_SLATE)
        row = QHBoxLayout()
        self.prefix_place = label("", "settingvalue")
        row.addWidget(self.prefix_place, 1)
        self.open_btn = QPushButton("Open folder")
        self.open_btn.clicked.connect(self.open_prefixes)
        row.addWidget(self.open_btn, 0, Qt.AlignTop)
        where.addWidget(label("Prefixes folder", "settingname"))
        where.addLayout(row)
        where.addWidget(label("Each game gets its own prefix here. The folder follows "
                              "XDG_DATA_HOME; gitfurl has no setting to move it.", "muted"))

        setup = self._group(lay, "Running Setup", theme.WORKSHOP_BLUE)
        self.detailed = self._check(setup, "Write a detailed log",
                                    "Also writes a JSON event log with progress samples next "
                                    "to the log. New runs start with this switch set.")
        self.scan = self._check(setup, "Scan the installer with ClamAV first", SCAN_NOTE)
        self.changes = self._check(setup, "Show what the installer changed on my system",
                                   "Lists new files and registry keys in the prefix and in a "
                                   "few places outside it." + CLASSIC_ONLY)
        self.find = self._check(setup, "Find the installed program",
                                "Guesses which new program the installer added, from names "
                                "and sizes. Local only." + CLASSIC_ONLY)
        self._info(setup, "Limit memory", "On for every run. Turn it off for one installer "
                   "under Advanced on the Build page.")
        self._info(setup, "Install without the installer's windows",
                   "Chosen for each installer in the classic window (Inno Setup only).")
        # TODO(setup-prompts): when RunOptions(on_prompt=...) is on main, this switch turns on
        # the Qt dialog that answers Setup's questions (gui.TkPromptBridge is the model).
        self.prompts = self._check(setup, "Answer Setup's questions from gitfurl",
                                   "Not available yet: gitfurl will show Setup's questions in "
                                   "its own window.")
        self.prompts.setEnabled(False)

        window = self._group(lay, "Window", theme.WORKSHOP_YELLOW)
        window.addWidget(label("Text size", "settingname"))
        size_row = QHBoxLayout()
        self.size_group = QButtonGroup(self.widget)
        self.size_radio: dict[str, QRadioButton] = {}
        for key, text in SIZES:
            radio = QRadioButton(text)
            radio.toggled.connect(self.changed)
            self.size_group.addButton(radio)
            size_row.addWidget(radio)
            self.size_radio[key] = radio
        size_row.addStretch(1)
        window.addLayout(size_row)
        window.addWidget(label("Body text stays at least 14 px.", "muted"))
        self.remember = self._check(window, "Remember window size",
                                    "gitfurl starts with the size it had when you closed it. "
                                    "Where it opens is up to your desktop.")
        self.motion = self._check(window, "Reduce motion",
                                  "The classic window's page glide. This window has no motion "
                                  "to reduce.")
        self.classic = self._check(window, "Use the classic window",
                                   "When on, gitfurl opens the classic window at start. "
                                   "gitfurl --qt still opens this one.")

        save_row = QHBoxLayout()
        self.save_btn = QPushButton("Save", objectName="primary")
        self.save_btn.clicked.connect(self.save)
        save_row.addWidget(self.save_btn)
        self.status = label("", "savestatus")
        save_row.addWidget(self.status, 1)
        lay.addLayout(save_row)
        self.files_note = label("", "muted")
        lay.addWidget(self.files_note)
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
        self.remember.setChecked(view.remember_size)
        self.motion.setChecked(view.reduced_motion)
        self.classic.setChecked(view.window == "classic")
        self.detailed.setChecked(inst.detailed_log)
        self.scan.setChecked(inst.scan)
        self.changes.setChecked(inst.show_changes)
        self.find.setChecked(inst.find_program)
        self.prefix_place.setText(short_home(prefixes_root()))
        view_path = viewprefs.prefs_path()
        self.files_note.setText(f"Saved in {short_home(view_path)} and "
                                f"{installprefs.path_for().name} beside it.")
        self.loading = False
        self._status("", "")

    def chosen(self) -> tuple[viewprefs.ViewPrefs, installprefs.InstallPrefs]:
        """The settings the controls show, over what the files hold (other keys are kept)."""
        size = next(k for k, r in self.size_radio.items() if r.isChecked())
        view = replace(viewprefs.load(), text_size=size, remember_size=self.remember.isChecked(),
                       reduced_motion=self.motion.isChecked(),
                       window="classic" if self.classic.isChecked() else "booklet")
        inst = replace(installprefs.load(), detailed_log=self.detailed.isChecked(),
                       scan=self.scan.isChecked(), show_changes=self.changes.isChecked(),
                       find_program=self.find.isChecked())
        return view, inst

    def changed(self, *_a) -> None:
        if not self.loading:
            self._status("Not saved yet.", "pending")

    def save(self) -> bool:
        view, inst = self.chosen()
        problem = viewprefs.save(view) or installprefs.save(inst)
        if problem:
            self._status(f"Not saved: {problem}", "error")
            return False
        if self.apply is not None:
            self.apply(view, inst)
        self._status("Saved. Text size applies now; the window choice at the next start.",
                     "saved")
        return True

    def _status(self, text: str, state: str) -> None:
        self.status.setText(text)
        restyle(self.status, state=state)

    def open_prefixes(self) -> None:
        root = prefixes_root()
        problem = (self.open_folder_fn(root) if root.is_dir()
                   else "The folder does not exist yet; the first run creates it.")
        if problem:
            self._status(problem, "error")
