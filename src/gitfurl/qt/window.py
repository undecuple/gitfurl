"""The booklet window (Qt Widgets): one page for one installer.

1 Pick your installer (the needed box, beside the house that builds as the run goes),
2 Check the plan, 3 Build it (one button, a collapsed Advanced section), the approval with the
full plan in a scroll box, a thin progress bar while running, and What happened. Nothing runs
before the approval; Stop stops only what gitfurl started.

Each choice sits in its step, as the classic window offers it: a disc image is a part in step 1
(sub-step 1a, attached and detached through planview.DiscSlot and gitfurl.media), the ClamAV
scan is step 2's callout (2a), and step 3's "After a good run" (3a) holds the cleanup, the disc
image's delete (gitfurl.discdelete) and what the result step also shows.
"""
from __future__ import annotations

import os
import shutil
import sys
import threading
import traceback
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QSize,
    Qt,
    QThread,
    QtMsgType,
    QTimer,
    Signal,
    qInstallMessageHandler,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QFont,
    QFontDatabase,
    QGuiApplication,
    QColor,
    QIcon,
    QKeySequence,
    QPalette,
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
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from gitfurl import (
    __version__,
    activity,
    discdelete,
    installprefs,
    media,
    prefix_delete,
    prefixes,
    route,
    theme,
    viewprefs,
)
from gitfurl import planview as core
from gitfurl import hints as hintsmod
from gitfurl import scan as scanmod
from gitfurl import summary as whatmod
from gitfurl import timeline as tlmod
from gitfurl.cleanup import MODES, perform_cleanup, plan_cleanup
from gitfurl.gamesfolder import protected_roots
from gitfurl.prefixes import list_prefixes, prefixes_root
from gitfurl.qt import access, model, style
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
from gitfurl.qt.library_page import LibraryPage
from gitfurl.qt.notify import EndNotifier, end_line
from gitfurl.qt.house import HouseView
from gitfurl.qt.planbox import PlanView
from gitfurl.qt.prompt import SetupAsksDialog
from gitfurl.qt.routecard import RouteCardView
from gitfurl.qt.runview import RunView
from gitfurl.qt.support import SupportDialog, WineBanner
from gitfurl.qt.settings_page import SIZES, SettingsPage, short_home
from gitfurl.qt.style import S, stylesheet
from gitfurl.runner import describe_result, logs_root
from gitfurl.doctor import run_doctor
from gitfurl.safety import ROOT_MESSAGE, running_as_root

WIDE = 1100  # from this window width, Check and Build sit side by side

NATIVE_STOP_LEAD = ("Stop ends the unpack between files. Files already written are kept and "
                    "nothing is deleted.")
WINE_STOP_LEAD = ("Stop ends Setup and the programs it started, and nothing else. Nothing is "
                  "deleted; partly installed files can remain.")
WINE_STOP_TEXT = ("Stop sends a polite stop to the installer gitfurl started and the programs "
                  "it started in its own group, waits 10 seconds, then forces whatever is "
                  "left. Then, if this run started this prefix's Wine server, it is asked to "
                  "exit (wineserver -k); a server that was already running before the run is "
                  "left running.\n\n"
                  "A program that moved itself out of the run's group, or (for Proton) the "
                  "runtime's own container, may keep running. The run is reported as "
                  "cancelled and the log is kept.")
PORTABLE_STOP_TEXT = WINE_STOP_TEXT.replace(
    "Then, if this run started this prefix's Wine server, it is asked to exit (wineserver -k); "
    "a server that was already running before the run is left running.",
    "This was a portable run: the sandbox ends with the run's process group, so wineserver -k "
    "is not run.")
EMPTY_LEAD = "Pick a setup.exe to start building"
PREFIX_STOP_LEAD = ("Stop ends the prefix creation. The new folder is kept and marked incomplete, "
                    "so gitfurl will not use it.")
# Closing while a run goes on: the classic window's question, then what this window does.
QUIT_TITLE = "Quit while running?"
QUIT_TEXT = ("Something is still running. Closing gitfurl now stops watching it and the log "
             "may be incomplete; the installer's own window may stay open.\n\nQuit anyway?")
QUIT_STOP_LINE = ("Quitting first stops the run, as Stop does, and closes any Setup question "
                  "without answering it.")
QUIT_WAIT_MS = 20000  # how long closing waits for the stopped run to end
HOUSE_WIDE, HOUSE_NARROW = 280, 150  # the house's side in pixels
ACTIVITY_MS = 1000  # the run view reads the activity, the timeline and the log this often
CHOICES_HEIGHT = 200  # step 2b's questions scroll in a box of this height
NEEDED_COLOURS = {"installer": theme.WORKSHOP_BLUE, "archives": theme.WORKSHOP_LIME,
                  "prefix": theme.FOREST_SLATE, "disc": theme.WORKSHOP_ORANGE}  # its blocks
# Step 3's "After a good run" choice: cleanup.MODES in plain words.
CLEANUP_WORDS = {"none": "Keep the installer", "installer": "Delete the installer",
                 "folder": "Delete the installer's whole folder"}
CHANGES_SHORT = "What the installer changed"
MUTE_TITLE = "Mute Setup's sound"
MUTE_NOTE = ("Wine's audio drivers are off while Setup runs, so its music is not heard. The "
             "installed program keeps its sound.")
ADVANCED_MAX = 900  # Advanced's box grows to its rows up to this height, then scrolls
FIND_SHORT = "The installed program (a guess)"
DISC_LEAD = ("gitfurl detaches it when you choose another installer, press Detach or close the "
             "window.")
DELETE_TITLE = "Delete the disc image?"
NAV = (("build", "Build", theme.WORKSHOP_BLUE, 2),  # the rail's tabs: key, word, block, knobs
       ("library", "Library", theme.WORKSHOP_ORANGE, 2),
       ("history", "History", theme.WORKSHOP_LIME, 2),
       ("settings", "Settings", theme.WORKSHOP_YELLOW, 1))
KEYS = core.BOOKLET_SHORTCUTS  # the window's keys (Help > Keyboard shortcuts, the tooltips)
KEYS_TITLE = "Keyboard shortcuts"
NO_LOG = "No run log yet. A run you start from Build writes one; History lists past runs."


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


def inset(number: str, title: str = "") -> tuple[QFrame, QVBoxLayout, QHBoxLayout]:
    """A sub-step in its own inset box: a small number and a title (the booklet's sub-steps).
    Returns the box, its column and its title row (for the step's one control beside the
    number)."""
    box = QFrame(objectName="inset")
    lay = QVBoxLayout(box)
    lay.setContentsMargins(S["md"], S["xs"], S["md"], S["xs"])
    lay.setSpacing(S["xs"])
    head = QHBoxLayout()
    head.setSpacing(S["sm"])
    head.addWidget(label(number, "subnum", wrap=False))
    if title:
        head.addWidget(label(title, "subtitle", wrap=False))
    lay.addLayout(head)
    return box, lay, head


