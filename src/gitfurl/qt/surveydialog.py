"""The Library's "Survey a folder…": which installers in a folder gitfurl can unpack itself,
which need Setup, and why (gitfurl.survey: the dry run's own planning only).

A fixed-size dialog: one to three plain lines lead (the summary, then the progress "12 of
40"), the rows in a fixed-height table that scrolls, then the totals. The survey runs on a
worker thread; Stop ends only that work (between installers, or while one is planned). Without
"Include disc images" nothing but file reads happens; with it, the window's approval (the
plan from survey.images_plan) comes first, and each disc image is attached read-only and
detached right after, also on Stop or an error. "Use" on a row puts that installer on the
Build page (the window's own choice of an installer; nothing is run). Nothing is saved, except
with "Save as text…" to a new file you pick (mode 0600)."""
from __future__ import annotations

import threading

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from gitfurl import survey
from gitfurl.qt.access import name as a11y_name
from gitfurl.qt.common import label
from gitfurl.qt.style import S

WIDTH = 960
TABLE_ROWS = 12  # rows the table shows before it scrolls
COLUMNS = ("Result", "Kind", "Archives", "To write", "Memory", "Installer", "Why", "")
RUNNING = ("Surveying {folder}: a dry run of each installer, read-only. Nothing is installed, "
           "unpacked or run.")
STOPPING = "Stopping the survey…"
IMAGES_TEXT = "Include disc images (attached read-only after you approve)"
SAVE_TITLE = "Save the survey as text"


class _Worker(QThread):
    progress = Signal(int, int)
    row = Signal(object)
    waiting = Signal(str)
    ended = Signal(object)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.value = None

    def run(self):
        try:
            self.value = self.fn(self.progress.emit, self.row.emit, self.waiting.emit)
        except Exception as exc:  # noqa: BLE001 - shown in the dialog
            self.value = exc
        self.ended.emit(self.value)


def _cell(text: str, right: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)  # plain text: never rich text
    item.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
    if right:
        item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
    return item


