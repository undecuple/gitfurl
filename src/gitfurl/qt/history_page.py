"""The History page: past runs from gitfurl's log folder (gitfurl.runhistory), newest first.

Each run is a card: a small house showing how far it got, the game's prefix name, the date,
the route and one plain sentence. Selecting a card shows the timeline in plain words; "Show
the full log" opens the raw log in the fixed-height monospace box. Read only: nothing here
writes, moves or deletes a file."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gitfurl import planview as core
from gitfurl import runhistory
from gitfurl import timeline as tlmod
from gitfurl.qt import model
from gitfurl.qt.access import name as a11y_name
from gitfurl.qt.common import BOX_LINES, clear, label, mono_box, restyle, scroll_page
from gitfurl.qt.house import HouseView
from gitfurl.qt.settings_page import short_home
from gitfurl.qt.style import S

LEAD = "Every run gitfurl started, newest first. Pick one to see what it did."
EMPTY = "No runs yet. Runs you start from Build appear here."


def house_of(run: runhistory.PastRun) -> model.House:
    """How far the run got: built, stopped (plain, on its stage) or failed (red outline)."""
    if run.state == "built":
        return model.House(3, True, label="Built")
    return model.House(min(run.stage, 2), True, faint=run.state == "unfinished",
                       failed=run.state == "failed", label=run.state_words)


def full_log(run: runhistory.PastRun) -> str:
    """The run's own log (its last part, as the Details dialog shows it), else the timeline
    file itself."""
    try:
        if run.log is not None:
            return core.read_log_tail(run.log)
        return tlmod.read_text(run.path)
    except OSError as exc:
        return f"The log could not be read ({exc.strerror or exc})."


class RunCard(QPushButton):
    def __init__(self, run: runhistory.PastRun):
        super().__init__()
        self.setObjectName("runcard")
        self.run = run
        self.setCursor(Qt.PointingHandCursor)
        a11y_name(self, f"Run of {run.prefix}: {run.state_words}",
                  f"{run.date_words}, {run.route_words}. {run.outcome}")
        row = QHBoxLayout(self)
        row.setContentsMargins(S["md"], S["sm"], S["md"], S["sm"])
        row.setSpacing(S["md"])
        self.house = HouseView(84)
        self.house.show_house(house_of(run))
        row.addWidget(self.house, 0, Qt.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(2)
        top = QHBoxLayout()
        self.name = label(run.prefix, "cardname", wrap=False)
        top.addWidget(self.name)
        top.addStretch(1)
        self.state = label(run.state_words, "cardstate", wrap=False)
        restyle(self.state, state=run.state)
        top.addWidget(self.state)
        col.addLayout(top)
        self.meta = label(f"{run.date_words} · {run.route_words}", "muted")
        col.addWidget(self.meta)
        self.outcome = label(run.outcome, "cardoutcome")
        col.addWidget(self.outcome)
        row.addLayout(col, 1)
        for child in self.findChildren(QWidget):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setMinimumHeight(92)

    def sizeHint(self):  # noqa: N802 - Qt's name
        return self.layout().sizeHint()


class HistoryPage:
    def __init__(self, log_dir=None, open_folder=core.open_folder, support=None):
        """`support(path)` opens the support report for a run's timeline file."""
        self.log_dir = log_dir
        self.support = support
        self.open_folder_fn = open_folder
        self.runs: list[runhistory.PastRun] = []
        self.selected: runhistory.PastRun | None = None
        self.selected_card = None  # the card that opened it (the focus goes back to it)
        self.widget, lay = scroll_page("History", LEAD)
        self.lead = lay.itemAt(1).widget()
        self.games_note = label("", "warn")  # the games folder: a lost drive, old prefixes
        self.games_note.hide()
        lay.addWidget(self.games_note)

        self.list_box = QWidget()
        self.cards = QVBoxLayout(self.list_box)
        self.cards.setContentsMargins(0, 0, 0, 0)
        self.cards.setSpacing(S["sm"])
        lay.addWidget(self.list_box)
        self.empty = label(EMPTY, "lead")
        lay.addWidget(self.empty)
        self.where = label("", "muted")
        lay.addWidget(self.where)

        self.detail = QWidget()
        dl = QVBoxLayout(self.detail)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(S["md"])
        self.back = a11y_name(QPushButton("← All runs", objectName="link"), "Back to all runs")
        self.back.clicked.connect(self.show_list)
        dl.addWidget(self.back, 0, Qt.AlignLeft)
        head = QHBoxLayout()
        head.setSpacing(S["lg"])
        self.big_house = HouseView(120)
        head.addWidget(self.big_house, 0, Qt.AlignTop)
        info = QVBoxLayout()
        info.setSpacing(S["xs"])
        self.d_name = label("", "grouptitle")
        self.d_meta = label("", "muted")
        self.d_outcome = label("", "outcome")
        for w in (self.d_name, self.d_meta, self.d_outcome):
            info.addWidget(w)
        buttons = QHBoxLayout()
        self.open_btn = QPushButton("Open folder")
        self.open_btn.clicked.connect(self.open_folder)
        self.copy_btn = QPushButton("Copy log path")
        self.copy_btn.clicked.connect(self.copy_log_path)
        self.report_btn = QPushButton("Support report")
        self.report_btn.clicked.connect(self.support_report)
        self.report_btn.setVisible(support is not None)
        buttons.addWidget(self.open_btn)
        buttons.addWidget(self.copy_btn)
        buttons.addWidget(self.report_btn)
        self.d_status = label("", "muted")
        buttons.addWidget(self.d_status, 1)
        info.addLayout(buttons)
        info.addStretch(1)
        head.addLayout(info, 1)
        dl.addLayout(head)
        dl.addWidget(label("What it did, step by step", "settingname"))
        self.steps = QPlainTextEdit()
        self.steps.setObjectName("steps")
        self.steps.setReadOnly(True)
        a11y_name(self.steps, "What it did, step by step")
        self.steps.ensurePolished()
        self.steps.setFixedHeight(self.steps.fontMetrics().lineSpacing() * BOX_LINES + 14)
        dl.addWidget(self.steps)
        self.log_toggle = QPushButton("Show the full log ▸", objectName="link")
        self.log_toggle.setCheckable(True)
        a11y_name(self.log_toggle, "Full log", "Shown: no.")
        self.log_toggle.toggled.connect(self.show_log)
        dl.addWidget(self.log_toggle, 0, Qt.AlignLeft)
        self.log_box = a11y_name(mono_box(""), "Full log")
        self.log_box.hide()
        dl.addWidget(self.log_box)
        self.detail.hide()
        lay.addWidget(self.detail)
        lay.addStretch(1)

    # --- the list --------------------------------------------------------------------------
    def reload(self) -> None:
        """Read the log folder again (names, then each timeline, capped) and show the list."""
        from gitfurl.runner import logs_root

        note = core.games_folder_note(short_home)
        self.games_note.setText(note)
        self.games_note.setVisible(bool(note))
        log_dir = Path(self.log_dir) if self.log_dir is not None else logs_root()
        self.runs = runhistory.past_runs(log_dir)
        clear(self.cards)
        self.card_widgets: list[RunCard] = []
        for run in self.runs:
            card = RunCard(run)
            card.clicked.connect(lambda _c=False, r=run, c=card: self.select(r, c))
            self.cards.addWidget(card)
            self.card_widgets.append(card)
        self.empty.setVisible(not self.runs)
        self.where.setText(f"Read from {short_home(log_dir)}; at most "
                           f"{runhistory.MOST} runs are listed.")
        if self.selected is None:
            self.show_list()

    def show_list(self) -> None:
        """All runs again; the focus back to the card of the run that was open."""
        card = getattr(self, "selected_card", None) if self.selected is not None else None
        self.selected = self.selected_card = None
        self.detail.hide()
        self.log_toggle.setChecked(False)
        self.lead.show()
        self.list_box.setVisible(bool(self.runs))
        self.empty.setVisible(not self.runs)
        self.where.show()
        if card is not None and card in getattr(self, "card_widgets", []):
            card.setFocus(Qt.OtherFocusReason)
            self.widget.ensureWidgetVisible(card)

    # --- one run ---------------------------------------------------------------------------
    def select(self, run: runhistory.PastRun, card=None) -> None:
        """One run's page; the focus goes to "All runs" when a card was pressed."""
        self.selected = run
        self.selected_card = card
        self.lead.hide()
        self.list_box.hide()
        self.empty.hide()
        self.where.hide()
        self.big_house.show_house(house_of(run))
        self.d_name.setText(run.prefix)
        self.d_meta.setText(f"{run.date_words} · {run.route_words} · "
                            f"{run.state_words}")
        self.d_outcome.setText(run.outcome)
        restyle(self.d_outcome, tone={"built": "ok", "failed": "fail"}.get(run.state, "warn"))
        self.steps.setPlainText("\n".join(run.plain_rows()) or "The timeline has no rows.")
        self.log_toggle.setChecked(False)
        self.show_log(False)
        self.open_btn.setEnabled(run.folder is not None and run.folder.is_dir())
        self.d_status.setText("" if self.open_btn.isEnabled() else
                              "The game's folder is not there any more.")
        self.detail.show()
        if card is not None:
            self.back.setFocus(Qt.OtherFocusReason)

    def show_log(self, on: bool) -> None:
        if on and self.selected is not None:
            self.log_box.setPlainText(full_log(self.selected))
        self.log_box.setVisible(on)
        self.log_toggle.setText("Hide the full log ▾" if on else "Show the full log ▸")
        self.log_toggle.setAccessibleDescription(f"Shown: {'yes' if on else 'no'}.")

    def open_folder(self) -> None:
        run = self.selected
        if run is None or run.folder is None:
            return
        problem = self.open_folder_fn(run.folder)
        self.d_status.setText(problem or "")

    def support_report(self) -> None:
        if self.selected is not None and self.support is not None:
            self.support(self.selected.path)

    def copy_log_path(self) -> None:
        if self.selected is None:
            return
        QGuiApplication.clipboard().setText(str(self.selected.log_path()))
        self.d_status.setText("Log path copied.")