def synced(box: QCheckBox, on: bool) -> None:
    """Show `on` without calling the box's toggled handler."""
    if box.isChecked() != on:
        box.blockSignals(True)
        box.setChecked(on)
        box.blockSignals(False)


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
            self.tabs = access.name(QTabWidget(), title)
            access.name(self.tabs.tabBar(), f"{title}: parts")
            for name, body in tabs:
                self.boxes[name] = access.name(mono_box(body, BOX_LINES + 6), name)
                self.tabs.addTab(self.boxes[name], name)
            lay.addWidget(self.tabs)
        elif text:
            self.boxes["plan"] = access.name(mono_box(text), f"{title}: the full text")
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
        access.name(self, title, lead)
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
    # the start check's result, from its thread (planview.ScanStartCheck); queued to this one
    scan_checked = Signal(int, object)

    def __init__(self, which=None):
        super().__init__()
        access.install()  # the progress bar's words as its accessible value
        self.which = which or shutil.which  # looked up now, not when the module was read
        self.create_prefix = route.native_prefix_create  # how a native run makes its prefix
        # the saved defaults (Settings): the detailed log, the changes report and the
        # installed-program guess start as saved; the scan as you chose it, or else on when
        # ClamAV is usable and its database is fresh (planview.scan_start_state), checked in
        # the background: the window shows at once, the switch off and "Checking ..." meanwhile
        prefs = installprefs.load()
        self.scan_touched = False  # you turned the scan switch while the check ran
        self.db_check = core.ScanStartCheck(self.scan_checked.emit)
        self.scan_checked.connect(self._scan_checked)
        self.scan_start = self._scan_begin(prefs.scan)
        self.opts = model.Options(detailed_log=prefs.detailed_log, scan=self.scan_start.on,
                                  show_changes=prefs.show_changes,
                                  find_program=prefs.find_program,
                                  mute_setup=prefs.mute_setup)
        self.disc = core.DiscSlot()  # the disc image this window attached, if any
        self.choices = core.ChoicesState()  # step 2b: Setup's questions and the answers
        self.choices_drawn = -1  # the ChoicesState version the card shows
        self.choice_controls: dict = {}  # row key: QCheckBox or {value: QRadioButton}
        self.setup_for: str | None = None  # the installer "Choose tasks here" switched
        # "Unpack natively instead": (installer, the switches it turned off, as they were)
        self.native_for: tuple[str, dict] | None = None
        self.runtime_radios: dict[str, QRadioButton] = {}
        self.switches: dict[str, QCheckBox] = {}
        self.advanced_notes: dict = {}  # a switch's note label, by its key
        self.entered: dict = {}  # page key: called when the page is shown
        self.installer = ""
        self.title_override: str | None = None
        self.done_prefix: str | None = None  # the prefix of a finished run of this installer
        self.page = model.Booklet()
        self.run: dict | None = None
        self.task: dict | None = None  # the Library's Create now or Delete prefix, while it runs
        self.make_prefix = prefixes.create_prefix  # Create now (tests replace it)
        self.doctor = run_doctor  # Settings' Environment: bounded version probes (tests replace)
        self.env_report: dict | None = None
        self.env_worker = None
        self.plan_delete = prefix_delete.plan_delete_prefix
        self.perform_delete = prefix_delete.perform_delete_prefix
        self.last: dict | None = None  # the finished run: what, result text, log, timeline
        self.house_state = model.house_for([])
        self.narrow = False
        self.strip_state = (None, 0)  # the strip's current stage and done count
        self.asks: list[SetupAsksDialog] = []  # Setup's message boxes shown during this run
        self.preview_key = None  # what step 4's timeline preview was made from
        self.setWindowTitle("gitfurl")
        self.setWindowIcon(app_icon())
        self.notifier = EndNotifier(self, self.windowIcon())  # a run ended while away
        self._build()
        self.entered["build"] = self.refresh_games
        self.refresh_games()
        self.refresh()
        self.focus_page(self.current_page)

    # --- building ------------------------------------------------------------------------
    def _build(self):
        root = QWidget()
        rows = QVBoxLayout(root)  # the window, then the portable-mode line (when it is on)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(0)
        main = QWidget()
        rows.addWidget(main, 1)
        portable = core.portable_footer()
        self.portable_line = label(portable or "", "footer", wrap=False)
        self.portable_line.setContentsMargins(S["lg"], S["xs"], S["lg"], S["xs"])
        self.portable_line.setVisible(bool(portable))
        rows.addWidget(self.portable_line)
        outer = QHBoxLayout(main)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        side = QFrame(objectName="side")
        side.setFixedWidth(200)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, S["lg"])
        sl.setSpacing(S["xs"])
        sl.addWidget(access.decorative(BlockBand()))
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
            tab.setToolTip(access.with_key(text, KEYS[key]))
            access.name(tab, text, f"Shows the {text} page ({KEYS[key]}).")
            group.addButton(tab)
            sl.addWidget(tab)
            self.nav[key] = tab
        sl.addStretch(1)
        # a small menu: what the classic window's menu bar holds that is not on a page
        self.menu_btn = QToolButton(objectName="menubtn")
        self.menu_btn.setText("Menu \u25be")
        self.menu_btn.setPopupMode(QToolButton.InstantPopup)
        access.name(self.menu_btn, "Menu", "Choose installer, new prefix, run log, text size, "
                    "help and quit.")
        self.menu = QMenu(self.menu_btn)
        self.menu_actions = {}
        self.help_menu = None
        for key, text, seq, slot in (("choose", "Choose installer\u2026", KEYS["choose"],
                                      self.choose_from_menu),
                                     ("new", "New prefix\u2026", KEYS["new"], self.new_prefix),
                                     ("log", "Run log", KEYS["log"], self.show_log),
                                     ("size", "Text size", "", None),
                                     ("keys", KEYS_TITLE, KEYS["help"], self.show_keys),
                                     ("about", "About gitfurl", "", self.show_about),
                                     ("quit", "Quit", KEYS["quit"], self.close)):
            if slot is None:  # Text size: the classic window's View menu radios
                # the menus and actions are made here, not by addMenu(text) or
                # addAction(text): the wrappers those return could go stale ("already
                # deleted") while the window still uses them
                self.size_menu = QMenu(text, self.menu)
                self.menu.addMenu(self.size_menu)
                self.size_actions = {}
                sizes = QActionGroup(self.size_menu)
                for size, name in SIZES:
                    act = QAction(f"{name} text", self.size_menu)
                    self.size_menu.addAction(act)
                    act.setCheckable(True)
                    sizes.addAction(act)
                    act.triggered.connect(lambda _on=False, k=size: self.set_text_size(k))
                    self.size_actions[size] = act
                self.menu_actions[key] = self.size_menu.menuAction()
                continue
            if key in ("keys", "about"):  # Help: the keyboard shortcuts and About
                if self.help_menu is None:
                    self.help_menu = QMenu("Help", self.menu)
                    self.menu.addMenu(self.help_menu)
                    self.menu_actions["help"] = self.help_menu.menuAction()
                act = QAction(text, self.help_menu)
                self.help_menu.addAction(act)
            else:
                act = QAction(text, self.menu)
                self.menu.addAction(act)
            if seq:
                act.setShortcut(QKeySequence(seq))
                act.setShortcutContext(Qt.WindowShortcut)
                self.addAction(act)  # the key works while the menu is closed
            act.triggered.connect(slot)
            self.menu_actions[key] = act
        self.size_actions[viewprefs.load().text_size].setChecked(True)
        self.menu_btn.setMenu(self.menu)
        mb = QHBoxLayout()
        mb.setContentsMargins(S["lg"], 0, S["lg"], S["sm"])
        mb.addWidget(self.menu_btn)
        mb.addStretch(1)
        sl.addLayout(mb)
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
        self.scroll_area = QScrollArea()
        self.scroll_area.setFocusPolicy(Qt.NoFocus)  # Tab goes to the controls; it follows
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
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
        self.banner = WineBanner(self.check_again)  # Wine missing, when this route needs it
        lay.addWidget(self.banner)
        self.scroll_area.setWidget(body)
        pl.addWidget(self.scroll_area, 1)
        self.pages = {"build": page, "library": self._library_page(),
                      "history": self._history_page(), "settings": self._settings_page()}
        for widget in self.pages.values():
            self.stack.addWidget(widget)
        self.setCentralWidget(root)
        for seq, key in ((KEYS["build"], "build"), (KEYS["library"], "library"),
                         (KEYS["history"], "history"), (KEYS["settings"], "settings"),
                         ("Ctrl+,", "settings")):
            QShortcut(QKeySequence(seq), self, activated=lambda k=key: self.show_page(k))
        # Build it from the keyboard: the same approval as the button, never skipped
        for seq in (KEYS["run"], "Ctrl+Enter"):
            QShortcut(QKeySequence(seq), self, activated=self.run_from_keys)
        # the text size, as the classic window's keys: one step larger or smaller, or normal
        for seq, fn in (("Ctrl+=", lambda: self.text_size_step(1)),
                        ("Ctrl++", lambda: self.text_size_step(1)),
                        ("Ctrl+-", lambda: self.text_size_step(-1)),
                        ("Ctrl+0", lambda: self.set_text_size("normal"))):
            QShortcut(QKeySequence(seq), self, activated=fn)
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
        self.choose.setToolTip(access.with_key("Choose the installer or a disc image",
                                               KEYS["choose"]))
        top.addWidget(self.choose, 0, Qt.AlignVCenter)
        top.addStretch(1)
        left.addLayout(top)
        self.title = QLineEdit(objectName="title")
        self.title.setPlaceholderText("No installer yet")
        access.name(self.title, "Game name", "The new prefix is named after it.")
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
        # 1a Attach the disc: shown while the installer is the Setup on a disc gitfurl attached
        self.disc_step, dl, dhead = inset("1a", "Attach the disc")
        self.detach_btn = access.name(QPushButton("Detach"), "Detach the disc image")
        self.detach_btn.clicked.connect(self.detach_clicked)
        dhead.addStretch(1)
        dhead.addWidget(self.detach_btn)
        self.disc_text = label("", "muted")
        dl.addWidget(self.disc_text)
        self.disc_step.hide()
        left.addWidget(self.disc_step)
        left.addStretch(1)
        header.addLayout(left, 1)
        right = QVBoxLayout()
        right.setSpacing(S["xs"])
        self.house = HouseView(HOUSE_WIDE, "House picture")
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
        self.check_box = check = access.name(QFrame(objectName="section"),
                                             "Step 2: Check the plan")
        cl = QVBoxLayout(check)
        cl.setContentsMargins(S["lg"], S["lg"], S["lg"], S["lg"])
        cl.setSpacing(S["sm"])
        # the route card: native and Setup side by side, the chosen one marked
        # (planview.route_card), with "Unpack natively instead" under it when it applies
        self.card = RouteCardView()
        cl.addWidget(self.card)
        self.native_btn = QPushButton(model.NATIVE_SWITCH)
        self.native_btn.clicked.connect(self.unpack_natively)
        self.native_btn.hide()
        cl.addWidget(self.native_btn, 0, Qt.AlignLeft)
        self.checks = QVBoxLayout()
        cl.addLayout(self.checks)
        self.crc_box = QCheckBox("Read it anyway (for this installer only)")
        self.crc_lead = label("This archive's table of contents fails its checksum. If you "
                              "trust where it came from, gitfurl can read it anyway.", "warn")
        self.crc_box.toggled.connect(lambda on: self._set(accept_bad_index_crc=on))
        cl.addWidget(self.crc_lead)
        cl.addWidget(self.crc_box)
        # 2a Scan first: the ClamAV scan as the check step's callout
        self.scan_box, scl, shead = inset("2a")
        self.scan_check = QCheckBox(core.SCAN_TITLE)
        self.scan_check.toggled.connect(lambda on: self._set(scan=on))
        self.scan_check.clicked.connect(self.scan_clicked)  # yours only: saved as your choice
        shead.addWidget(self.scan_check, 1)
        # in a narrow window, why the scan is off sits beside the switch (one short line), so
        # the callout does not grow; the note below is for wide windows
        self.scan_side = label("", "muted", wrap=False)
        self.scan_side.hide()
        shead.addWidget(self.scan_side)
        self.scan_note = label(core.SCAN_NOTE, "muted")
        scl.addWidget(self.scan_note)
        self.scan_box.hide()
        cl.addWidget(self.scan_box)
        self.switches["scan"] = self.scan_check
        # 2b Setup's choices: Inno Setup's questions (planview.ChoicesState, as the classic card)
        self.choices_box, chl, chead = inset("2b", "Setup's choices")
        chead.addStretch(1)
        self.silent_btn = QPushButton("Choose tasks here (silent)")
        self.silent_btn.clicked.connect(lambda: self.choose_setup_mode(True))
        self.wizard_btn = QPushButton("Use installer wizard")
        self.wizard_btn.clicked.connect(lambda: self.choose_setup_mode(False))
        mode_row = QHBoxLayout()  # their own row under the title: the column can be narrow
        mode_row.addWidget(self.silent_btn)
        mode_row.addWidget(self.wizard_btn)
        mode_row.addStretch(1)
        chl.addLayout(mode_row)
        self.choices_note = label("", "muted")
        chl.addWidget(self.choices_note)
        self.choices_scroll = QScrollArea(objectName="advanced")
        self.choices_scroll.setWidgetResizable(True)
        self.choices_scroll.setFocusPolicy(Qt.NoFocus)  # its answers take the focus
        self.choices_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.choices_scroll.setFixedHeight(CHOICES_HEIGHT)
        inner = QWidget(objectName="advancedinner")
        self.choice_rows = QVBoxLayout(inner)
        self.choice_rows.setSpacing(2)
        self.choices_scroll.setWidget(inner)
        chl.addWidget(self.choices_scroll)
        self.choices_box.hide()
        cl.addWidget(self.choices_box)
        check_col.addWidget(check)
        check_col.addStretch(1)
        build_col = QVBoxLayout()
        build_col.setSpacing(S["sm"])
        build_col.addWidget(step_header(3, "Build it"))
        self.build_box = approve = access.name(QFrame(objectName="section"),
                                               "Step 3: Build it")
        al = QVBoxLayout(approve)
        al.setContentsMargins(S["lg"], S["lg"], S["lg"], S["lg"])
        al.setSpacing(S["md"])
        self.summary = label()
        al.addWidget(self.summary)
        # 3a After a good run: the cleanup, the disc image and what the result also shows
        self.after_box, xl, xhead = inset("3a", "After a good run")
        self.cleanup_pick = QComboBox()
        for key in MODES:
            self.cleanup_pick.addItem(CLEANUP_WORDS[key], key)
        self.cleanup_pick.setToolTip(core.CLEANUP_NOTE)
        access.name(self.cleanup_pick, "After a good run", core.CLEANUP_NOTE)
        self.cleanup_pick.currentIndexChanged.connect(
            lambda _i: self._set(cleanup=self.cleanup_pick.currentData()))
        xhead.addWidget(self.cleanup_pick)
        xhead.addStretch(1)
        self.delete_image_box = QCheckBox(discdelete.LABEL)
        self.delete_image_box.toggled.connect(lambda on: self._set(delete_image=on))
        self.delete_image_box.hide()
        xl.addWidget(self.delete_image_box)
        # one line when the column has room, else one switch per line (_fit_also): never cut
        self.also = also = QBoxLayout(QBoxLayout.LeftToRight)
        also.setSpacing(S["md"])
        self.also_label = label("Also show:", "muted", wrap=False)
        also.addWidget(self.also_label)
        self.changes_check = QCheckBox(CHANGES_SHORT)
        self.changes_check.setToolTip(core.CHANGES_NOTE + " Setup route only: on, gitfurl "
                                      "runs Setup.")
        self.changes_check.toggled.connect(lambda on: self._set(show_changes=on))
        self.find_check = QCheckBox(FIND_SHORT)
        self.find_check.setToolTip(core.FIND_NOTE + " Setup route only.")
        self.find_check.toggled.connect(lambda on: self._set(find_program=on))
        also.addWidget(self.changes_check)
        also.addWidget(self.find_check)
        also.addStretch(1)
        # the row never widens the column (that would make it fit itself): _fit_also picks one
        # line only when the box already has room for all of it
        self.also_box = QWidget()
        also.setContentsMargins(0, 0, 0, 0)
        self.also_box.setLayout(also)
        self.also_box.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        xl.addWidget(self.also_box)
        self.after_box.hide()
        al.addWidget(self.after_box)
        self.switches["show_changes"] = self.changes_check
        self.switches["find_program"] = self.find_check
        row = QHBoxLayout()
        self.install = QPushButton("Build it", objectName="primary")
        self.install.clicked.connect(self.install_clicked)
        self.install.setToolTip(access.with_key("Shows the plan to approve first", KEYS["run"]))
        access.name(self.install, "Build it", "Shows the plan to approve first; nothing runs "
                    "before you approve it.")
        row.addWidget(self.install)
        self.reason = label("", "muted")
        row.addWidget(self.reason, 1)
        self.adv_toggle = QPushButton("Advanced \u25b8", objectName="link")
        self.adv_toggle.clicked.connect(self.toggle_advanced)
        access.name(self.adv_toggle, "Advanced options", "Shown: no.")
        row.addWidget(self.adv_toggle, 0, Qt.AlignVCenter)
        al.addLayout(row)
        self.advanced = QScrollArea(objectName="advanced")
        self.advanced.setFocusPolicy(Qt.NoFocus)  # its switches take the focus
        self.advanced.setWidgetResizable(True)
        self.advanced.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.advanced.setWidget(self._advanced_rows())
        self.advanced.hide()
        al.addWidget(self.advanced)
        build_col.addWidget(approve)
        build_col.addStretch(1)
        self.sections.addWidget(self.check_col, 1)
        self.sections.addLayout(build_col, 1)
        lay.addLayout(self.sections)

        # 4 Watch it build: the stages, the activity, the timeline and the log while it runs
        self.runview = RunView(step_header(4, "Watch it build"))
        self.runview.hide()
        lay.addWidget(self.runview)
        self.tick_timer = QTimer(self)
        self.tick_timer.setInterval(ACTIVITY_MS)
        self.tick_timer.timeout.connect(lambda: self.runview.tick(self.run))

        # What happened
        self.what = QFrame(objectName="section")
        self.what.setProperty("card", "result")
        self.what.setFocusPolicy(Qt.StrongFocus)  # a run's end moves the focus here
        access.name(self.what, "What happened")
        wrow0 = QHBoxLayout(self.what)
        wrow0.setContentsMargins(S["lg"], S["lg"], S["lg"], S["lg"])
        wrow0.setSpacing(S["lg"])
        self.small_house = access.decorative(HouseView(72))
        self.small_house.show_house(model.House(3, True))
        wrow0.addWidget(self.small_house, 0, Qt.AlignTop)
        wl = QVBoxLayout()
        wl.setSpacing(S["xs"])
        self.outcome = label("", "outcome")
        self.where = label()
        self.next = label()
        self.after_lines = label("", "muted")  # the cleanup and the disc image's outcome
        # what probably went wrong (gitfurl.hints): a title, then each hint with its step
        self.hints_w = QWidget()
        self.hints_lay = QVBoxLayout(self.hints_w)
        self.hints_lay.setContentsMargins(0, S["xs"], 0, 0)
        self.hints_lay.setSpacing(2)
        self.hints_w.hide()
        for w in (self.outcome, self.where, self.next, self.hints_w, self.after_lines):
            wl.addWidget(w)
        wrow = QHBoxLayout()
        self.open_btn = QPushButton("Open folder")
        self.open_btn.clicked.connect(self.open_folder)
        self.details_btn = QPushButton("Details")
        self.details_btn.clicked.connect(self.show_details)
        self.keep_btn = QPushButton("Try again and keep them")
        self.keep_btn.clicked.connect(self.retry_keeping)
        self.report_btn = QPushButton(core.AFTER_INSTALL_TITLE)
        self.report_btn.clicked.connect(self.show_after_report)
        self.support_btn = QPushButton("Support report")
        self.support_btn.clicked.connect(lambda: self.support_report(self.current_run_file()))
        for b in (self.open_btn, self.details_btn, self.report_btn, self.support_btn,
                  self.keep_btn):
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
        self.bar = access.name(access.ProgressBar(), "Progress")
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        fl.addWidget(self.bar, 1)
        self.place_line = label("", "muted", wrap=False)  # native: which archive and method
        self.place_line.setMaximumWidth(360)
        fl.addWidget(self.place_line)
        self.rate = label("", "muted", wrap=False)  # the rate and ETA, or a note that stays
        fl.addWidget(self.rate)
        self.stop = QPushButton("Stop")
        self.stop.clicked.connect(self.stop_clicked)
        access.name(self.stop, "Stop the run", "Asks first; only what gitfurl started stops.")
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
        self.focus_page(key)

    def focus_page(self, key: str) -> None:
        """The keyboard focus to the page's first control (the first one Tab would reach),
        once the page is laid out; not when a control of the page has the focus by then
        (Ctrl+N's name field, Ctrl+L's log)."""
        QTimer.singleShot(0, lambda: self._focus_first(key))

    def _focus_first(self, key: str) -> None:
        page = self.pages.get(key) if hasattr(self, "pages") else None
        if page is None or self.current_page != key:
            return
        now = self.focusWidget()
        if now is not None and now is not page and page.isAncestorOf(now) \
                and access.focusable(now, page):
            return
        first = access.first_field(page)
        if first is not None:
            first.setFocus(Qt.OtherFocusReason)

    def busy(self) -> bool:
        """A run, or the Library's Create now or Delete prefix, is in progress."""
        return self.run is not None or self.task is not None

    def _library_page(self) -> QWidget:
        self.library = LibraryPage(create=self.create_now, delete=self.delete_prefix,
                                   use=self.use_prefix, last_run=self.show_last_run,
                                   stop=self.task_stop_clicked,
                                   runtime=lambda: "Proton" if self.opts.runtime == "proton"
                                   else "Wine", busy=self.busy,
                                   use_installer=self.survey_use,
                                   approve=self.survey_approve)
        self.entered["library"] = self.library_entered
        self.lib_banner = WineBanner(self.check_again)
        self.library.banner_slot.addWidget(self.lib_banner)
        return self.library.widget

    def library_entered(self) -> None:
        self.library.reload()
        page = self.page
        if page.installer is not None and page.create and not self.opts.create_prefix:
            self.library.suggest(page.prefix)

    def _history_page(self) -> QWidget:
        self.history = HistoryPage(support=self.support_report)
        self.entered["history"] = self.history.reload  # read the log folder when shown
        return self.history.widget

    def _settings_page(self) -> QWidget:
        self.settings = SettingsPage(apply=self.apply_settings,
                                     tell=lambda title, text: self.notice(title, text),
                                     busy=self.busy,
                                     games_saved=self.games_changed,
                                     check_env=self.check_env,
                                     scan_default=lambda: self.scan_start.on)
        self.entered["settings"] = self.settings_entered
        return self.settings.widget

    # --- the environment: Settings' card, the Wine banner, the support report -------------
    def settings_entered(self) -> None:
        if self.env_report is None and self.env_worker is None:
            self.check_env()

    def check_env(self) -> None:
        """Run doctor.run_doctor (each tool's --version, with a time limit) off the UI
        thread; the Environment card shows the result."""
        if self.env_worker is not None:
            return
        doctor = self.doctor
        worker = Worker(lambda _emit: doctor())
        self.env_worker = worker
        worker.ended.connect(self._env_ended)
        self.settings.show_environment(None, checking=True)
        worker.start()

    def _env_ended(self, state, value):
        worker, self.env_worker = self.env_worker, None
        worker.wait()
        if state == "ok":
            self.env_report = value
            self.settings.show_environment(value)
        else:
            self.settings.show_environment(None)
            self.settings.env_status.setText(f"The check failed: {value}")

    def check_again(self) -> None:
        """The banner's Check again: look for Wine on PATH again (and the card's versions)."""
        self.env_report = None
        self.refresh()
        if self.current_page == "settings":
            self.check_env()

    def _fill_banners(self, page) -> None:
        """The Wine-missing banner: when Wine is not on PATH and this route needs it (or the
        route is not known yet), with the package manager's command as a preview."""
        wine = self.which("wine")
        needs = (page.route not in ("native", "wine")
                 or (page.route == "native" and page.create and self.opts.create_prefix)
                 or (page.route == "wine" and self.opts.runtime == "wine"))
        preview = (core.package_preview_lines(core.wine_missing_report(None), only={"wine"})
                   if wine is None else [])
        self.banner.show_for(wine is None and needs, preview)
        self.lib_banner.show_for(wine is None, preview)  # the Library: prefixes need Wine

    def current_run_file(self):
        """The last run's saved timeline, else its log (None before a run saved one)."""
        if not self.last:
            return None
        tl = self.last.get("timeline")
        path = getattr(tl, "path", None) if tl is not None else None
        return path or self.last.get("log")

    def support_report(self, source) -> None:
        """The scrubbed support report for a run's files, read-only first."""
        from gitfurl import report

        try:
            names = report.plan_names(self.page.det, self.page.choice)
        except Exception:  # noqa: BLE001 - extra names only remove more; none is fine
            names = []
        wine = self.env_report["wine"] if self.env_report else None
        version = wine.version if wine is not None and not wine.problem else None
        self.confirm(SupportDialog(self, source, names, version,
                                   bool(self.which("umu-run"))))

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
        self._apply_text_size(view)
        if not self.busy():
            self.scan_start = self._scan_begin(install.scan)  # with no choice: checked again
            for key in ("detailed_log", "show_changes", "find_program", "mute_setup"):
                self.switches[key].setChecked(getattr(install, key))
            self.switches["scan"].setChecked(self.scan_start.on)
            self.refresh()

    def _scan_begin(self, saved) -> core.ScanStart:
        """How the scan switch starts: a saved choice or no clamscan decide now (nothing run);
        otherwise "checking" (off) while the database is checked in the background
        (planview.ScanStartCheck), and _scan_checked applies the result."""
        path = self.clamscan()
        now = core.scan_start_now(saved, path)
        if now is not None:
            self.db_check.cancel()
            return now
        self.scan_touched = False
        self.db_check.start(path)
        return core.scan_checking()

    def _scan_checked(self, ticket: int, result) -> None:
        """The start check ended (on this thread, through the signal). A late or replaced
        result is dropped; when you turned the switch meanwhile or a run has started, only
        the reason line changes."""
        if not self.db_check.is_current(ticket):
            return
        kept = self.scan_touched or self.busy()
        self.scan_start = core.scan_check_result(self.scan_start, result, kept)
        box = self.switches.get("scan")
        if not kept:
            if box is not None:
                box.setChecked(self.scan_start.on)
            if getattr(self, "settings", None) is not None:
                self.settings.scan_start_known(self.scan_start.on)
        self.refresh()

    def clamscan(self) -> str | None:
        """clamscan on PATH, through the window's PATH lookup (`which`), absolute only."""
        found = self.which("clamscan")
        return found if found and os.path.isabs(found) else None

    def scan_clicked(self, on: bool) -> None:
        """You turned the scan switch: saved as your choice, which then wins over the
        automatic start (installprefs.save_scan_choice)."""
        self.scan_touched = True
        self.scan_start = core.ScanStart(bool(on), core.SCAN_NOTE, True)
        problem = installprefs.save_scan_choice(on)
        if problem:
            self.notice("Scan choice", problem)
        elif getattr(self, "settings", None) is not None:
            self.settings.scan_chosen(on)
        self.refresh()

    def _apply_text_size(self, view) -> None:
        """The saved text size, now: the stylesheet again, the menu's radio in step."""
        if style.TEXT_SCALE != view.scale:
            style.TEXT_SCALE = view.scale
            apply_stylesheet()
        self.size_actions[view.text_size].setChecked(True)

    def set_text_size(self, size: str) -> None:
        """The menu's Text size and Ctrl+= / Ctrl+- / Ctrl+0: applied now and saved in
        view.json as Settings' Save does (other keys kept); Settings' radio follows."""
        if size not in viewprefs.TEXT_SIZES:
            return
        view = replace(viewprefs.load(), text_size=size)
        problem = viewprefs.save(view)
        if problem:
            self.notice("View settings", problem)
            self._apply_text_size(viewprefs.load())  # the radio back to the saved size
            return
        self._apply_text_size(view)
        self.settings.show_text_size(size)

    def text_size_step(self, step: int) -> None:
        order = list(viewprefs.TEXT_SIZES)
        i = order.index(viewprefs.load().text_size) + step
        self.set_text_size(order[max(0, min(len(order) - 1, i))])

    def closeEvent(self, event):  # noqa: N802 - Qt's name
        """While a run goes on: ask first (Cancel is the default; no keeps it running). Yes
        stops the run through its control, closes any Setup question (sending nothing) and
        waits a bounded time for the worker thread to end; if it has not ended, the window
        stays open and says so. With Remember window size on (saved in Settings), keep this
        size for the next start. Nothing is written otherwise."""
        task = self.task
        if task is not None:
            if not self.confirm(TextDialog(self, QUIT_TITLE, QUIT_TEXT, QUIT_STOP_LINE,
                                           ok="Quit", cancel="Keep running")):
                event.ignore()
                return
            if task["control"] is not None:
                task["control"].request_stop()
            if not task["worker"].wait(QUIT_WAIT_MS):
                event.ignore()
                self.notice("Quit while running?", "The prefix is still being created or "
                            "deleted; nothing was closed. Try again in a moment.")
                return
            self.deliver_ended()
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
            self.deliver_ended()
        prefs = viewprefs.load()
        if prefs.remember_size:
            viewprefs.save(replace(prefs, size=f"{self.width()}x{self.height()}"))
        self.detach_disc()  # the run has ended; a failure is shown and tried again at exit
        self.db_check.close()  # ends a start check still running; its result is dropped
        super().closeEvent(event)

    def _row(self, lay, widget, note):
        lay.addWidget(widget)
        if note:
            n = label(note, "muted")
            n.setContentsMargins(28, 0, 0, S["xs"])
            lay.addWidget(n)
            return n
        return None

    def _switch(self, lay, text, note, key):
        box = QCheckBox(text)
        if note:
            box.setAccessibleDescription(note)
        box.setChecked(getattr(self.opts, key))
        box.toggled.connect(lambda on: self._switched(key, on))
        self.advanced_notes[key] = self._row(lay, box, note)
        self.switches[key] = box
        return box

    def _switched(self, key: str, on: bool):
        if key == "setup_instead":
            self.setup_for = None  # set by hand: kept for the next installer (as classic)
        self._set(**{key: on})

    def _advanced_rows(self) -> QWidget:
        inner = QWidget(objectName="advancedinner")
        lay = QVBoxLayout(inner)
        lay.setSpacing(S["xs"])
        self._switch(lay, core.CREATE_TITLE, core.CREATE_NOTE, "create_prefix")
        lay.addWidget(label("Install into an existing prefix"))
        self.prefix_pick = access.name(QComboBox(), "Install into an existing prefix")
        self.prefix_pick.currentIndexChanged.connect(self._prefix_picked)
        self._row(lay, self.prefix_pick, "")
        lay.addWidget(label(core.DEST_TITLE))
        dest_row = QWidget()
        drow = QHBoxLayout(dest_row)
        drow.setContentsMargins(0, 0, 0, 0)
        self.dest = access.name(QLineEdit(), core.DEST_TITLE, core.DEST_NOTE)
        self.dest.setPlaceholderText("C:\\Games\\<prefix>")
        self.dest.editingFinished.connect(lambda: self._set(destination=self.dest.text()))
        drow.addWidget(self.dest, 1)
        self.dest_browse = access.name(QPushButton("Browse\u2026"), "Browse for the install folder")  # inside an existing prefix's drive C:
        self.dest_browse.clicked.connect(self.browse_dest)
        drow.addWidget(self.dest_browse)
        self._row(lay, dest_row, core.DEST_NOTE)
        self.dest_wine = label(core.DEST_WINE, "muted")  # shown on the Wine/Proton route
        self.dest_wine.setContentsMargins(28, 0, 0, S["xs"])
        lay.addWidget(self.dest_wine)
        self._switch(lay, "Limit memory", "Slows, then stops, a run that uses too much memory.",
                     "memory_limit")
        self._switch(lay, "Use the game's own Setup instead",
                     "Setup runs under Wine and does all of its own steps.", "setup_instead")
        self._switch(lay, "Install without Setup's windows (Inno Setup only)",
                     "Setup runs without its own windows and takes the answers in step 2b. If "
                     "it opens a message box, gitfurl shows it to you; nothing is answered "
                     "without you.", "unattended")
        lay.addWidget(label("Runtime for Setup"))
        group = QButtonGroup(inner)
        rt = QHBoxLayout()
        for key, text in (("wine", "Wine"), ("proton", "Proton")):
            radio = QRadioButton(text)
            radio.setAccessibleDescription("Runtime for Setup")
            radio.setChecked(self.opts.runtime == key)
            radio.toggled.connect(lambda on, k=key: on and self._runtime(k))
            self.runtime_radios[key] = radio
            group.addButton(radio)
            rt.addWidget(radio)
        rt.addStretch(1)
        lay.addLayout(rt)
        self.proton_row = QWidget()
        prow = QHBoxLayout(self.proton_row)
        prow.setContentsMargins(0, 0, 0, 0)
        self.proton = access.name(QLineEdit(), "Proton folder (optional)")
        self.proton.setPlaceholderText("Proton folder (optional)")
        self.proton.editingFinished.connect(lambda: self._set(proton_path=self.proton.text()))
        prow.addWidget(self.proton, 1)
        self.proton_btn = access.name(QPushButton("Folder\u2026"), "Choose the Proton folder")
        self.proton_btn.clicked.connect(self.choose_proton)
        prow.addWidget(self.proton_btn)
        self.proton_row.hide()
        lay.addWidget(self.proton_row)
        self._switch(lay, core.PORTABLE_TITLE, core.PORTABLE_NOTE, "portable")
        self.portable_note = self.advanced_notes["portable"]
        self._switch(lay, MUTE_TITLE, MUTE_NOTE, "mute_setup")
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
        self.proton_row.setVisible(key == "proton")
        self._set(runtime=key)

    def ask_dir(self, title: str, initialdir: str, mustexist: bool = True) -> str:
        """The folder dialog, called as the classic window's askdirectory ("" when
        cancelled)."""
        return QFileDialog.getExistingDirectory(self, title, initialdir)

    def browse_dest(self):
        """Install folder's Browse: a folder inside the chosen prefix's drive C:
        (planview.pick_destination, as the classic window)."""
        page = self.page
        if self.busy() or not page.prefix:
            return
        from gitfurl.extract import default_destination

        text, problem = core.pick_destination(
            prefixes_root() / page.prefix,
            self.dest.text().strip() or default_destination(page.prefix), page.prefix,
            self.ask_dir)
        if problem is not None:
            self.notice("Install folder", problem)
        elif text is not None:
            self.dest.setText(text)
            self._set(destination=text)

    def choose_proton(self):
        start = self.proton.text().strip() or str(Path.home())
        path = QFileDialog.getExistingDirectory(self, "Choose the Proton folder", start)
        if path:
            self.proton.setText(path)
            self._set(proton_path=path)

    def _prefix_picked(self, _index):
        self._set(existing_prefix=self.prefix_pick.currentData() or "")

    def _title_edited(self):
        text = self.title.text().strip()
        if self.page.installer is not None and text and text != self.page.title:
            self.title_override = text
            self.refresh()

    def set_installer(self, path: str):
        """A new installer: its own name, and the CRC opt-ins and the disc image's delete
        back to off. The delete goes back to off on every choice, even of the same path: a
        disc attached again (another image with the same label) must never keep it."""
        self.opts.delete_image = False
        if self.setup_for is not None and path.strip() != self.setup_for:
            # "Choose tasks here" / "Use installer wizard" applied to that installer only
            self.setup_for = None
            self.opts.setup_instead = self.opts.unattended = False
            synced(self.switches["setup_instead"], False)
            synced(self.switches["unattended"], False)
        if self.native_for is not None and path.strip() != self.native_for[0]:
            # "Unpack natively instead" applied to that installer only: the switches as before
            self._restore_switches(self.native_for[1])
            self.native_for = None
        self.installer = path
        self.title_override = None
        self.opts.accept_bad_index_crc = self.opts.keep_bad_file_crc = False
        self.last = None
        self.done_prefix = None
        self.what.hide()
        self.runview.hide()
        self._fit()
        self.refresh()

    def unpack_natively(self):
        """'Unpack natively instead': turn off the switches that only a Setup run uses, for
        this installer only (they come back for the next one; the saved defaults are not
        touched). The plan is made again; nothing runs until it is approved."""
        if self.busy() or self.page.installer is None:
            return
        before = {"show_changes": self.opts.show_changes, "portable": self.opts.portable,
                  "runtime": self.opts.runtime}
        if self.native_for is None or self.native_for[0] != self.installer.strip():
            self.native_for = (self.installer.strip(), before)
        self._restore_switches({"show_changes": False, "portable": False, "runtime": "wine"})
        self.refresh()

    def _restore_switches(self, values: dict) -> None:
        self.opts.show_changes = values["show_changes"]
        self.opts.portable = values["portable"]
        self.opts.runtime = values["runtime"]
        radio = self.runtime_radios.get(values["runtime"])
        if radio is not None:
            radio.blockSignals(True)
            radio.setChecked(True)
            radio.blockSignals(False)
        self.proton_row.setVisible(values["runtime"] == "proton")

    def detach_disc(self, window: bool = True) -> bool:
        """Detach the disc gitfurl attached; True when none is attached any more. A failure
        names the device and the commands that remove it by hand, and the disc stays
        recorded, so the next call (another choice, closing the window) tries again."""
        ok, text = self.disc.detach()
        if text is not None:
            if window:
                self.notice("Disc not detached", text)
            else:  # the window is gone
                print(f"gitfurl: disc not detached: {text}", file=sys.stderr)
        return ok

    def detach_clicked(self):
        if not self.busy() and self.detach_disc():
            self.set_installer("")

    def use_installer(self, path: str):
        """An installer, or a disc image: attach that read-only (after an approval that names
        it) and use the Setup on it. A disc attached before is detached first."""
        try:
            image = media.probe(path)
        except ValueError as exc:  # DiscError, or a path with an embedded NUL byte
            self.notice("Disc image", f"{media.plain(exc)}. Nothing was attached.")
            return
        if image is None:
            self.detach_disc()  # on failure it stays recorded and is tried again on closing
            self.set_installer(path)
            return
        if not self.confirm(TextDialog(self, "Attach the disc image?",
                                       core.DiscSlot.attach_summary(image),
                                       "\n".join(image.describe()), ok="Attach")):
            return
        if not self.detach_disc():
            return  # the disc before is still attached; it was named with the commands
        problem = self.disc.attach(image)
        if problem is not None:
            self.notice("Disc not attached", problem)
            return
        self.set_installer(str(self.disc.attached.setup))

    def choose_installer(self):
        if self.busy():
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose the installer or a disc image", str(Path.home()),
            "Installers and disc images (*.exe *.EXE *.msi *.MSI *.iso *.ISO);;All files (*)")
        if path:
            self.use_installer(path)

    def refresh(self):
        scan_ok, scan_reason = core.scan_option_state(scanmod.find_clamscan(), self.scan_start)
        if not scan_ok:
            self.opts.scan = False  # as the classic window: off while clamscan is missing
        # Offline Setup: Wine only, and bwrap on PATH (planview.portable_option_state)
        self.portable_state = core.portable_option_state(self.opts.runtime, self.which("bwrap"))
        if not self.portable_state[0]:
            self.opts.portable = False
        try:
            opts = self.opts
            if self.done_prefix:  # after a run: this page shows that run's prefix
                opts = replace(opts, existing_prefix=self.done_prefix)
            self.page = model.prepare(self.installer, opts, self.title_override, self.which,
                                      choices=self.choices)
            if self.done_prefix:
                self.page.problems, self.page.done = [], True
        except Exception as exc:  # noqa: BLE001 - shown; nothing runs
            self.page = model.Booklet(problems=[f"The plan could not be made: {exc}"])
        page = self.page
        on_disc = self.disc.on_selected(self.installer)
        page.disc = media.plain(self.disc.attached.image.path.name) if on_disc else ""
        if not self.title.hasFocus() or page.installer is None:
            self.title.setText(page.title)
        self._fill_needed(page)
        if self.run is None and self.last is None:
            self.set_house(model.house_for(page.stages))
            self._fill_strip(page.stages)
            self._fill_preview(page)
        quiet = page.card is not None and page.card.quiet and self.narrow
        self.card.show_card(None if quiet else page.card)
        self._fill_checks(page)
        self.crc_lead.setVisible(page.crc_offer or self.opts.accept_bad_index_crc)
        self.crc_box.setVisible(page.crc_offer or self.opts.accept_bad_index_crc)
        self.native_btn.setVisible(page.card is not None and page.card.offer)
        self.native_btn.setEnabled(not self.busy())
        self.dest_wine.setVisible(page.route == "wine")
        browse_ok, browse_why = (core.destination_browse_state(prefixes_root() / page.prefix)
                                 if page.prefix else (False, core.DEST_NO_BROWSE))
        self.dest_browse.setEnabled(browse_ok and not self.busy())
        self.dest_browse.setToolTip(browse_why)
        self.summary.setText(build_text(page.summary) or ("Pick an installer first; the plan shows here."
                                              if page.installer is None else ""))
        busy = self.busy()
        self._fill_options(page, busy, scan_ok, scan_reason, on_disc)
        self._fill_choices(page, busy)
        self._fill_banners(page)
        self.install.setEnabled(page.ready and not busy)
        why = ("A run is in progress." if self.run is not None else
               "The Library is busy (a prefix is being created or deleted)." if busy else
               "Done. Choose another installer for the next game." if page.done else
               "" if page.ready or page.installer is None else
               "Build it is off until the checks pass.")
        self.reason.setText(why)
        self.choose.setEnabled(not busy)
        QTimer.singleShot(0, self._fit_also)  # once the boxes have their new widths
        self._fit_advanced()  # a row of Advanced may have been shown or hidden

    def _fill_preview(self, page) -> None:
        """Step 4 before a run: the rows the plan starts the timeline with and "Nothing has
        run yet" (planview.timeline_preview, as the classic window), once the plan is ready,
        behind one short row so the page still fits; otherwise (also on a narrow window,
        where that row would not fit) step 4 stays hidden until a run starts."""
        lines = None
        if page.ready and page.det is not None and not self.narrow:
            try:
                if page.route == "native":
                    xplan = page.native_plan.extract
                    prefix, target = xplan.prefix, xplan.target
                else:
                    prefix, target = prefixes_root() / page.prefix, None
                key = (page.installer, page.route, str(prefix), page.create, target,
                       self.opts.setup_entries, page.summary)
                if (key == self.preview_key and self.runview.previewing
                        and not self.runview.isHidden()):
                    return
                lines = core.timeline_preview(page.det, page.choice, prefix, page.create,
                                              target, self.opts.setup_entries).lines()
            except Exception:  # noqa: BLE001 - the plan box shows the problem; nothing runs
                lines = None
        if lines is None:
            self.preview_key = None
            self.runview.hide()
            return
        self.preview_key = key
        self.runview.preview(page.stages, lines)

    def _fill_options(self, page, busy: bool, scan_ok: bool, scan_reason: str, on_disc: bool):
        """The disc sub-step, the scan callout and the last step's options, from self.opts."""
        opts, chosen = self.opts, page.installer is not None
        self.disc_step.setVisible(on_disc)
        if on_disc:
            att = self.disc.attached
            self.disc_text.setText(f"Mounted read-only at {media.plain(att.mountpoint)} "
                                   f"({att.device}). {DISC_LEAD}")
        self.detach_btn.setEnabled(not busy)
        self.scan_box.setVisible(chosen)
        synced(self.scan_check, opts.scan)
        self.scan_check.setEnabled(scan_ok and not busy)
        self.scan_note.setText(scan_reason)
        self.scan_check.setToolTip(scan_reason)
        self.scan_note.setVisible(not self.narrow)
        self.scan_side.setText(scan_reason)
        self.scan_side.setVisible(self.narrow and scan_reason != core.SCAN_NOTE)  # why it is off
        self.after_box.setVisible(chosen)
        index = self.cleanup_pick.findData(opts.cleanup)
        if index != self.cleanup_pick.currentIndex():
            self.cleanup_pick.blockSignals(True)
            self.cleanup_pick.setCurrentIndex(max(index, 0))
            self.cleanup_pick.blockSignals(False)
        offer = self.disc.offers_delete(self.installer)
        if not offer:
            opts.delete_image = False
        self.delete_image_box.setVisible(offer)
        synced(self.delete_image_box, opts.delete_image)
        synced(self.changes_check, opts.show_changes)
        synced(self.find_check, opts.find_program)
        for w in (self.cleanup_pick, self.delete_image_box, self.changes_check,
                  self.find_check):
            w.setEnabled(not busy)
        # Offline Setup: Wine only, and bwrap on PATH (planview.portable_option_state)
        ok, reason = self.portable_state
        synced(self.switches["portable"], opts.portable)
        self.switches["portable"].setEnabled(ok and not busy)
        self.portable_note.setText(reason)

    def _fill_choices(self, page, busy: bool):
        """Step 2b: Setup's questions, drawn again only when they or the route changed."""
        state = self.choices
        # shown when Setup asks something; without questions the sub-step stays out of the way
        self.choices_box.setVisible(page.installer is not None and state.loaded is not None)
        self.choices_note.setText(state.note_text())
        self.silent_btn.setEnabled(state.silent_ok and not busy)
        self.wizard_btn.setEnabled(state.wizard_ok and not busy)
        self.choices_scroll.setVisible(state.loaded is not None)
        if state.version != self.choices_drawn:
            self.choices_drawn = state.version
            clear(self.choice_rows)
            self.choice_controls = {}
            applied = state.live  # the language row is live on the native route
            for r in state.rows():
                pad = 18 * r.indent
                if r.kind in ("heading", "text"):
                    lab = label(r.text, "settingname" if r.kind == "heading" else "muted")
                    lab.setContentsMargins(pad, S["xs"] if r.kind == "heading" else 0, 0, 0)
                    self.choice_rows.addWidget(lab)
                elif r.kind == "check":
                    box = QCheckBox(r.text)  # plain text: Setup's words are never markup
                    box.setChecked(bool(r.value))
                    box.setEnabled(r.enabled and applied)
                    box.setContentsMargins(pad, 0, 0, 0)
                    box.toggled.connect(self._choice_changed)
                    self.choice_rows.addWidget(self._indented(box, pad))
                    self.choice_controls[r.key] = box
                else:  # radio
                    self.choice_rows.addWidget(self._indented(label(r.text), pad))
                    group = QButtonGroup(self.choices_scroll)
                    radios = {}
                    for value, text in r.options:
                        radio = QRadioButton(text)
                        radio.setChecked(str(r.value) == value)
                        radio.setEnabled(r.enabled and applied)
                        radio.toggled.connect(lambda on: on and self._choice_changed())
                        group.addButton(radio)
                        self.choice_rows.addWidget(self._indented(radio, pad + 18))
                        radios[value] = radio
                    self.choice_controls[r.key] = radios
            self.choice_rows.addStretch(1)
            # new rows join the end of the focus chain: put them after the mode buttons
            prev = self.wizard_btn
            for control in self.choice_controls.values():
                for w in (control.values() if isinstance(control, dict) else [control]):
                    QWidget.setTabOrder(prev, w)
                    prev = w
        for control in self.choice_controls.values():
            for w in (control.values() if isinstance(control, dict) else [control]):
                if busy:
                    w.setEnabled(False)

    @staticmethod
    def _indented(widget, pad: int) -> QWidget:
        if not pad:
            return widget
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(pad, 0, 0, 0)
        row.addWidget(widget)
        return box

    def _choice_changed(self, *_a):
        """An answer changed: the answers go to the plan, and the card is drawn again later
        (dependent tasks and components follow), not inside the control's own signal."""
        values = {}
        for key, control in self.choice_controls.items():
            if isinstance(control, dict):
                values[key] = next((v for v, r in control.items() if r.isChecked()), "")
            else:
                values[key] = control.isChecked()
        self.choices.set_values(values)
        QTimer.singleShot(0, self.refresh)

    def choose_setup_mode(self, silent: bool):
        """The card's buttons: run Setup (the Wine/Proton route), with or without its windows,
        for this installer only (as the classic card)."""
        if self.busy():
            return
        self.setup_for = self.installer.strip()
        self.opts.setup_instead, self.opts.unattended = True, silent
        synced(self.switches["setup_instead"], True)
        synced(self.switches["unattended"], silent)
        self.refresh()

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
                block = access.decorative(
                    KnobBlock(NEEDED_COLOURS.get(kind, theme.PAPER_BORDER), 2, "", 26))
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
            for w in (num, text):
                restyle(w, state=state)
                self.strip.addWidget(w)
            # shown or hidden once it has its parent: a parentless widget shown would open as
            # a window of its own for a moment (and take the window's activation)
            text.setVisible(not self.narrow or state == "current")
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
        self.adv_toggle.setAccessibleDescription(f"Shown: {'yes' if show else 'no'}.")
        if show:
            self._fill_prefixes()
            self._fit_advanced()

    def _fit_also(self):
        """3a's "Also show" switches on one line when the box is wide enough for all of
        their text, else one per line."""
        if self.after_box.isHidden():
            return
        parts = (self.also_label, self.changes_check, self.find_check)
        need = sum(w.sizeHint().width() for w in parts) + 2 * S["md"]
        wide = need <= self.also_box.width()
        self.also.setDirection(QBoxLayout.LeftToRight if wide else QBoxLayout.TopToBottom)
        self.also.setSpacing(S["md"] if wide else S["xs"])

    def _fit_advanced(self):
        """Advanced, when open, is as tall as its rows (the page scrolls instead), at most
        ADVANCED_MAX; it scrolls on its own only past that."""
        if self.advanced.isHidden():
            return
        inner = self.advanced.widget()
        lay = inner.layout()
        lay.activate()
        width = max(self.advanced.viewport().width(), inner.minimumSizeHint().width())
        height = (lay.totalHeightForWidth(width) if lay.hasHeightForWidth()
                  else inner.sizeHint().height())
        frame = 2 * self.advanced.frameWidth()
        self.advanced.setFixedHeight(min(ADVANCED_MAX, height + frame))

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
        QTimer.singleShot(0, self._fit_also)
        QTimer.singleShot(0, self._fit_advanced)  # its width, and so its height, changed
        self.house.set_side(HOUSE_WIDE if wide else HOUSE_NARROW)
        self.body.setSpacing(S["lg"] if wide else S["md"])

    def _fit(self):
        """On a narrow window, What happened takes the place of the Check section."""
        self.check_col.setVisible(not (self.narrow and self.what.isVisibleTo(self)))

    # --- the Library: Create now and Delete prefix ------------------------------------------
    def _task_allowed(self, title: str, nothing: str, busy_text: str | None = None) -> bool:
        """The classic window's guards before Create now or Delete prefix, in its order."""
        if self.busy():
            if busy_text:
                self.notice(title, busy_text)
            return False
        if running_as_root():
            self.notice("Not as root", f"{ROOT_MESSAGE} {nothing}")
            return False
        stop = core.games_blocked_text(nothing)
        if stop:
            self.notice("Games folder", stop)
            return False
        return True

    def create_now(self, name: str) -> None:
        """Create now: the plan (prefixes.plan_create through planview.prefix_create_plan),
        the approval (Cancel is the default), then wineboot through prefixes.create_prefix on
        the worker thread, in its own process group, with Stop."""
        if not self._task_allowed("Create prefix", "Nothing was changed."):
            return
        runtime = self.opts.runtime
        tool = self.which("umu-run" if runtime == "proton" else "wine")
        try:
            _plan, extra_env, text = core.prefix_create_plan(
                name, runtime, tool, self.opts.proton_path.strip() or None,
                self.opts.wine_addons)
        except core.CreateRefused as exc:
            self.notice(exc.title, str(exc))
            return
        lead = (f'Create the prefix "{name}" with {"Proton" if runtime == "proton" else "Wine"}?'
                " Nothing else is changed.")
        if not self.confirm(TextDialog(self, "Create prefix?", lead, text, ok="Create")):
            return
        control = route.NativeControl()  # a flag: wineboot's own loop checks it
        make = self.make_prefix

        def work(_emit):
            return make(name, tool, extra_env=extra_env, should_stop=lambda: control.cancelled)

        def done(state, value):
            text, tone = core.create_end_text(state, value)
            self.library.show_status(text, tone)
            self._fill_prefixes()

        self.library.show_status(f"Creating the prefix {name} (this can take a minute)\u2026",
                                 "")
        self._begin_task("prefix", work, done, control, proton=runtime == "proton")

    def delete_prefix(self, name: str) -> None:
        """Delete prefix: prefix_delete's plan (it refuses what is not safe), the plan in the
        approval (Cancel is the default), then the deletion on the worker thread; it checks
        everything again just before deleting."""
        if not self._task_allowed("Delete prefix", "Nothing was deleted.",
                                  "Something is running in this window. Wait until it ends. "
                                  "Nothing was deleted."):
            return
        try:
            plan = self.plan_delete(name)
        except prefix_delete.DeleteRefused as exc:
            self.notice("Cannot delete this prefix", core.delete_refused_text(exc))
            return
        text = prefix_delete.window_text(plan)
        lead, _sep, rest = text.partition("\n\n")
        if not self.confirm(TextDialog(self, "Delete prefix?", lead, rest, ok="Delete")):
            return
        perform = self.perform_delete

        def done(state, value):
            text, ok = core.delete_end_text(state, value, plan)
            self.library.show_status(text, "ok" if ok else "warn")
            if self.opts.existing_prefix == name and not (prefixes_root() / name).is_dir():
                self.opts.existing_prefix = ""
            if self.done_prefix == name:
                self.done_prefix = None
            self._fill_prefixes()

        self.library.show_status(f"Deleting the prefix {name}\u2026", "")
        self._begin_task("delete", lambda _emit: perform(plan, how="window"), done)

    def _begin_task(self, kind, fn, done, control=None, proton=False):
        worker = Worker(fn)
        self.task = {"kind": kind, "worker": worker, "done": done, "control": control,
                     "proton": proton, "stopping": False}
        worker.ended.connect(self._task_ended)
        self.library.set_running(True, control is not None)
        self.refresh()
        worker.start()

    def _task_ended(self, state, value):
        task, self.task = self.task, None
        task["worker"].wait()
        self.library.set_running(False)
        task["done"](state, value)
        self.library.reload()
        self.refresh()

    def task_stop_clicked(self) -> None:
        """Stop the prefix creation (Cancel is the default)."""
        task = self.task
        if task is None or task["control"] is None or task["stopping"]:
            return
        text = core.PREFIX_STOP_TEXT_PROTON if task["proton"] else core.PREFIX_STOP_TEXT
        if not self.confirm(TextDialog(self, "Stop creating the prefix?", PREFIX_STOP_LEAD,
                                       text, ok="Stop", cancel="Keep running")) \
                or self.task is not task:
            return
        task["stopping"] = True
        self.library.stop_btn.setEnabled(False)
        self.library.show_status("Stopping the prefix creation\u2026", "warn")
        task["control"].request_stop()  # sets the flag; wineboot's loop ends its group

    def use_prefix(self, name: str) -> None:
        """Use in Build: install into this existing prefix."""
        if self.busy():
            return
        self.opts.existing_prefix = name
        self.done_prefix = None
        self._fill_prefixes()
        self.show_page("build")
        self.refresh()

    def survey_use(self, path: str) -> None:
        """Survey a folder…'s "Use": that installer on the Build page, chosen as with Choose
        (a disc image asks before it is attached). Nothing is run."""
        if self.busy():
            return
        self.show_page("build")
        self.use_installer(path)

    def survey_approve(self, lead: str, text: str) -> bool:
        """Survey a folder… with disc images: the plan, and approval before any is attached."""
        return self.confirm(TextDialog(self, "Attach the disc images?", lead, text,
                                       ok="Attach and survey"))

    def show_last_run(self, name: str, path) -> None:
        """A prefix's last saved timeline and its run log, read-only."""
        try:
            text = tlmod.read_text(path)
        except OSError as exc:
            text = f"The timeline could not be read ({exc.strerror or exc})."
        log_path = tlmod.log_for(path)
        try:
            log = core.read_log_tail(log_path) if log_path else "This run wrote no log."
        except OSError as exc:
            log = f"The run log could not be read: {exc.strerror or exc}"
        self.confirm(TextDialog(self, f"Last run: {name}", f"The last run of {name}, read from "
                                f"{short_home(path)}.", cancel="Close",
                                tabs=[("Timeline", text), ("Run log", log)]))

    # --- the menu: Keys, About, Choose installer, New prefix -------------------------------
    def new_prefix(self) -> None:
        """Ctrl+N (as the classic window's): the Library's New prefix, its name field ready.
        Create now there shows the plan and asks first; nothing is created here."""
        if self.busy():
            return
        self.show_page("library")
        self.library.focus_new()

    def choose_from_menu(self) -> None:
        if self.busy():
            return
        self.show_page("build")
        self.choose_installer()

    def show_keys(self) -> None:
        """Help > Keyboard shortcuts (F1): the list in a fixed-size dialog."""
        self.notice(KEYS_TITLE, "The keys this window knows. Your desktop's keys move and "
                    "close the window.",
                    core.key_help_text(os.environ.get("XDG_CURRENT_DESKTOP", ""),
                                       core.BOOKLET_KEYS))

    def run_from_keys(self) -> None:
        """Ctrl+Return: Build it, as its button does. The plan to approve opens first; the
        key never skips it, and it does nothing while Build it is off."""
        if self.busy():
            return
        if self.current_page != "build":
            self.show_page("build")
        self._title_edited()  # a name typed but not yet confirmed counts
        if self.install.isEnabled():
            self.install_clicked()

    def last_log(self):
        """(the log path, which run) of this window's last run, else of the newest run in
        the log folder (gitfurl.runhistory); (None, "") when there is none."""
        if self.last and self.last.get("log"):
            return Path(self.last["log"]), "the last run in this window"
        from gitfurl import runhistory

        try:
            runs = runhistory.past_runs(logs_root())
        except OSError:
            runs = []
        run = next((r for r in runs if r.log is not None), None)
        if run is None:
            return None, ""
        return run.log, f"the last run of {run.prefix} ({run.date_words})"

    def show_log(self) -> None:
        """Ctrl+L: during a run, the run's own log box on the Build page gets the focus;
        otherwise the last run's log, read-only, in a dialog. Nothing is written."""
        if self.run is not None:
            if self.current_page != "build":
                self.show_page("build")
            self.scroll_area.ensureWidgetVisible(self.runview.log)
            self.runview.log.setFocus(Qt.ShortcutFocusReason)
            return
        path, which = self.last_log()
        if path is None:
            self.notice("Run log", NO_LOG)
            return
        try:
            text = core.read_log_tail(path)
        except OSError as exc:
            text = f"The run log could not be read: {exc.strerror or exc}"
        self.confirm(TextDialog(self, "Run log", f"The log of {which}, read from "
                                f"{short_home(path)}.", text or "The log is empty.",
                                cancel="Close"))

    def show_about(self) -> None:
        head, _sep, rest = core.about_text(__version__).partition("\n\n")
        self.notice("About gitfurl", head, rest)

    # --- dialogs ---------------------------------------------------------------------------
    def confirm(self, dialog: TextDialog) -> bool:
        """True only when the approve button was pressed (tests replace this)."""
        return dialog.exec() == QDialog.Accepted

    def notice(self, title: str, lead: str, text: str = ""):
        self.confirm(TextDialog(self, title, lead, text, cancel="Close"))

    # --- the run ---------------------------------------------------------------------------
    def install_clicked(self):
        if self.busy():
            return
        stop = core.games_blocked_text("Nothing was run.")
        if stop:  # the games folder chosen in Settings cannot be used now (as in the classic)
            self.notice("Games folder", stop)
            return
        self.refresh()  # decide from the files as they are now
        page, opts = self.page, self.opts
        if not page.ready:
            return
        if self.disc.cleanup_refused(opts.cleanup, self.installer):
            self.notice("Cleanup not allowed", core.cleanup_refusal_text())
            return
        native = page.route == "native"
        prefix = page.choice.extract.prefix if native else prefixes_root() / page.prefix
        try:
            scan_plan = (scanmod.build_scan_plan(page.installer, scanmod.find_clamscan())
                         if opts.scan else None)
        except ValueError as exc:
            self.notice("Cannot scan", f"{model.sentence(str(exc))} Nothing was run.")
            return
        try:
            protect = [prefix, page.choice.extract.dest] if native else [prefix]
            clean = plan_cleanup(page.installer, opts.cleanup,
                                 [*protect, *protected_roots(), logs_root()])
        except ValueError as exc:
            self.notice("Cleanup not allowed", f"{model.sentence(str(exc))} Nothing was run.")
            return
        cleanup_text = clean.describe() if opts.cleanup != "none" else None
        delete_disc = self.disc.delete_wanted(opts.delete_image, self.installer)
        if delete_disc is not None:
            problem = core.DiscSlot.delete_refused(delete_disc, prefix)
            if problem is not None:
                self.notice("Cannot delete the disc image", problem)
                return
        summary, tail = page.summary, self.disc.note(self.installer)
        if delete_disc is not None:
            line = core.as_sentence(discdelete.plan_line(delete_disc.image))
            summary += f"\n{line}"
            tail += f"\n\n{line}"
        try:
            if native:
                db = scanmod.database_info(scan_plan.clamscan) if scan_plan is not None else None
                full = model.native_full_text(page, opts, scan_plan, db, cleanup_text) + tail
                wine = None
            else:
                now = datetime.now()
                wine = model.wine_plan(page, opts, now, scan_plan, cleanup_text, tail)
                full = wine[2]
        except (ValueError, OSError) as exc:
            self.notice("Cannot build", "The plan could not be made. Nothing was run.",
                        str(exc))
            return
        sections = core.plan_sections(
            full, summary, page.destination if native else "", page.prefix, page.create,
            opts.runtime)
        dialog = TextDialog(self, "Install this game?", summary, ok="Install",
                            sections=sections)
        if not self.confirm(dialog):
            return
        # one run at a time: the cleanup and the disc image's delete are chosen again for the
        # next run, as in the classic window
        self.opts.cleanup, self.opts.delete_image = "none", False
        extras = {"clean": clean, "delete": delete_disc, "prefix": prefix, "scan": scan_plan,
                  "changes": opts.show_changes, "find": opts.find_program, "tl": None}
        if wine is None:
            self.start_native(page, opts, extras)
        else:
            self.start_wine(page, opts, *wine[:2], extras)

    def _timeline(self, page, prefix: Path, target=None):
        tl = tlmod.Timeline()
        tlmod.plan_entries(tl, page.det, page.choice, prefix, prefix.is_dir(), page.create,
                           target, self.opts.setup_entries)
        tlmod.choices_entry(tl, page.picked)
        tlmod.approval_entry(tl, "window")
        return tl

    def _begin(self, kind, control, tl, fn, plan=None, extras=None, relaunch=None, live=None):
        """Start fn on the worker thread. `extras`: what the approval chose for after the run
        (the cleanup plan, the disc to delete, the scan); `relaunch(scan_result)` runs the
        same plan again after a ClamAV match you chose to override."""
        self.run = {"kind": kind, "control": control, "timeline": tl, "notes": [],
                    "stage": 0, "page": self.page, "stopping": False, "plan": plan,
                    "extras": extras or {}, "relaunch": relaunch, "activity": live}
        self.asks = []
        self.last = None
        self.what.hide()
        self._fit()
        self.footer.show()
        self.stop.setEnabled(True)
        self.bar.setValue(0)
        self.rate.setText("")
        restyle(self.rate, tone="")
        self._show_place(None)
        self.runview.begin(self.page.stages)
        self._show_stage(0)
        worker = Worker(fn)
        worker.sample.connect(self._sample)
        worker.ended.connect(self._ended)
        self.run["worker"] = worker
        self.refresh()
        worker.start()
        self.runview.tick(self.run)
        self.tick_timer.start()
        # the page turns to step 4 once it is laid out
        QTimer.singleShot(0, lambda: self.scroll_area.ensureWidgetVisible(self.runview, 0, 0))

    def start_native(self, page, opts, extras, scan_result=None, allow_hit=False):
        plan = page.native_plan
        xplan = plan.extract
        control = route.NativeControl()
        tl = extras["tl"] or self._timeline(page, xplan.prefix, xplan.target)
        extras["tl"] = tl
        record = activity.Activity()
        create = self.create_prefix
        memory, detailed = opts.memory_limit, opts.detailed_log

        def work(emit):
            previous = None

            def place_changed(place):
                nonlocal previous
                if place != previous:
                    previous = place
                    emit(place)

            return route.perform_native(
                plan, control, memory_limit=memory, scan_plan=extras["scan"],
                scan_result=scan_result, allow_scan_hit=allow_hit,
                on_progress=lambda d, t, e: emit(core.NativeSample(d, t, e)),
                on_place=place_changed, on_note=emit,
                detailed_log=detailed, timeline=tl, activity=record, create=create)

        self._begin("native", control, tl, work, extras=extras,
                    relaunch=lambda result: self.start_native(page, opts, extras, result, True),
                    live=lambda: activity.panel_text(record.snapshot()))

    def start_wine(self, page, opts, plan, staging, extras, scan_result=None,
                   allow_hit=False):
        from gitfurl.namelinks import run_staged
        from gitfurl.runner import RunControl, RunOptions, run_tracked

        control = RunControl()
        tl = extras["tl"] or self._timeline(page, plan.prefix)
        extras["tl"] = tl
        tool = self.which("umu-run" if opts.runtime == "proton" else "wine")
        create = not plan.prefix.is_dir() and opts.create_prefix
        track = extras["changes"] or extras["find"]
        detailed = opts.detailed_log
        picked = page.picked
        choices_line = picked.record() if picked and picked.applied else None

        def work(emit):
            # Setup's own message boxes (unattended runs): the bridge hands each box to this
            # window's thread through the worker's signal and waits for the dialog's answer.
            options = RunOptions(on_progress=emit, progress_interval=3.0,
                                 detailed_log=detailed, control=control, on_note=emit,
                                 stall_after_s=core.WINDOW_STALL_S, timeline=tl,
                                 on_prompt=core.PromptBridge(emit), scan_result=scan_result,
                                 allow_scan_hit=allow_hit, choices_line=choices_line)
            return run_staged(staging, lambda: run_tracked(plan, tool, create, track,
                                                           options=options), on_line=emit)

        self._begin("wine", control, tl, work, plan, extras=extras,
                    relaunch=lambda result: self.start_wine(page, opts, plan, staging, extras,
                                                            result, True))

    def _show_stage(self, index: int):
        run = self.run
        stages = run["page"].stages
        index = min(index, len(stages) - 2)
        run["stage"] = index
        self._fill_strip(stages, index, done=index)
        self.runview.set_stage(stages, index, index)
        self.set_house(model.house_for(stages, index))
        what = "Stopping" if run["stopping"] else stages[index]
        self.stage_line.setText(f"Stage {index + 1} of {len(stages) - 1}: {what}")
        self._progress_words()

    def _show_place(self, place: route.NativePlace | None) -> None:
        full = core.native_place_text(place)
        shown = full
        if place is not None:
            metrics = self.place_line.fontMetrics()
            suffix = " · " + core.native_place_text(replace(place, archive=""))
            width = self.place_line.maximumWidth()
            archive = metrics.elidedText(
                place.archive, Qt.ElideMiddle, max(0, width - metrics.horizontalAdvance(suffix)))
            shown = metrics.elidedText(archive + suffix, Qt.ElideRight, width)
        self.place_line.setText(shown)
        self.place_line.setToolTip(full)

    def _progress_words(self) -> None:
        """The progress bar's accessible value includes the full archive and method."""
        parts = [self.stage_line.text(), self.place_line.toolTip(), self.rate.text()]
        self.bar.set_words(". ".join(p for p in parts if p))

    def _sample(self, smp):
        run = self.run
        if run is None:
            return
        if isinstance(smp, core.PromptRequest):  # Setup's own message box: ask the user
            self.ask_setup(smp)
            return
        stages = run["page"].stages
        if isinstance(smp, str):
            run["notes"].append(smp)
            if core.keeps_note(smp) and not run["stopping"]:  # a crash or a stall: it stays
                self.rate.setText(smp.splitlines()[0])
                restyle(self.rate, tone="warn")
                self._progress_words()
            if smp.startswith("ClamAV scan") and stages[run["stage"]] == model.SCAN_STAGE:
                self._show_stage(run["stage"] + 1)  # the scan passed
            return
        work = model.work_stage(stages)
        if run["stage"] < work:
            self._show_stage(work)
        if isinstance(smp, route.NativePlace):
            self._show_place(smp)
            self._progress_words()
            return
        try:
            if isinstance(smp, core.NativeSample):
                self.bar.setValue(int(smp.percent))
                line = smp.line()
            else:  # Setup's payload read is not the installation's progress
                line = f"{smp.line()} (payload read, not install progress)"
                run["activity"] = lambda smp=smp: activity.wine_panel_text(smp)
        except Exception:  # noqa: BLE001 - a bad sample must not stop the run's display
            line = "Progress is unavailable for this run."
        if self.rate.property("tone") != "warn":
            self.rate.setText(line.splitlines()[0] if line else "")
        self._progress_words()

    def ask_setup(self, req) -> SetupAsksDialog:
        """Show one of Setup's message boxes; the answer (or None) goes back to the run."""
        self.stage_line.setText(f"Setup asks: {req.prompt.one_line}")
        self._progress_words()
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
                            core.NATIVE_STOP_LINE if native else
                            PORTABLE_STOP_TEXT if run["plan"] is not None and run["plan"].portable
                            else WINE_STOP_TEXT, ok="Stop",
                            cancel="Keep running")
        if not self.confirm(dialog) or self.run is not run:
            return
        run["stopping"] = True
        self.stop.setEnabled(False)
        self._show_stage(run["stage"])
        run["timeline"].add("note", "You pressed Stop", "you confirmed the Stop dialog; only "
                            "what gitfurl started is stopped")
        threading.Thread(target=run["control"].request_stop, daemon=True).start()

    def deliver_ended(self) -> None:
        """After Quit waited for a worker thread: deliver its queued end now, while the window
        and the run's objects are alive. Left queued, it would arrive at a later event loop
        (another window's, in tests) or be destroyed at exit with the objects it refers to
        already gone, which can crash the process."""
        QCoreApplication.sendPostedEvents(None, QEvent.MetaCall)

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
        run["worker"].fn = None  # on this (the UI) thread: nothing of the run stays reachable
        self.tick_timer.stop()
        page, tl, extras = run["page"], run["timeline"], run["extras"]
        stopping = run["stopping"] or run["control"].cancelled
        # lines: added to the result text and What happened; shown: What happened only
        log, after, lines, shown, prefix = None, "", [], [], extras.get("prefix")
        hint_list = []
        clean = extras.get("clean")
        cleaning = clean is not None and clean.mode != "none"
        if state == "error" and isinstance(value, scanmod.ScanBlocked):
            if self.scan_override(run, value, stopping):
                return  # the same plan runs again, the match allowed
            what = whatmod.WhatHappened("The ClamAV scan stopped the run. Nothing was run or "
                                        "created.", next="see Details.", tone=whatmod.WARN)
            result = str(value)
            lines.append(self.finish_delete(extras, False, "the ClamAV scan stopped the run"))
        elif state == "error":
            what = whatmod.WhatHappened(f"The run failed: {value}", next="see Details.",
                                        tone=whatmod.FAIL)
            result = str(value)
            lines.append(self.finish_delete(
                extras, False, "the unpack failed" if run["kind"] == "native"
                else "the run failed"))
        elif run["kind"] == "native":
            xplan = page.native_plan.extract
            res = value.result
            what = whatmod.native(res.status if res else value.status,
                                  res.result if res else None, xplan.target, page.prefix,
                                  tl.entries(), core.window_words(value.message or ""))
            cleanup_line = None
            if cleaning:
                if core.native_cleanup_allowed(value, stopping):
                    deleted, problems = perform_cleanup(clean, 0)
                    cleanup_line = f"Cleanup: deleted {deleted} file(s)" + (
                        f", {len(problems)} problem(s)" if problems else "")
                else:
                    cleanup_line = "Cleanup skipped: you pressed Stop." if stopping else "skipped"
            if res is not None and res.status == 0 and stopping:
                run["notes"].append("Stop came after the unpack had finished; the files are "
                                    "complete.")
            result, _tone = core.native_end_text(value, cleanup_line, run["notes"])
            if cleanup_line:  # the end text has it already; What happened shows it too
                shown.append("Cleanup skipped." if cleanup_line == "skipped" else cleanup_line)
            log = res.log_path if res else None
            if res is None:
                done = (False, "the unpack did not complete")
            elif stopping:
                done = (False, "you pressed Stop")
            else:
                done = discdelete.native_success(res)
            lines.append(self.finish_delete(extras, *done, log, prefix))
        else:
            plan = run["plan"]
            told = plan.unattended.target if plan is not None and plan.unattended else None
            report = getattr(value, "unattended", None)
            folder = (report.folder if report is not None and report.folder_exists
                      else prefixes_root() / page.prefix / "drive_c")
            changes = getattr(value, "changes", None)
            what = whatmod.wine(value, page.prefix, run["control"].cancelled, told, folder,
                                changes, tl.entries())
            # read-only advice from the run's logs; it changes nothing about the outcome
            hint_list = hintsmod.for_result(value, plan.prefix if plan is not None
                                            else prefixes_root() / page.prefix)
            facts = describe_result(value)
            result = (f"Installer exited with status {value.status}\n{facts or ''}\n"
                      f"Local log: {value.log_path}")
            log = value.log_path
            if cleaning:
                if run["control"].cancelled:
                    lines.append("Cleanup skipped.")
                elif value.status == 0:
                    deleted, problems = perform_cleanup(clean, value.status)
                    lines.append(f"Cleanup: deleted {deleted} file(s)" + (
                        f", {len(problems)} problem(s)" if problems else ""))
                else:
                    lines.append("Cleanup skipped: the installer did not exit with status 0.")
            if run["control"].cancelled:
                lines.append(self.finish_delete(extras, False, "the run was stopped", log,
                                                prefix))
            else:
                lines.append(self.finish_delete(
                    extras, value.status == 0, f"the installer exited with status "
                    f"{value.status}", log, prefix))
            if changes is not None and not run["control"].cancelled:
                after = core.after_install_text(changes, extras.get("changes", False),
                                                extras.get("find", False),
                                                prefixes_root() / page.prefix,
                                                bool(plan is not None and plan.portable))
        lines = [ln for ln in lines if ln]
        result += "".join(f"\n{ln}" for ln in lines)
        lines = shown + lines
        try:
            tl.save(logs_root(), page.prefix)
        except OSError:
            pass
        tl.end(*tlmod.end_words(what.outcome, what.where))
        stopped = run["stopping"] or what.outcome.startswith("You stopped")
        good = state == "ok" and not stopped and what.tone != whatmod.FAIL
        self.last = {"what": what, "result": result, "log": log, "timeline": tl, "good": good,
                     "crc": bool(state == "ok" and run["kind"] == "native" and value.result
                                 and value.result.result.crc_errors),
                     "lines": lines, "after": after, "hints": hint_list}
        self.done_prefix = page.prefix if good else None
        stages = page.stages
        self.set_house(model.house_for(stages, run["stage"], "ok" if good else "fail"))
        self._fill_strip(stages, None if good else run["stage"],
                         done=len(stages) if good else run["stage"])
        self.runview.set_stage(stages, None if good else run["stage"],
                               len(stages) if good else run["stage"])
        self.runview.tick(run)  # the run's last state stays on screen
        self.footer.hide()
        self._show_what()
        self.refresh()
        if self.current_page == "build":  # the focus to the result (not on another page)
            self.what.setFocus(Qt.OtherFocusReason)
            QTimer.singleShot(0, lambda: self.scroll_area.ensureWidgetVisible(self.what, 0, 0))
        verdict = "stopped" if stopped else "finished" if good else "failed"
        self.notifier.tell(end_line(page.prefix, verdict, what.outcome))

    def scan_override(self, run, blocked, stopping: bool) -> bool:
        """After a ClamAV match (not an error, not a Stop): a second confirmation whose
        default is Cancel. True when the run was started again with the match allowed."""
        result = blocked.result
        if result is None or result.status != scanmod.HIT or stopping \
                or run["relaunch"] is None:
            return False
        title, text = core.scan_override_question(blocked, run["kind"] == "native")
        question = text.rsplit("\n\n", 1)[-1]
        if not self.confirm(TextDialog(self, title, question, str(blocked),
                                       ok="Unpack anyway" if run["kind"] == "native"
                                       else "Run anyway")):
            return False
        run["relaunch"](result)
        return True

    def finish_delete(self, extras, success: bool, why: str, log_path=None,
                      prefix=None) -> str:
        """After the run: discdelete.finish() for the disc chosen at the approval (detach,
        the checks, then a last question whose default is Keep). Returns the outcome line
        ("" when nothing was chosen); it never changes how the run ended."""
        attached, extras["delete"] = extras.get("delete"), None
        if attached is None:
            return ""

        def ask(text):
            return self.confirm(TextDialog(self, DELETE_TITLE, text,
                                           core.DiscSlot.delete_detail(attached),
                                           ok="Delete", cancel="Keep"))

        outcome, cleared = self.disc.finish_delete(attached, success, why, ask, prefix)
        if cleared:  # detached: its Setup is gone from the page
            self.installer = ""
        line = outcome.line()
        tl = extras.get("tl")
        if tl is not None:
            tl.add("cleanup", line, "you chose to delete the disc image after this run")
        discdelete.append_log(log_path, line)
        return line

    def _show_what(self):
        what = self.last["what"]
        self.outcome.setText(what.outcome)
        restyle(self.outcome, tone=what.tone)
        self.where.setText(what.where)
        self.where.setVisible(bool(what.where))
        self.next.setText(f"Next: {what.next}" if what.next else "")
        self.next.setVisible(bool(what.next))
        lines = self.last.get("lines") or []
        self.after_lines.setText("\n".join(lines))
        self.after_lines.setVisible(bool(lines))
        self._fill_hints(self.last.get("hints") or [])
        self.report_btn.setVisible(bool(self.last.get("after")))
        self.open_btn.setEnabled(what.folder is not None)
        self.keep_btn.setVisible(self.last["crc"])
        self.small_house.setVisible(self.last["good"])
        self.what.setAccessibleDescription(" ".join(
            t for t in (what.outcome, what.where, self.next.text(), *lines) if t))
        self.what.show()
        self._fit()

    def _fill_hints(self, hint_list) -> None:
        """Under the result: at most hints.MAX_HINTS hints, each one line, its next step and
        a Details link that shows the log line it matched."""
        clear(self.hints_lay)
        self.hints_w.setVisible(bool(hint_list))
        if not hint_list:
            return
        self.hints_lay.addWidget(label(hintsmod.TITLE, "settingname"))
        for h in hint_list[:hintsmod.MAX_HINTS]:
            row = QHBoxLayout()
            row.setSpacing(S["sm"])
            row.addWidget(label(h.text), 1)
            more = QPushButton("Details", objectName="link")
            more.clicked.connect(lambda _c=False, h=h: self.show_hint(h))
            row.addWidget(more, 0, Qt.AlignTop)
            self.hints_lay.addLayout(row)
            self.hints_lay.addWidget(label(f"Next: {h.step}", "muted"))

    def show_hint(self, h) -> None:
        self.notice("What probably went wrong: details", hintsmod.details_lead(h), h.line)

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
                ("Run log", log)] + ([(core.AFTER_INSTALL_TITLE, last["after"])]
                                     if last.get("after") else [])

    def show_details(self):
        if self.last is None:
            return
        self.confirm(TextDialog(self, "What happened: details", self.last["what"].outcome,
                                cancel="Close", tabs=self.details_tabs()))

    def show_after_report(self):
        """The result step's report: what the installer changed, the installed program."""
        if not (self.last and self.last.get("after")):
            return
        self.confirm(TextDialog(self, core.AFTER_INSTALL_TITLE, "Read from the prefix before "
                                "and after Setup ran. Nothing was changed.",
                                self.last["after"], cancel="Close"))

    def retry_keeping(self):
        self.opts.keep_bad_file_crc = True
        self.done_prefix = None  # a new run, into a new prefix
        self.last = None
        self.refresh()
        self.install_clicked()


