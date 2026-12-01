"""The booklet window (Qt Widgets): one page for one installer.

1 Pick your installer (the needed box, beside the house that builds as the run goes),
2 Check the plan, 3 Build it (one button, a collapsed Advanced section), the approval with the
full plan in a scroll box, a thin progress bar while running, and What happened. Nothing runs
before the approval; Stop stops only what gitfurl started.
"""
from __future__ import annotations

import shutil
import sys
import threading
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import (
    QFont,
    QFontDatabase,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from gitfurl import __version__, activity, installprefs, route, theme, viewprefs
from gitfurl import planview as core
from gitfurl import summary as whatmod
from gitfurl import timeline as tlmod
from gitfurl.prefixes import list_prefixes, prefixes_root
from gitfurl.qt import model, style
from gitfurl.qt.blocks import BlockBand, KnobBlock, block_pixmap
from gitfurl.qt.common import (  # noqa: F401 - mono_box and BOX_LINES for tests
    BOX_LINES,
    CONTENT_MAX,
    clear,
    label,
    mono_box,
    restyle,
    scroll_page,
)
from gitfurl.qt.history_page import HistoryPage
from gitfurl.qt.house import HouseView
from gitfurl.qt.planbox import PlanView
from gitfurl.qt.prompt import SetupAsksDialog
from gitfurl.qt.settings_page import SettingsPage, short_home
from gitfurl.qt.style import S, stylesheet
from gitfurl.runner import describe_result, logs_root

WIDE = 1100  # from this window width, Check and Build sit side by side

NATIVE_STOP_LEAD = ("Stop ends the unpack between files. Files already written are kept and "
                    "nothing is deleted.")
WINE_STOP_LEAD = ("Stop ends Setup and the programs it started, and nothing else. Nothing is "
                  "deleted; partly installed files can remain.")
WINE_STOP_TEXT = ("Stop sends a polite stop to the installer gitfurl started and the programs "
                  "it started in its own group, waits 10 seconds, then forces whatever is "
                  "left. Then this prefix's Wine server is asked to exit (wineserver -k).\n\n"
                  "A program that moved itself out of the run's group, or (for Proton) the "
                  "runtime's own container, may keep running. The run is reported as "
                  "cancelled and the log is kept.")
EMPTY_LEAD = "Pick a setup.exe to start building"
# Closing while a run goes on: the classic window's question, then what this window does.
QUIT_TITLE = "Quit while running?"
QUIT_TEXT = ("Something is still running. Closing gitfurl now stops watching it and the log "
             "may be incomplete; the installer's own window may stay open.\n\nQuit anyway?")
QUIT_STOP_LINE = ("Quitting first stops the run, as Stop does, and closes any Setup question "
                  "without answering it.")
QUIT_WAIT_MS = 20000  # how long closing waits for the stopped run to end
HOUSE_WIDE, HOUSE_NARROW = 280, 150  # the house's side in pixels
NEEDED_COLOURS = {"installer": theme.WORKSHOP_BLUE, "archives": theme.WORKSHOP_LIME,
                  "prefix": theme.FOREST_SLATE}  # the needed box's blocks
NAV = (("build", "Build", theme.WORKSHOP_BLUE, 2),  # the rail's tabs: key, word, block, knobs
       ("history", "History", theme.WORKSHOP_LIME, 2),
       ("settings", "Settings", theme.WORKSHOP_YELLOW, 1))


def build_text(summary: str) -> str:
    """Build it's text: the approval summary without its first line, which says how (Check
    already does): where the files go, and the Wine note when there is one."""
    return "\n".join(summary.splitlines()[1:])


def step_header(number: int, title: str) -> QWidget:
    """A booklet step: a large light numeral and its title."""
    box = QWidget()
    row = QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(S["md"])
    row.addWidget(label(str(number), "numeral", wrap=False))
    row.addWidget(label(title, "steptitle", wrap=False), 1, Qt.AlignVCenter)
    return box


class TextDialog(QDialog):
    """1-3 plain sentences, then (optionally) text in fixed-height scroll boxes, then the
    buttons. Cancel is the default; the dialog keeps a fixed, modest size."""

    def __init__(self, parent, title: str, lead: str, text: str = "", ok: str | None = None,
                 cancel: str = "Cancel", tabs=None, sections=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(S["xl"], S["xl"], S["xl"], S["lg"])
        lay.setSpacing(S["md"])
        self.lead = label(lead, "lead")
        lay.addWidget(self.lead)
        self.boxes: dict[str, QPlainTextEdit] = {}
        self.plan: PlanView | None = None
        if sections:
            self.plan = self.boxes["plan"] = PlanView(sections)
            lay.addWidget(self.plan)
        elif tabs:
            self.tabs = QTabWidget()
            for name, body in tabs:
                self.boxes[name] = mono_box(body, BOX_LINES + 6)
                self.tabs.addTab(self.boxes[name], name)
            lay.addWidget(self.tabs)
        elif text:
            self.boxes["plan"] = mono_box(text)
            lay.addWidget(self.boxes["plan"])
        row = QHBoxLayout()
        row.addStretch(1)
        self.ok = QPushButton(ok) if ok else None
        if self.ok is not None:
            self.ok.setAutoDefault(False)
            self.ok.clicked.connect(self.accept)
            row.addWidget(self.ok)
        self.cancel = QPushButton(cancel)
        self.cancel.setDefault(True)
        self.cancel.clicked.connect(self.reject)
        row.addWidget(self.cancel)
        lay.addLayout(row)
        width = 820 if tabs else 720
        self.setFixedWidth(width)
        self.setFixedHeight(lay.totalHeightForWidth(width) if lay.hasHeightForWidth()
                            else self.sizeHint().height())
        self.cancel.setFocus()

    @property
    def box(self) -> QPlainTextEdit | None:
        return next(iter(self.boxes.values()), None)


class Worker(QThread):
    """Runs fn(emit) off the UI thread; emit() and the end reach the window as signals."""

    sample = Signal(object)
    ended = Signal(str, object)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            value = self.fn(self.sample.emit)
        except Exception as exc:  # noqa: BLE001 - reported in What happened
            self.ended.emit("error", exc)
        else:
            self.ended.emit("ok", value)


class BookletWindow(QMainWindow):
    def __init__(self, which=shutil.which):
        super().__init__()
        self.which = which
        self.create_prefix = route.native_prefix_create  # how a native run makes its prefix
        # the saved defaults (Settings): only the detailed log applies to this window's runs
        self.opts = model.Options(detailed_log=installprefs.load().detailed_log)
        self.switches: dict[str, QCheckBox] = {}
        self.entered: dict = {}  # page key: called when the page is shown
        self.installer = ""
        self.title_override: str | None = None
        self.done_prefix: str | None = None  # the prefix of a finished run of this installer
        self.page = model.Booklet()
        self.run: dict | None = None
        self.last: dict | None = None  # the finished run: what, result text, log, timeline
        self.house_state = model.house_for([])
        self.narrow = False
        self.strip_state = (None, 0)  # the strip's current stage and done count
        self.asks: list[SetupAsksDialog] = []  # Setup's message boxes shown during this run
        self.setWindowTitle("gitfurl")
        self._build()
        self.entered["build"] = self.refresh_games
        self.refresh_games()
        self.refresh()

    # --- building ------------------------------------------------------------------------
    def _build(self):
        root = QWidget()
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        side = QFrame(objectName="side")
        side.setFixedWidth(200)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, S["lg"])
        sl.setSpacing(S["xs"])
        sl.addWidget(BlockBand())
        mark = label("gitfurl", "wordmark")
        mark.setContentsMargins(S["lg"], S["lg"], S["lg"], S["lg"])
        sl.addWidget(mark)
        self.nav: dict[str, QPushButton] = {}
        group = QButtonGroup(side)
        group.setExclusive(True)
        for key, text, accent, knobs in NAV:
            tab = QPushButton(text, objectName="navtab")
            tab.setProperty("accent", key)
            tab.setCheckable(True)
            tab.setIcon(QIcon(block_pixmap(accent, knobs, 24)))
            tab.setIconSize(QSize(24, 24))
            tab.setCursor(Qt.PointingHandCursor)
            tab.clicked.connect(lambda _on=False, k=key: self.show_page(k))
            group.addButton(tab)
            sl.addWidget(tab)
            self.nav[key] = tab
        sl.addStretch(1)
        version = label(f"v{__version__}", "version")
        version.setContentsMargins(S["lg"], 0, S["lg"], 0)
        sl.addWidget(version)
        outer.addWidget(side)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)

        page = QWidget(objectName="page")
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget(objectName="page")
        centre = QHBoxLayout(body)
        centre.setContentsMargins(S["xl"], S["xl"], S["xl"], S["lg"])
        column = QWidget(objectName="page")
        column.setMaximumWidth(CONTENT_MAX)
        centre.addStretch(0)
        centre.addWidget(column, 1)
        centre.addStretch(0)
        self.body = lay = QVBoxLayout(column)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(S["lg"])
        self.games_note = label("", "warn")  # the games folder: a lost drive, old prefixes
        self.games_note.hide()
        lay.addWidget(self.games_note)
        self.scroll.setWidget(body)
        pl.addWidget(self.scroll, 1)
        self.pages = {"build": page, "history": self._history_page(),
                      "settings": self._settings_page()}
        for widget in self.pages.values():
            self.stack.addWidget(widget)
        self.setCentralWidget(root)
        for seq, key in (("Ctrl+1", "build"), ("Ctrl+2", "history"), ("Ctrl+3", "settings"),
                         ("Ctrl+,", "settings")):
            QShortcut(QKeySequence(seq), self, activated=lambda k=key: self.show_page(k))
        self.show_page("build")

        # 1 Pick your installer: the needed box, beside the house
        header = QHBoxLayout()
        header.setSpacing(S["xl"])
        left = QVBoxLayout()
        left.setSpacing(S["sm"])
        top = QHBoxLayout()
        top.addWidget(step_header(1, "Pick your installer"))
        self.choose = QPushButton("Choose installer\u2026")
        self.choose.clicked.connect(self.choose_installer)
        top.addWidget(self.choose, 0, Qt.AlignVCenter)
        top.addStretch(1)
        left.addLayout(top)
        self.title = QLineEdit(objectName="title")
        self.title.setPlaceholderText("No installer yet")
        self.title.editingFinished.connect(self._title_edited)
        left.addWidget(self.title)
        self.needed = QFrame(objectName="needed")
        self.needed_grid = QGridLayout(self.needed)
        self.needed_grid.setContentsMargins(S["md"], S["md"], S["lg"], S["md"])
        self.needed_grid.setHorizontalSpacing(S["md"])
        self.needed_grid.setVerticalSpacing(S["sm"])
        needed_row = QHBoxLayout()
        needed_row.addWidget(self.needed)
        needed_row.addStretch(1)
        left.addLayout(needed_row)
        left.addStretch(1)
        header.addLayout(left, 1)
        right = QVBoxLayout()
        right.setSpacing(S["xs"])
        self.house = HouseView(HOUSE_WIDE)
        right.addWidget(self.house, 0, Qt.AlignHCenter)
        self.house_label = label("", "houselabel", wrap=False)
        self.house_label.setAlignment(Qt.AlignHCenter)
        right.addWidget(self.house_label)
        self.strip = QHBoxLayout()
        self.strip.setSpacing(S["sm"])
        right.addLayout(self.strip)
        header.addLayout(right, 0)
        lay.addLayout(header)

        # 2 Check the plan | 3 Build it
        self.sections = QBoxLayout(QBoxLayout.LeftToRight)
        self.sections.setSpacing(S["xl"])
        self.check_col = QWidget()
        check_col = QVBoxLayout(self.check_col)
        check_col.setContentsMargins(0, 0, 0, 0)
        check_col.setSpacing(S["sm"])
        check_col.addWidget(step_header(2, "Check the plan"))
        self.check_box = check = QFrame(objectName="section")
        cl = QVBoxLayout(check)
        cl.setContentsMargins(S["lg"], S["lg"], S["lg"], S["lg"])
        cl.setSpacing(S["sm"])
        self.how = label()
        cl.addWidget(self.how)
        self.checks = QVBoxLayout()
        cl.addLayout(self.checks)
        self.crc_box = QCheckBox("Read it anyway (for this installer only)")
        self.crc_lead = label("This archive's table of contents fails its checksum. If you "
                              "trust where it came from, gitfurl can read it anyway.", "warn")
        self.crc_box.toggled.connect(lambda on: self._set(accept_bad_index_crc=on))
        cl.addWidget(self.crc_lead)
        cl.addWidget(self.crc_box)
        check_col.addWidget(check)
        check_col.addStretch(1)
        build_col = QVBoxLayout()
        build_col.setSpacing(S["sm"])
        build_col.addWidget(step_header(3, "Build it"))
        self.build_box = approve = QFrame(objectName="section")
        al = QVBoxLayout(approve)
        al.setContentsMargins(S["lg"], S["lg"], S["lg"], S["lg"])
        al.setSpacing(S["md"])
        self.summary = label()
        al.addWidget(self.summary)
        row = QHBoxLayout()
        self.install = QPushButton("Build it", objectName="primary")
        self.install.clicked.connect(self.install_clicked)
        row.addWidget(self.install)
        self.reason = label("", "muted")
        row.addWidget(self.reason, 1)
        al.addLayout(row)
        self.adv_toggle = QPushButton("Advanced \u25b8", objectName="link")
        self.adv_toggle.clicked.connect(self.toggle_advanced)
        al.addWidget(self.adv_toggle, 0, Qt.AlignLeft)
        self.advanced = QScrollArea(objectName="advanced")
        self.advanced.setWidgetResizable(True)
        self.advanced.setFixedHeight(200)
        self.advanced.setWidget(self._advanced_rows())
        self.advanced.hide()
        al.addWidget(self.advanced)
        build_col.addWidget(approve)
        build_col.addStretch(1)
        self.sections.addWidget(self.check_col, 1)
        self.sections.addLayout(build_col, 1)
        lay.addLayout(self.sections)

        # What happened
        self.what = QFrame(objectName="section")
        wrow0 = QHBoxLayout(self.what)
        wrow0.setContentsMargins(S["lg"], S["lg"], S["lg"], S["lg"])
        wrow0.setSpacing(S["lg"])
        self.small_house = HouseView(72)
        self.small_house.show_house(model.House(3, True))
        wrow0.addWidget(self.small_house, 0, Qt.AlignTop)
        wl = QVBoxLayout()
        wl.setSpacing(S["xs"])
        self.outcome = label("", "outcome")
        self.where = label()
        self.next = label()
        for w in (self.outcome, self.where, self.next):
            wl.addWidget(w)
        wrow = QHBoxLayout()
        self.open_btn = QPushButton("Open folder")
        self.open_btn.clicked.connect(self.open_folder)
        self.details_btn = QPushButton("Details")
        self.details_btn.clicked.connect(self.show_details)
        self.keep_btn = QPushButton("Try again and keep them")
        self.keep_btn.clicked.connect(self.retry_keeping)
        for b in (self.open_btn, self.details_btn, self.keep_btn):
            wrow.addWidget(b)
        wrow.addStretch(1)
        wl.addLayout(wrow)
        wrow0.addLayout(wl, 1)
        self.what.hide()
        lay.addWidget(self.what)
        lay.addStretch(1)  # the free space stays below What happened

        self.footer = QFrame(objectName="footer")
        fl = QHBoxLayout(self.footer)
        fl.setContentsMargins(S["xl"], S["sm"], S["xl"], S["sm"])
        self.stage_line = label("", "muted", wrap=False)
        fl.addWidget(self.stage_line)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        fl.addWidget(self.bar, 1)
        self.stop = QPushButton("Stop")
        self.stop.clicked.connect(self.stop_clicked)
        fl.addWidget(self.stop)
        self.footer.hide()
        pl.addWidget(self.footer)

    # --- the rail's pages ------------------------------------------------------------------
    def show_page(self, key: str) -> None:
        self.stack.setCurrentWidget(self.pages[key])
        self.nav[key].setChecked(True)
        for k, tab in self.nav.items():
            restyle(tab, selected="true" if k == key else "false")
        self.current_page = key
        entered = self.entered.get(key)
        if entered is not None:
            entered()

    def _history_page(self) -> QWidget:
        self.history = HistoryPage()
        self.entered["history"] = self.history.reload  # read the log folder when shown
        return self.history.widget

    def _settings_page(self) -> QWidget:
        self.settings = SettingsPage(apply=self.apply_settings,
                                     tell=lambda title, text: self.notice(title, text),
                                     busy=lambda: self.run is not None,
                                     games_saved=self.games_changed)
        return self.settings.widget

    def refresh_games(self) -> None:
        """The Build page's games folder note (as the classic window's Library shows it)."""
        note = core.games_folder_note(short_home)
        self.games_note.setText(note)
        self.games_note.setVisible(bool(note))

    def games_changed(self) -> None:
        """After Settings saved another games folder: new prefixes go there."""
        self.refresh_games()
        self._fill_prefixes()
        if self.opts.existing_prefix and self.prefix_pick.currentData() != \
                self.opts.existing_prefix:
            self.opts.existing_prefix = ""  # not in the games folder now in use
        self.refresh()

    def apply_settings(self, view, install) -> None:
        """After Settings' Save: the text size now, the detailed-log switch for new runs."""
        if style.TEXT_SCALE != view.scale:
            style.TEXT_SCALE = view.scale
            app = QApplication.instance()
            if app is not None:
                app.setStyleSheet(stylesheet())
        if self.run is None:
            self.switches["detailed_log"].setChecked(install.detailed_log)

    def closeEvent(self, event):  # noqa: N802 - Qt's name
        """While a run goes on: ask first (Cancel is the default; no keeps it running). Yes
        stops the run through its control, closes any Setup question (sending nothing) and
        waits a bounded time for the worker thread to end; if it has not ended, the window
        stays open and says so. With Remember window size on (saved in Settings), keep this
        size for the next start. Nothing is written otherwise."""
        run = self.run
        if run is not None:
            if not self.confirm(TextDialog(self, QUIT_TITLE, QUIT_TEXT, QUIT_STOP_LINE,
                                           ok="Quit", cancel="Keep running")):
                event.ignore()
                return
            if self.run is run and not self.stop_for_quit(run):
                event.ignore()
                self.notice("Quit while running?", "The run is still stopping; nothing was "
                            "closed. Try again in a moment.")
                return
        prefs = viewprefs.load()
        if prefs.remember_size:
            viewprefs.save(replace(prefs, size=f"{self.width()}x{self.height()}"))
        super().closeEvent(event)

    def _row(self, lay, widget, note):
        lay.addWidget(widget)
        if note:
            n = label(note, "muted")
            n.setContentsMargins(28, 0, 0, S["xs"])
            lay.addWidget(n)

    def _switch(self, lay, text, note, key):
        box = QCheckBox(text)
        box.setChecked(getattr(self.opts, key))
        box.toggled.connect(lambda on: self._set(**{key: on}))
        self._row(lay, box, note)
        self.switches[key] = box
        return box

    def _advanced_rows(self) -> QWidget:
        inner = QWidget(objectName="advancedinner")
        lay = QVBoxLayout(inner)
        lay.setSpacing(S["xs"])
        lay.addWidget(label("Install into an existing prefix"))
        self.prefix_pick = QComboBox()
        self.prefix_pick.currentIndexChanged.connect(self._prefix_picked)
        self._row(lay, self.prefix_pick, "")
        lay.addWidget(label(core.DEST_TITLE))
        self.dest = QLineEdit()
        self.dest.setPlaceholderText("C:\\Games\\<prefix>")
        self.dest.editingFinished.connect(lambda: self._set(destination=self.dest.text()))
        self._row(lay, self.dest, core.DEST_NOTE)
        self.dest_wine = label(core.DEST_WINE, "muted")  # shown on the Wine/Proton route
        self.dest_wine.setContentsMargins(28, 0, 0, S["xs"])
        lay.addWidget(self.dest_wine)
        self._switch(lay, "Limit memory", "Slows, then stops, a run that uses too much memory.",
                     "memory_limit")
        self._switch(lay, "Use the game's own Setup instead",
                     "Setup runs under Wine and does all of its own steps.", "setup_instead")
        self._switch(lay, "Install without Setup's windows (Inno Setup only)",
                     "Setup runs without its own windows and takes its default answers. If it "
                     "opens a message box, gitfurl shows it to you; nothing is answered "
                     "without you.", "unattended")
        lay.addWidget(label("Runtime for Setup"))
        group = QButtonGroup(inner)
        rt = QHBoxLayout()
        for key, text in (("wine", "Wine"), ("proton", "Proton")):
            radio = QRadioButton(text)
            radio.setChecked(self.opts.runtime == key)
            radio.toggled.connect(lambda on, k=key: on and self._runtime(k))
            group.addButton(radio)
            rt.addWidget(radio)
        rt.addStretch(1)
        lay.addLayout(rt)
        self.proton = QLineEdit()
        self.proton.setPlaceholderText("Proton folder (optional)")
        self.proton.editingFinished.connect(lambda: self._set(proton_path=self.proton.text()))
        self.proton.hide()
        lay.addWidget(self.proton)
        self._switch(lay, "Let Wine offer Mono and Gecko", "Wine may then download them.",
                     "wine_addons")
        self._switch(lay, "Link archives under the names Setup expects",
                     "For numbered archives with other names; nothing is renamed.",
                     "link_names")
        self._switch(lay, "Add the setup's registry entries and shortcuts",
                     "After an unpack, where gitfurl can write them exactly.", "setup_entries")
        self._switch(lay, "Write a detailed log", "Also keeps an event log next to the run log.",
                     "detailed_log")
        lay.addStretch(1)
        self._fill_prefixes()
        return inner

    def _fill_prefixes(self):
        self.prefix_pick.blockSignals(True)
        self.prefix_pick.clear()
        self.prefix_pick.addItem("No: a new prefix named after the game", "")
        for name in list_prefixes():
            self.prefix_pick.addItem(name, name)
        index = self.prefix_pick.findData(self.opts.existing_prefix)
        self.prefix_pick.setCurrentIndex(max(index, 0))
        self.prefix_pick.blockSignals(False)

    # --- state -----------------------------------------------------------------------------
    def _set(self, **changes):
        for key, value in changes.items():
            setattr(self.opts, key, value)
        self.refresh()

    def _runtime(self, key):
        self.proton.setVisible(key == "proton")
        self._set(runtime=key)

    def _prefix_picked(self, _index):
        self._set(existing_prefix=self.prefix_pick.currentData() or "")

    def _title_edited(self):
        text = self.title.text().strip()
        if self.page.installer is not None and text and text != self.page.title:
            self.title_override = text
            self.refresh()

    def set_installer(self, path: str):
        """A new installer: its own name, and the CRC opt-ins back to off."""
        self.installer = path
        self.title_override = None
        self.opts.accept_bad_index_crc = self.opts.keep_bad_file_crc = False
        self.last = None
        self.done_prefix = None
        self.what.hide()
        self._fit()
        self.refresh()

    def attach_disc(self, image: Path) -> str | None:
        """Hook for disc images (gitfurl.media on the disc-images branch): attach the picked
        image and return the setup program on it, or None when that is not possible."""
        return None

    def choose_installer(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose the installer", str(Path.home()),
            "Installers (*.exe *.EXE *.iso *.ISO);;All files (*)")
        if not path:
            return
        if path.lower().endswith(".iso"):
            setup = self.attach_disc(Path(path))
            if setup is None:
                self.notice("Disc images", "This window cannot open disc images yet. Choose "
                            "the setup program on the mounted disc instead.")
                return
            path = setup
        self.set_installer(path)

    def refresh(self):
        try:
            opts = self.opts
            if self.done_prefix:  # after a run: this page shows that run's prefix
                opts = replace(opts, existing_prefix=self.done_prefix)
            self.page = model.prepare(self.installer, opts, self.title_override, self.which)
            if self.done_prefix:
                self.page.problems, self.page.done = [], True
        except Exception as exc:  # noqa: BLE001 - shown; nothing runs
            self.page = model.Booklet(problems=[f"The plan could not be made: {exc}"])
        page = self.page
        if not self.title.hasFocus() or page.installer is None:
            self.title.setText(page.title)
        self._fill_needed(page)
        if self.run is None and self.last is None:
            self.set_house(model.house_for(page.stages))
            self._fill_strip(page.stages)
        self.how.setText(page.how)
        self.how.setVisible(bool(page.how) and not self.narrow)
        self._fill_checks(page)
        self.crc_lead.setVisible(page.crc_offer or self.opts.accept_bad_index_crc)
        self.crc_box.setVisible(page.crc_offer or self.opts.accept_bad_index_crc)
        self.dest_wine.setVisible(page.route == "wine")
        self.summary.setText(build_text(page.summary) or ("Pick an installer first; the plan shows here."
                                              if page.installer is None else ""))
        busy = self.run is not None
        self.install.setEnabled(page.ready and not busy)
        why = ("A run is in progress." if busy else
               "Done. Choose another installer for the next game." if page.done else
               "" if page.ready or page.installer is None else
               "Build it is off until the checks pass.")
        self.reason.setText(why)
        self.choose.setEnabled(not busy)

    def set_house(self, house: model.House):
        self.house_state = house
        self.house.show_house(house)
        self.house_label.setText(house.label)
        restyle(self.house_label, failed="true" if house.failed else "false")

    def _fill_needed(self, page):
        clear(self.needed_grid)
        rows = page.needed()
        self.needed.setVisible(bool(rows))
        for i, (count, what, kind) in enumerate(rows):
            if count:
                chip = label(count, "chip", wrap=False)
                chip.setAlignment(Qt.AlignCenter)
                self.needed_grid.addWidget(chip, i, 0)
                block = KnobBlock(NEEDED_COLOURS.get(kind, theme.PAPER_BORDER), 2, "", 26)
                block.setObjectName("block")
                block.setProperty("kind", kind)
                self.needed_grid.addWidget(block, i, 1, Qt.AlignVCenter)
            self.needed_grid.addWidget(label(what, "dest" if not count else None, wrap=False),
                                       i, 2 if count else 1, 1, 1 if count else 2)

    def _fill_strip(self, stages, current: int | None = None, done: int = 0):
        """The route's stages under the house: done ones get a check mark, the current one
        is bold."""
        clear(self.strip)
        self.strip_state = (current, done)
        self.strip.addStretch(1)
        for i, name in enumerate(stages):
            if i:
                self.strip.addWidget(label("\u21e8", "arrow", wrap=False))
            state = "done" if i < done else "current" if i == current else "todo"
            num = label("\u2713" if state == "done" else str(i + 1), "stagenum", wrap=False)
            text = label(name, "stagename", wrap=False)
            text.setVisible(not self.narrow or state == "current")
            for w in (num, text):
                restyle(w, state=state)
                self.strip.addWidget(w)
        self.strip.addStretch(1)

    def _fill_checks(self, page):
        clear(self.checks)
        if page.installer is None and not page.problems:
            self.checks.addWidget(label("Nothing to check yet.", "muted"))
            return
        for problem in page.problems:
            self.checks.addWidget(label("\u2717 " + problem, "fail"))
        if page.ready:
            for line in [] if self.narrow else page.checks():
                self.checks.addWidget(label("\u2713 " + line, "ok"))
            self.checks.addWidget(label("\u2713 Ready to build.", "ok"))
        elif page.done:
            self.checks.addWidget(label("\u2713 Built: see What happened below.", "ok"))

    def toggle_advanced(self):
        show = self.advanced.isHidden()
        self.advanced.setVisible(show)
        self.adv_toggle.setText("Advanced \u25be" if show else "Advanced \u25b8")
        if show:
            self._fill_prefixes()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        wide = self.width() >= WIDE
        if self.narrow == wide:
            self.narrow = not wide
            stages = self.run["page"].stages if self.run else self.page.stages
            self._fill_strip(stages, *self.strip_state)
            self._fit()
            self.refresh()
        self.sections.setDirection(QBoxLayout.LeftToRight if wide else QBoxLayout.TopToBottom)
        self.house.set_side(HOUSE_WIDE if wide else HOUSE_NARROW)
        self.body.setSpacing(S["lg"] if wide else S["md"])

    def _fit(self):
        """On a narrow window, What happened takes the place of the Check section."""
        self.check_col.setVisible(not (self.narrow and self.what.isVisibleTo(self)))

    # --- dialogs ---------------------------------------------------------------------------
    def confirm(self, dialog: TextDialog) -> bool:
        """True only when the approve button was pressed (tests replace this)."""
        return dialog.exec() == QDialog.Accepted

    def notice(self, title: str, lead: str, text: str = ""):
        self.confirm(TextDialog(self, title, lead, text, cancel="Close"))

    # --- the run ---------------------------------------------------------------------------
    def install_clicked(self):
        if self.run is not None:
            return
        stop = core.games_blocked_text("Nothing was run.")
        if stop:  # the games folder chosen in Settings cannot be used now (as in the classic)
            self.notice("Games folder", stop)
            return
        self.refresh()  # decide from the files as they are now
        page, opts = self.page, self.opts
        if not page.ready:
            return
        try:
            if page.route == "native":
                full = model.native_full_text(page, opts)
                wine = None
            else:
                now = datetime.now()
                wine = model.wine_plan(page, opts, now)
                full = wine[2]
        except (ValueError, OSError) as exc:
            self.notice("Cannot build", "The plan could not be made. Nothing was run.",
                        str(exc))
            return
        sections = core.plan_sections(
            full, page.summary, page.destination if page.route == "native" else "",
            page.prefix, page.create, opts.runtime)
        dialog = TextDialog(self, "Install this game?", page.summary, ok="Install",
                            sections=sections)
        if not self.confirm(dialog):
            return
        if wine is None:
            self.start_native(page, opts)
        else:
            self.start_wine(page, opts, *wine[:2])

    def _timeline(self, page, prefix: Path, target=None):
        tl = tlmod.Timeline()
        tlmod.plan_entries(tl, page.det, page.choice, prefix, prefix.is_dir(), page.create,
                           target, self.opts.setup_entries)
        tlmod.approval_entry(tl, "window")
        return tl

    def _begin(self, kind, control, tl, fn, plan=None):
        self.run = {"kind": kind, "control": control, "timeline": tl, "notes": [],
                    "stage": 0, "page": self.page, "stopping": False, "plan": plan}
        self.asks = []
        self.last = None
        self.what.hide()
        self._fit()
        self.footer.show()
        self.stop.setEnabled(True)
        self.bar.setValue(0)
        self._show_stage(0)
        worker = Worker(fn)
        worker.sample.connect(self._sample)
        worker.ended.connect(self._ended)
        self.run["worker"] = worker
        self.refresh()
        worker.start()

    def start_native(self, page, opts):
        plan = page.native_plan
        xplan = plan.extract
        control = route.NativeControl()
        tl = self._timeline(page, xplan.prefix, xplan.target)
        record = activity.Activity()
        create = self.create_prefix

        def work(emit):
            return route.perform_native(
                plan, control, memory_limit=opts.memory_limit,
                on_progress=lambda d, t, e: emit(core.NativeSample(d, t, e)), on_note=emit,
                detailed_log=opts.detailed_log, timeline=tl, activity=record, create=create)

        self._begin("native", control, tl, work)

    def start_wine(self, page, opts, plan, staging):
        from gitfurl.namelinks import run_staged
        from gitfurl.runner import RunControl, RunOptions, run_tracked

        control = RunControl()
        tl = self._timeline(page, plan.prefix)
        tool = self.which("umu-run" if opts.runtime == "proton" else "wine")
        create = not plan.prefix.is_dir()

        def work(emit):
            # Setup's own message boxes (unattended runs): the bridge hands each box to this
            # window's thread through the worker's signal and waits for the dialog's answer.
            options = RunOptions(on_progress=emit, progress_interval=3.0,
                                 detailed_log=opts.detailed_log, control=control, on_note=emit,
                                 stall_after_s=core.WINDOW_STALL_S, timeline=tl,
                                 on_prompt=core.PromptBridge(emit))
            return run_staged(staging, lambda: run_tracked(plan, tool, create, False,
                                                           options=options), on_line=emit)

        self._begin("wine", control, tl, work, plan)

    def _show_stage(self, index: int):
        run = self.run
        stages = run["page"].stages
        index = min(index, len(stages) - 2)
        run["stage"] = index
        self._fill_strip(stages, index, done=index)
        self.set_house(model.house_for(stages, index))
        what = "Stopping" if run["stopping"] else stages[index]
        self.stage_line.setText(f"Stage {index + 1} of {len(stages) - 1}: {what}")

    def _sample(self, smp):
        run = self.run
        if run is None:
            return
        if isinstance(smp, core.PromptRequest):  # Setup's own message box: ask the user
            self.ask_setup(smp)
            return
        if isinstance(smp, str):
            run["notes"].append(smp)
            return
        stages = run["page"].stages
        work = 1 if stages[0] == "Create the prefix" else 0
        if run["stage"] != work:
            self._show_stage(work)
        if isinstance(smp, core.NativeSample):
            self.bar.setValue(int(smp.percent))

    def ask_setup(self, req) -> SetupAsksDialog:
        """Show one of Setup's message boxes; the answer (or None) goes back to the run."""
        self.stage_line.setText(f"Setup asks: {req.prompt.one_line}")
        dialog = SetupAsksDialog(self, req.prompt, req.reply.put)
        self.asks.append(dialog)
        dialog.show()
        return dialog

    def stop_clicked(self):
        run = self.run
        if run is None or run["stopping"]:
            return
        native = run["kind"] == "native"
        dialog = TextDialog(self, "Stop the run?", NATIVE_STOP_LEAD if native else WINE_STOP_LEAD,
                            core.NATIVE_STOP_LINE if native else WINE_STOP_TEXT, ok="Stop",
                            cancel="Keep running")
        if not self.confirm(dialog) or self.run is not run:
            return
        run["stopping"] = True
        self.stop.setEnabled(False)
        self._show_stage(run["stage"])
        run["timeline"].add("note", "You pressed Stop", "you confirmed the Stop dialog; only "
                            "what gitfurl started is stopped")
        threading.Thread(target=run["control"].request_stop, daemon=True).start()

    def stop_for_quit(self, run) -> bool:
        """Stop `run` for closing the window; True once its worker thread has ended."""
        if not run["stopping"]:
            run["stopping"] = True
            self.stop.setEnabled(False)
            run["timeline"].add("note", "You closed the window", "you confirmed quitting while "
                                "running; only what gitfurl started is stopped")
            threading.Thread(target=run["control"].request_stop, daemon=True).start()
        for dialog in self.asks:
            dialog.finish(None)  # sends nothing to Setup
        return run["worker"].wait(QUIT_WAIT_MS)

    def _ended(self, state, value):
        run, self.run = self.run, None
        run["worker"].wait()
        page, tl = run["page"], run["timeline"]
        log = None
        if state == "error":
            what = whatmod.WhatHappened(f"The run failed: {value}", next="see Details.",
                                        tone=whatmod.FAIL)
            result = str(value)
        elif run["kind"] == "native":
            xplan = page.native_plan.extract
            res = value.result
            what = whatmod.native(res.status if res else value.status,
                                  res.result if res else None, xplan.target, page.prefix,
                                  tl.entries(), core.window_words(value.message or ""))
            result, _tone = core.native_end_text(value, None, run["notes"])
            log = res.log_path if res else None
        else:
            prefix = prefixes_root() / page.prefix
            plan = run["plan"]
            told = plan.unattended.target if plan is not None and plan.unattended else None
            report = getattr(value, "unattended", None)
            folder = (report.folder if report is not None and report.folder_exists
                      else prefix / "drive_c")
            what = whatmod.wine(value, page.prefix, run["control"].cancelled, told, folder,
                                None, tl.entries())
            facts = describe_result(value)
            result = (f"Installer exited with status {value.status}\n{facts or ''}\n"
                      f"Local log: {value.log_path}")
            log = value.log_path
        try:
            tl.save(logs_root(), page.prefix)
        except OSError:
            pass
        tl.end(*tlmod.end_words(what.outcome, what.where))
        stopped = run["stopping"] or what.outcome.startswith("You stopped")
        good = state == "ok" and not stopped and what.tone != whatmod.FAIL
        self.last = {"what": what, "result": result, "log": log, "timeline": tl, "good": good,
                     "crc": bool(state == "ok" and run["kind"] == "native" and value.result
                                 and value.result.result.crc_errors)}
        self.done_prefix = page.prefix if good else None
        stages = page.stages
        self.set_house(model.house_for(stages, run["stage"], "ok" if good else "fail"))
        self._fill_strip(stages, None if good else run["stage"],
                         done=len(stages) if good else run["stage"])
        self.footer.hide()
        self._show_what()
        self.refresh()

    def _show_what(self):
        what = self.last["what"]
        self.outcome.setText(what.outcome)
        restyle(self.outcome, tone=what.tone)
        self.where.setText(what.where)
        self.where.setVisible(bool(what.where))
        self.next.setText(f"Next: {what.next}" if what.next else "")
        self.next.setVisible(bool(what.next))
        self.open_btn.setEnabled(what.folder is not None)
        self.keep_btn.setVisible(self.last["crc"])
        self.small_house.setVisible(self.last["good"])
        self.what.show()
        self._fit()

    def open_folder(self):
        what = self.last["what"] if self.last else None
        problem = core.open_folder(what.folder) if what and what.folder else \
            "This run has no folder to show."
        if problem:
            self.notice("Open folder", "The folder could not be shown.", problem)

    def details_tabs(self) -> list[tuple[str, str]]:
        last = self.last
        what = last["what"]
        if last["log"] is not None:
            try:
                log = core.read_log_tail(Path(last["log"]))
            except OSError as exc:
                log = f"The run log could not be read: {exc.strerror or exc}"
        else:
            log = "This run wrote no log."
        return [("Summary", "\n".join(what.lines()) + "\n\nInventory\n"
                 + "\n".join(f"  {ln}" for ln in what.inventory)),
                ("Result", last["result"]), ("Timeline", last["timeline"].text()),
                ("Run log", log)]

    def show_details(self):
        if self.last is None:
            return
        self.confirm(TextDialog(self, "What happened: details", self.last["what"].outcome,
                                cancel="Close", tabs=self.details_tabs()))

    def retry_keeping(self):
        self.opts.keep_bad_file_crc = True
        self.done_prefix = None  # a new run, into a new prefix
        self.last = None
        self.refresh()
        self.install_clicked()


def load_fonts() -> None:
    """The bundled Open Sans (no download, nothing registered system-wide)."""
    folder = Path(__file__).resolve().parent.parent / "fonts"
    if (folder / "OpenSans.ttf").is_file():
        QFontDatabase.addApplicationFont(str(folder / "OpenSans.ttf"))


def application() -> QApplication:
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("gitfurl")
    QGuiApplication.setDesktopFileName("gitfurl")
    load_fonts()
    size = app.font().pointSizeF()
    font = QFont("Open Sans")
    if size > 0:
        font.setPointSizeF(size)
    app.setFont(font)
    app.setStyleSheet(stylesheet())
    return app


def run() -> int:
    prefs = viewprefs.load()
    style.TEXT_SCALE = prefs.scale  # the saved text size, before the stylesheet is made
    app = application()
    win = BookletWindow()
    width, height = (1440, 900)
    if prefs.remember_size and prefs.size:
        width, height = (int(n) for n in prefs.size.split("x"))
    win.resize(width, height)
    win.show()
    QTimer.singleShot(0, win.refresh)
    return app.exec()
