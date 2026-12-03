"""The Library page: the prefixes in the games folder, Create now, Check files and Delete prefix.

The same list, states, guards and plans as the classic window's Library (planview.library_rows,
prefix_create_plan, prefix_delete.plan_delete_prefix and window_text). The page only shows them
and calls the window back; the window asks for every approval and runs the action. Check files
(read-only, so it needs no approval) opens its own small dialog (qt.checkdialog), as do
Program… (qt.programdialog: choose the program, copy its start command) and Survey a folder…
(qt.surveydialog: a dry run of every installer in a folder; disc images only after the
window's approval). Nothing here creates, starts or deletes anything."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gitfurl import planview as core
from gitfurl import theme
from gitfurl import timeline as tlmod
from gitfurl.qt.access import name as a11y_name
from gitfurl.qt.blocks import KnobBlock
from gitfurl.qt.common import clear, label, restyle, scroll_page
from gitfurl.qt.settings_page import short_home
from gitfurl.qt.style import S

STATE_COLOURS = {"ready": theme.FOREST_SLATE, "incomplete": theme.WORKSHOP_ORANGE,
                 "not created yet": theme.PAPER_BORDER}
EMPTY = "No prefixes yet. Your first build makes one, or name one above and press Create now."
SURVEY_NOTE = ("Which installers in a folder gitfurl can unpack itself, which need Setup, and "
               "why: a dry run of each, read-only.")
NEW_LEAD = "A new, empty prefix in the games folder, made with the runtime chosen in Build's " \
           "Advanced section ({runtime}). Nothing runs before you approve its plan."


def program_detail(name: str) -> str:
    """The card's line: the recorded runtime (or that it is not recorded) and the program
    chosen for the prefix (gitfurl.prefixrecord). Reads gitfurl's own small record and,
    without one, the heads of its own logs of runs in this prefix."""
    from gitfurl import prefixrecord as pr

    record = pr.load(name)
    known, problem = pr.usable_runtime(name)
    if known is None:
        runtime = pr.UNUSABLE if record.problem else pr.NOT_RECORDED
    else:
        runtime = "runtime: Proton" if known.kind == "proton" else "runtime: Wine"
        if known.source:
            runtime += " (from a log; not recorded)"
        if problem:
            runtime += " (not found)"
    program = (f"program: {record.program.windows()}" if record.program else pr.NO_PROGRAM)
    return f"{runtime} · {program}"


class PrefixCard(QFrame):
    """One prefix: its block, name, folder and state, and its actions. It takes the keyboard
    focus (Tab, a click, or Up and Down in the Library); `keys(card, key)` gets the keys it
    is sent (Enter and Return open it) and says whether it used the key."""

    def __init__(self, name: str, path, state: str, actions, keys=None, detail: str = ""):
        super().__init__(objectName="section")
        self.name, self.state = name, state
        self.keys = keys
        self.setProperty("card", "prefix")
        self.setFocusPolicy(Qt.StrongFocus)
        a11y_name(self, f"Prefix {name}, {state}",
                  " ".join(t for t in (str(short_home(path)), detail,
                                       "Enter uses it in Build." if any(
                                           a[0] == "use" for a in actions) else "") if t))
        row = QHBoxLayout(self)
        row.setContentsMargins(S["md"], S["sm"], S["md"], S["sm"])
        row.setSpacing(S["md"])
        row.addWidget(KnobBlock(STATE_COLOURS.get(state, theme.PAPER_BORDER), 2, "", 26), 0,
                      Qt.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(label(name, "cardname", wrap=False))
        col.addWidget(label(short_home(path), "muted"))
        self.detail = label(detail, "muted")  # the runtime and the chosen program
        col.addWidget(self.detail)
        if not detail:  # hidden only: setVisible(True) before it has a parent would open it
            self.detail.hide()  # as a window of its own
        row.addLayout(col, 1)
        self.state_label = label(state, "cardstate", wrap=False)
        restyle(self.state_label, state=state.replace(" ", ""))
        row.addWidget(self.state_label, 0, Qt.AlignVCenter)
        self.buttons: dict[str, QPushButton] = {}
        for key, text, slot in actions:
            b = QPushButton(text)
            a11y_name(b, f"{text.rstrip('…')}: {name}")
            b.clicked.connect(lambda _c=False, f=slot, n=name: f(n))
            row.addWidget(b, 0, Qt.AlignVCenter)
            self.buttons[key] = b

    def keyPressEvent(self, event):  # noqa: N802 - Qt's name
        if self.keys is not None and self.keys(self, event.key()):
            event.accept()
            return
        super().keyPressEvent(event)


class LibraryPage:
    """`create(name)`, `delete(name)`, `use(name)`, `last_run(name, path)` and `stop()` are the
    window's; `runtime()` names the runtime Create now uses; `busy()` is True while anything
    runs. `use_installer(path)` puts an installer on the Build page and `approve(lead, text)`
    asks before disc images are attached (both the window's, for Survey a folder…)."""

    def __init__(self, create, delete, use, last_run, stop, runtime, busy,
                 use_installer=None, approve=None):
        self.create_fn, self.delete_fn, self.use_fn = create, delete, use
        self.last_run_fn, self.runtime, self.busy = last_run, runtime, busy
        self.use_installer_fn, self.approve_fn = use_installer, approve
        self.check_args: dict = {}  # tests: {"check": a stand-in for checkfiles.check}
        self.program_args: dict = {}  # tests: {"clipboard": a stand-in for the clipboard}
        # tests: {"run": a stand-in for survey.run, "pick_save": ...}; pick_folder() -> path
        self.survey_args: dict = {}
        self.pick_folder = self._pick_folder
        self.widget, lay = scroll_page("Library", core.LIBRARY_LEAD)
        self.games_note = label("", "warn")  # the games folder: a lost drive, old prefixes
        self.games_note.hide()
        lay.addWidget(self.games_note)
        self.banner_slot = QVBoxLayout()  # the window's Wine-missing banner goes here
        lay.addLayout(self.banner_slot)

        # New prefix: a name, then Create now (one action)
        box = QFrame(objectName="inset")
        bl = QVBoxLayout(box)
        bl.setContentsMargins(S["md"], S["sm"], S["md"], S["sm"])
        bl.setSpacing(S["xs"])
        head = QHBoxLayout()
        head.setSpacing(S["sm"])
        head.addWidget(label("+", "subnum", wrap=False))
        head.addWidget(label("New prefix", "subtitle", wrap=False))
        self.name = QLineEdit()
        self.name.setPlaceholderText("a name: letters, digits, '-' or '_'")
        a11y_name(self.name, "New prefix name", "Letters, digits, '-' or '_'.")
        self.name.returnPressed.connect(self.create_clicked)
        head.addWidget(self.name, 1)
        self.create_btn = QPushButton("Create now")
        self.create_btn.clicked.connect(self.create_clicked)
        head.addWidget(self.create_btn)
        self.stop_btn = a11y_name(QPushButton("Stop"), "Stop creating the prefix")
        self.stop_btn.clicked.connect(stop)
        self.stop_btn.hide()
        head.addWidget(self.stop_btn)
        bl.addLayout(head)
        self.new_note = label("", "muted")
        bl.addWidget(self.new_note)
        lay.addWidget(box)
        srow = QHBoxLayout()
        srow.setSpacing(S["sm"])
        self.survey_btn = a11y_name(QPushButton("Survey a folder…"), "Survey a folder")
        self.survey_btn.setToolTip(SURVEY_NOTE)
        self.survey_btn.clicked.connect(self.survey_folder)
        srow.addWidget(self.survey_btn)
        srow.addWidget(label(SURVEY_NOTE, "muted"), 1)
        lay.addLayout(srow)
        self.status = label("", "lead")  # the last Create now or Delete, as plain text
        self.status.hide()
        lay.addWidget(self.status)

        self.list_box = QWidget()
        self.cards_lay = QVBoxLayout(self.list_box)
        self.cards_lay.setContentsMargins(0, 0, 0, 0)
        self.cards_lay.setSpacing(S["sm"])
        lay.addWidget(self.list_box)
        self.empty = label(EMPTY, "muted")
        lay.addWidget(self.empty)
        lay.addStretch(1)
        self.cards: dict[str, PrefixCard] = {}
        for key, delta in ((Qt.Key_Down, 1), (Qt.Key_Up, -1)):
            QShortcut(QKeySequence(key), self.widget, activated=lambda d=delta: self.move(d))

    # --- the list --------------------------------------------------------------------------
    def reload(self) -> None:
        from gitfurl.runner import logs_root

        note = core.games_folder_note(short_home)
        self.games_note.setText(note)
        self.games_note.setVisible(bool(note))
        rows = core.library_rows()
        clear(self.cards_lay)
        self.cards = {}
        logs = logs_root()
        for name, path, state in rows:
            actions = []
            if state == "ready":
                actions.append(("use", "Use in Build", self.use_fn))
                actions.append(("program", "Program…", self.choose_program))
            last = tlmod.latest(logs, name)
            if last is not None:
                actions.append(("last", "Last run", lambda n, p=last: self.last_run_fn(n, p)))
            if state != "not created yet":
                actions.append(("check", "Check files", self.check_files))
            actions.append(("delete", "Delete…", self.delete_fn))
            card = PrefixCard(name, path, state, actions, self.card_key,
                              program_detail(name) if state == "ready" else "")
            self.cards_lay.addWidget(card)
            self.cards[name] = card
        self.empty.setVisible(not rows)
        self.list_box.setVisible(bool(rows))
        self.refresh()

    def refresh(self) -> None:
        """The buttons' state: off while anything runs."""
        busy = self.busy()
        self.new_note.setText(NEW_LEAD.format(runtime=self.runtime()))
        self.create_btn.setEnabled(not busy)
        self.survey_btn.setEnabled(not busy)
        self.name.setEnabled(not busy)
        for card in self.cards.values():
            for b in card.buttons.values():
                b.setEnabled(not busy)

    def show_status(self, text: str, tone: str) -> None:
        self.status.setText(text)
        restyle(self.status, tone=tone)
        self.status.setVisible(bool(text))

    def suggest(self, name: str) -> None:
        """Fill the name field (the Build page's prefix that does not exist yet)."""
        if not self.name.text().strip() and name:
            self.name.setText(name)

    # --- the keyboard: Up and Down move between the cards, Enter opens one -----------------
    def card_key(self, card: PrefixCard, key) -> bool:
        if key in (Qt.Key_Return, Qt.Key_Enter):
            self.open(card.name)
            return True
        return False

    def move(self, delta: int) -> None:
        """Up or Down while the Library is shown (as the classic window's): the next or the
        previous card, kept at the ends; from outside the list, the first card."""
        cards = list(self.cards.values())
        if not cards:
            return
        focus = QApplication.focusWidget()
        i = cards.index(focus) + delta if focus in cards else 0
        card = cards[max(0, min(len(cards) - 1, i))]
        card.setFocus(Qt.TabFocusReason)
        self.widget.ensureWidgetVisible(card)  # the page is a scroll area (scroll_page)

    def open(self, name: str) -> None:
        """Enter on a card: Use in Build for a ready prefix; a name with no prefix yet goes
        into New prefix for Create now (nothing is created before its approval)."""
        card = self.cards.get(name)
        if card is None or self.busy():
            return
        if "use" in card.buttons:
            self.use_fn(name)
        elif card.state == "not created yet":
            self.name.setText(name)
            self.name.setFocus(Qt.TabFocusReason)

    def focus_new(self) -> None:
        """Ctrl+N: the New prefix name, ready to type."""
        self.name.setFocus(Qt.ShortcutFocusReason)
        self.name.selectAll()

    # --- actions ---------------------------------------------------------------------------
    def create_clicked(self) -> None:
        self.create_fn(self.name.text().strip())

    def check_files(self, name: str):
        """Check files: re-read what the native route wrote into `name` and compare it with
        gitfurl's record, in a dialog with Stop (gitfurl.checkfiles; read-only)."""
        from gitfurl.qt.checkdialog import CheckDialog

        if self.busy():
            return None
        dialog = CheckDialog(self.widget.window(), name, **self.check_args)
        dialog.finished.connect(dialog.deleteLater)  # closed: stopped and waited for first
        dialog.start()
        self.show_dialog(dialog)
        return dialog

    def choose_program(self, name: str):
        """Program…: choose the program to start in `name` and copy its start command
        (qt.programdialog). Nothing is started."""
        from gitfurl.qt.programdialog import ProgramDialog

        if self.busy():
            return None
        dialog = ProgramDialog(self.widget.window(), name, **self.program_args)
        dialog.finished.connect(lambda _r, n=name: self.update_detail(n))
        dialog.finished.connect(dialog.deleteLater)
        self.show_dialog(dialog)
        return dialog

    def _pick_folder(self) -> str:
        from pathlib import Path

        return QFileDialog.getExistingDirectory(self.widget.window(),
                                                "Choose a folder of installers",
                                                str(Path.home()))

    def survey_folder(self):
        """Survey a folder…: a dry run of every installer in a folder you pick
        (qt.surveydialog; read-only unless you include disc images and approve)."""
        from gitfurl.qt.surveydialog import SurveyDialog

        if self.busy():
            return None
        folder = self.pick_folder()
        if not folder:
            return None
        dialog = SurveyDialog(self.widget.window(), folder, use=self.use_installer_fn,
                              approve=self.approve_fn, **self.survey_args)
        dialog.finished.connect(dialog.deleteLater)  # closed: stopped and waited for first
        dialog.start()
        self.show_dialog(dialog)
        return dialog

    def update_detail(self, name: str) -> None:
        card = self.cards.get(name)
        if card is not None:
            text = program_detail(name)
            card.detail.setText(text)
            card.detail.setVisible(bool(text))

    @staticmethod
    def show_dialog(dialog) -> None:
        dialog.exec()

    def set_running(self, on: bool, stoppable: bool = False) -> None:
        self.stop_btn.setVisible(on and stoppable)
        self.stop_btn.setEnabled(on and stoppable)
        self.refresh()