CRASH_TITLE = "Something went wrong"
CRASH_LEAD = ("{name}: {value}\n\nNothing more was started. The details are below and on the "
              "terminal if you started gitfurl from one.")


def install_excepthook(win: BookletWindow, stream=None):
    """An error in the window's own code (a slot, a timer): the traceback goes to stderr, and a
    dialog says so; the window stays open. Errors while that dialog is open are only printed.
    Returns the previous hook."""
    previous = sys.excepthook
    state = {"open": False}

    def hook(kind, value, tb):
        text = "".join(traceback.format_exception(kind, value, tb))
        print(text, file=stream or sys.stderr, end="")
        if state["open"]:
            return
        state["open"] = True
        try:
            win.confirm(TextDialog(win, CRASH_TITLE, CRASH_LEAD.format(
                name=kind.__name__, value=value), text, cancel="Close"))
        except Exception:  # noqa: BLE001 - the dialog itself failed: stderr has it
            pass
        finally:
            state["open"] = False

    sys.excepthook = hook
    return previous


def load_fonts() -> None:
    """The bundled Open Sans (no download, nothing registered system-wide)."""
    folder = Path(__file__).resolve().parent.parent / "fonts"
    if (folder / "OpenSans.ttf").is_file():
        QFontDatabase.addApplicationFont(str(folder / "OpenSans.ttf"))