class SurveyDialog(QDialog):
    """`use(path)` puts an installer on the Build page; `approve(lead, text)` asks before
    disc images are attached (True only when approved); `pick_save()` returns the path to
    save to, or "" (tests give stand-ins). `run` and `find` are survey.run and survey.find."""

    def __init__(self, parent, folder, use=None, approve=None, pick_save=None,
                 run=survey.run, find=survey.find, time_limit: float = survey.TIME_LIMIT_S):
        super().__init__(parent)
        self.folder = str(folder)
        self.use_fn, self.approve_fn = use, approve
        self.pick_save = pick_save or self._pick_save
        self.run_fn, self.find_fn, self.time_limit = run, find, time_limit
        self.result_value = None  # the Survey, or the exception, once a survey ended
        self.cancel = threading.Event()
        self.worker: _Worker | None = None
        self.rows: list[survey.Row] = []
        # a disc image left attached while its planning still runs (survey.LateDetach):
        # looked at twice a second until it is detached, then the totals say so
        self.late_timer = QTimer(self)
        self.late_timer.setInterval(500)
        self.late_timer.timeout.connect(self.check_late)
        self.setWindowTitle("Survey a folder")
        self.setModal(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(S["xl"], S["xl"], S["xl"], S["lg"])
        lay.setSpacing(S["md"])
        self.lead = label("", "lead")
        self.lead.setMinimumHeight(self.lead.fontMetrics().lineSpacing() * 3)
        lay.addWidget(self.lead)
        self.progress = label("", "muted", wrap=False)
        lay.addWidget(self.progress)
        self.table = a11y_name(QTableWidget(0, len(COLUMNS)), "Survey results")
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setWordWrap(False)
        head = self.table.horizontalHeader()
        for i in range(len(COLUMNS)):
            head.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        head.setSectionResizeMode(COLUMNS.index("Why"), QHeaderView.Stretch)
        row_h = self.table.verticalHeader().defaultSectionSize()
        self.table.setFixedHeight(row_h * TABLE_ROWS + head.sizeHint().height() + 4)
        lay.addWidget(self.table)
        self.totals = label("", "muted")
        self.totals.setMinimumHeight(self.totals.fontMetrics().lineSpacing() * 3)
        lay.addWidget(self.totals)
        again = QHBoxLayout()
        again.addWidget(label("Depth", "muted", wrap=False))
        self.depth_box = a11y_name(QSpinBox(), "Survey depth")
        self.depth_box.setRange(0, survey.DEPTH_MAX)
        self.depth_box.setValue(survey.DEPTH_DEFAULT)
        self.depth_box.setToolTip("Folder levels below the chosen folder that are looked in")
        again.addWidget(self.depth_box)
        self.images_box = a11y_name(QCheckBox(IMAGES_TEXT), "Include disc images")
        again.addWidget(self.images_box)
        again.addStretch(1)
        self.again_btn = a11y_name(QPushButton("Survey again"), "Survey again")
        self.again_btn.setAutoDefault(False)
        self.again_btn.clicked.connect(self.again_clicked)
        again.addWidget(self.again_btn)
        lay.addLayout(again)
        row = QHBoxLayout()
        self.save_btn = a11y_name(QPushButton("Save as text…"), "Save survey as text")
        self.save_btn.setAutoDefault(False)
        self.save_btn.clicked.connect(self.save_clicked)
        row.addWidget(self.save_btn)
        row.addStretch(1)
        self.stop_btn = a11y_name(QPushButton("Stop"), "Stop the survey")
        self.stop_btn.setAutoDefault(False)
        self.stop_btn.clicked.connect(self.stop)
        row.addWidget(self.stop_btn)
        self.close_btn = a11y_name(QPushButton("Close"), "Close the survey")
        self.close_btn.setDefault(True)
        self.close_btn.clicked.connect(self.reject)
        row.addWidget(self.close_btn)
        lay.addLayout(row)
        self.setFixedWidth(WIDTH)
        self.setFixedHeight(lay.totalHeightForWidth(WIDTH) if lay.hasHeightForWidth()
                            else self.sizeHint().height())
        self._idle()

    # --- the survey --------------------------------------------------------------------------
    @property
    def running(self) -> bool:
        return self.worker is not None and self.result_value is None

    def start(self, depth: int = survey.DEPTH_DEFAULT, images: bool = False) -> bool:
        """Start a survey; with images, only after the approval. False when nothing started."""
        if self.running or self.late_timer.isActive():
            return False
        found = None
        if images:
            try:
                found = self.find_fn(self.folder, depth)
            except survey.SurveyError as exc:
                self._show_error(exc)
                return False
            if found.images:
                lead, lines = survey.images_plan(found)
                if self.approve_fn is None or not self.approve_fn(lead, "\n".join(lines)):
                    self.lead.setText("Not approved: no disc image was attached. Nothing was "
                                      "run.")
                    return False
        self.cancel = threading.Event()
        self.result_value = None
        self.rows = []
        self.table.setRowCount(0)
        self.totals.setText("")
        self.lead.setText(RUNNING.format(folder=survey.escaped(self.folder)))
        self.progress.setText("Looking for installers…")
        # The worker's function must not hold the dialog (self): that would make a reference
        # cycle, and Python's cycle collector can then free the dialog's widgets on whichever
        # thread it runs, such as this survey's worker thread, which crashes Qt.
        cancel, limit, run_fn, folder = self.cancel, self.time_limit, self.run_fn, self.folder

        def work(progress, row, waiting):
            return run_fn(folder, depth=depth, images=images, found=found,
                          cancel=cancel, on_progress=progress, on_row=row,
                          on_wait=lambda note: waiting(survey.escaped(note)), time_limit=limit)

        self.worker = _Worker(work)
        self.worker.progress.connect(self.on_progress)
        self.worker.row.connect(self.add_row)
        self.worker.waiting.connect(self.totals.setText)
        self.worker.ended.connect(self.on_ended)
        self.stop_btn.show()
        self.stop_btn.setEnabled(True)
        self.again_btn.setEnabled(False)
        self.save_btn.setEnabled(False)
        self.worker.start()
        return True

    def on_progress(self, done: int, total: int) -> None:
        if self.result_value is None:
            self.progress.setText(f"{done} of {total}")

    def add_row(self, r: survey.Row) -> None:
        i = self.table.rowCount()
        self.table.insertRow(i)
        self.rows.append(r)
        cells = (survey.RESULT_WORDS.get(r.result, r.result),
                 survey.KIND_WORDS.get(r.kind, r.kind),
                 "-" if r.archives is None else str(r.archives),
                 r.write_size_text(), survey.size_text(r.memory), survey.escaped(r.path),
                 survey.escaped(r.detail()))
        for col, value in enumerate(cells):
            self.table.setItem(i, col, _cell(value, right=col in (2, 3, 4)))
        btn = a11y_name(QPushButton("Use"), f"Use {survey.escaped(r.path)}")
        btn.setAutoDefault(False)
        btn.setToolTip("Use this installer: put it on the Build page. Nothing is run.")
        btn.setEnabled(r.result != survey.ERROR and self.use_fn is not None)
        btn.clicked.connect(lambda _c=False, row=r: self.use(row))
        self.table.setCellWidget(i, len(COLUMNS) - 1, btn)

    def on_ended(self, value) -> None:
        self.result_value = value
        if self.worker is not None:
            self.worker.fn = None  # nothing of the run stays reachable from the worker
        self._idle()
        if isinstance(value, Exception):
            self._show_error(value)
        else:
            self._show_result(value)
            self.progress.setText(f"{value.done} of {value.total}")
            self.save_btn.setEnabled(True)
            if value.pending:
                self.late_timer.start()
                self.again_btn.setEnabled(False)
        if self.worker is not None:
            self.worker.wait()

    def check_late(self) -> None:
        value = self.result_value
        if not isinstance(value, survey.Survey) or any(not d.done for d in value.pending):
            return
        self.late_timer.stop()
        self._show_result(value)
        self.again_btn.setEnabled(True)

    def _show_result(self, value: survey.Survey) -> None:
        self.lead.setText("\n".join(survey.summary_lines(value)))
        notes = [f"Note: {survey.escaped(n)}" for n in value.report_notes()]
        self.totals.setText("\n".join(survey.totals_lines(value) + notes))

    def _show_error(self, exc) -> None:
        if isinstance(exc, survey.SurveyError):
            self.lead.setText(f"The folder could not be surveyed: {exc}. Nothing was read.")
        else:
            self.lead.setText("The survey ended with an error; nothing was installed, "
                              "unpacked or run.")
        self.progress.setText("")

    def _idle(self) -> None:
        self.stop_btn.setEnabled(False)
        self.stop_btn.hide()
        self.again_btn.setEnabled(True)

    def stop(self) -> None:
        """Stop: ends only this survey (a disc image attached is detached by the survey)."""
        self.cancel.set()
        self.stop_btn.setEnabled(False)
        self.lead.setText(STOPPING)

    def again_clicked(self) -> None:
        self.start(self.depth_box.value(), self.images_box.isChecked())

    def use(self, r: survey.Row) -> None:
        """"Use": the survey is stopped first (and waited for), then the installer goes to the
        Build page; nothing is run."""
        if self.use_fn is None:
            return
        self._stop_and_wait()
        self.accept()
        self.use_fn(str(r.source))

    # --- saving ------------------------------------------------------------------------------
    def _pick_save(self) -> str:
        path, _ = QFileDialog.getSaveFileName(self, SAVE_TITLE, "survey.txt",
                                              "Text files (*.txt);;All files (*)",
                                              options=QFileDialog.DontConfirmOverwrite)
        return path

    def save_clicked(self) -> None:
        if not isinstance(self.result_value, survey.Survey):
            return
        path = self.pick_save()
        if not path:
            return
        problem = survey.save_text(path, self.result_value)
        self.progress.setText(f"Not saved: {problem}" if problem else
                              "Saved as text (only you can read the file).")

    # --- closing -----------------------------------------------------------------------------
    def _stop_and_wait(self) -> None:
        if self.worker is None:
            return
        self.cancel.set()
        self.worker.wait()
        if isinstance(self.worker.value, survey.Survey):
            self.worker.value.wait_pending()

    def reject(self) -> None:
        """Close: a survey still running is stopped first and waited for."""
        self._stop_and_wait()
        super().reject()
