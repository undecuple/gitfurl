"""The Library page: the prefixes in the games folder, Create now and Delete prefix.

The same list, states, guards and plans as the classic window's Library (planview.library_rows,
prefix_create_plan, prefix_delete.plan_delete_prefix and window_text). The page only shows them
and calls the window back; the window asks for every approval and runs the action. Nothing here
creates, starts or deletes anything."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout, QWidget

from gitfurl import planview as core
from gitfurl import theme
from gitfurl import timeline as tlmod
from gitfurl.qt.blocks import KnobBlock
from gitfurl.qt.common import clear, label, restyle, scroll_page
from gitfurl.qt.settings_page import short_home
from gitfurl.qt.style import S

STATE_COLOURS = {"ready": theme.FOREST_SLATE, "incomplete": theme.WORKSHOP_ORANGE,
                 "not created yet": theme.PAPER_BORDER}
EMPTY = "No prefixes yet. Your first build makes one, or name one above and press Create now."
NEW_LEAD = "A new, empty prefix in the games folder, made with the runtime chosen in Build's " \
           "Advanced section ({runtime}). Nothing runs before you approve its plan."


class PrefixCard(QFrame):
    """One prefix: its block, name, folder and state, and its actions."""

    def __init__(self, name: str, path, state: str, actions):
        super().__init__(objectName="section")
        self.name, self.state = name, state
        row = QHBoxLayout(self)
        row.setContentsMargins(S["md"], S["sm"], S["md"], S["sm"])
        row.setSpacing(S["md"])
        row.addWidget(KnobBlock(STATE_COLOURS.get(state, theme.PAPER_BORDER), 2, "", 26), 0,
                      Qt.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(label(name, "cardname", wrap=False))
        col.addWidget(label(short_home(path), "muted"))
        row.addLayout(col, 1)
        self.state_label = label(state, "cardstate", wrap=False)
        restyle(self.state_label, state=state.replace(" ", ""))
        row.addWidget(self.state_label, 0, Qt.AlignVCenter)
        self.buttons: dict[str, QPushButton] = {}
        for key, text, slot in actions:
            b = QPushButton(text)
            b.clicked.connect(lambda _c=False, f=slot, n=name: f(n))
            row.addWidget(b, 0, Qt.AlignVCenter)
            self.buttons[key] = b


class LibraryPage:
    """`create(name)`, `delete(name)`, `use(name)`, `last_run(name, path)` and `stop()` are the
    window's; `runtime()` names the runtime Create now uses; `busy()` is True while anything
    runs."""

    def __init__(self, create, delete, use, last_run, stop, runtime, busy):
        self.create_fn, self.delete_fn, self.use_fn = create, delete, use
        self.last_run_fn, self.runtime, self.busy = last_run, runtime, busy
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
        self.name.returnPressed.connect(self.create_clicked)
        head.addWidget(self.name, 1)
        self.create_btn = QPushButton("Create now")
        self.create_btn.clicked.connect(self.create_clicked)
        head.addWidget(self.create_btn)
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.clicked.connect(stop)
        self.stop_btn.hide()
        head.addWidget(self.stop_btn)
        bl.addLayout(head)
        self.new_note = label("", "muted")
        bl.addWidget(self.new_note)
        lay.addWidget(box)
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
            last = tlmod.latest(logs, name)
            if last is not None:
                actions.append(("last", "Last run", lambda n, p=last: self.last_run_fn(n, p)))
            actions.append(("delete", "Delete…", self.delete_fn))
            card = PrefixCard(name, path, state, actions)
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

    # --- actions ---------------------------------------------------------------------------
    def create_clicked(self) -> None:
        self.create_fn(self.name.text().strip())

    def set_running(self, on: bool, stoppable: bool = False) -> None:
        self.stop_btn.setVisible(on and stoppable)
        self.stop_btn.setEnabled(on and stoppable)
        self.refresh()