def make_qapplication(on_start_failure=None) -> QApplication:
    """The QApplication. With on_start_failure, a fatal Qt message while it is made (no
    platform plugin, no display, a missing library) goes to on_start_failure(message), which
    must not return (Qt aborts after it); other messages from that moment are kept and
    printed once Qt has started. Afterwards Qt's own message handling is back."""
    app = QApplication.instance()
    if app is not None or on_start_failure is None:
        return app or QApplication(sys.argv[:1])
    kept: list[str] = []

    def during_start(kind, _context, message):
        if kind == QtMsgType.QtFatalMsg:
            on_start_failure(message)
        kept.append(message)

    qInstallMessageHandler(during_start)
    try:
        app = QApplication(sys.argv[:1])
    finally:
        qInstallMessageHandler(None)
    for message in kept:
        print(message, file=sys.stderr)
    return app


def light_palette() -> QPalette:
    """Qt's own colours pinned to the light look (style.PALETTE), whatever the desktop's
    theme: menus, tooltips, lists and Qt's file dialog stay dark text on light paper."""
    pal = QPalette()
    for group, roles in ((QPalette.All, style.PALETTE),
                         (QPalette.Disabled, style.PALETTE_DISABLED)):
        for role, colour in roles.items():
            pal.setColor(group, getattr(QPalette.ColorRole, role), QColor(colour))
    return pal


def apply_stylesheet() -> None:
    """The stylesheet again (after the text size changed). Qt re-polishes every widget."""
    app = QApplication.instance()
    if app is not None:
        app.setStyleSheet(stylesheet())


def app_icon() -> QIcon:
    """gitfurl's icon: the file the classic window and the desktop entry use."""
    from gitfurl.desktop import PACKAGE_ICON

    return QIcon(str(PACKAGE_ICON)) if PACKAGE_ICON.is_file() else QIcon()


def application(on_start_failure=None) -> QApplication:
    app = make_qapplication(on_start_failure)
    app.setApplicationName("gitfurl")
    QGuiApplication.setDesktopFileName("gitfurl")
    app.setWindowIcon(app_icon())
    load_fonts()
    size = app.font().pointSizeF()
    font = QFont("Open Sans")
    if size > 0:
        font.setPointSizeF(size)
    app.setFont(font)
    app.setPalette(light_palette())
    app.setStyleSheet(stylesheet())
    access.install()
    return app


def run(on_start_failure=None) -> int:
    prefs = viewprefs.load()
    style.TEXT_SCALE = prefs.scale  # the saved text size, before the stylesheet is made
    app = application(on_start_failure)
    win = BookletWindow()
    install_excepthook(win)
    width, height = (1440, 900)
    if prefs.remember_size and prefs.size:
        width, height = (int(n) for n in prefs.size.split("x"))
    win.resize(width, height)
    win.show()
    QTimer.singleShot(0, win.refresh)
    try:
        return app.exec()
    finally:  # also when the window ended another way than closeEvent
        win.detach_disc(window=False)
