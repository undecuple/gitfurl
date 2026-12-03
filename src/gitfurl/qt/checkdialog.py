"""The Library's Check files: a small dialog that re-reads the files the native route wrote
into a prefix and compares them with gitfurl's record (gitfurl.checkfiles), on a worker
thread so the window stays responsive. One to three plain lines lead, then a fixed-height
scroll box with the changed and missing paths (at most SHOWN of them; the counts are exact).
Read-only: nothing is run, created or deleted."""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QVBoxLayout

from gitfurl import checkfiles
from gitfurl.qt.access import name as a11y_name
from gitfurl.qt.common import label, mono_box
from gitfurl.qt.style import S

SHOWN = 500  # paths listed in the box
PROGRESS_S = 0.1  # how often the progress line is updated
WIDTH = 720
RUNNING = "Checking the files gitfurl wrote into {name}. Read-only; Stop ends it between files."


class _Worker(QThread):
    progress = Signal(int, int)
    ended = Signal(object)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            value = self.fn(self.progress.emit)
        except Exception as exc:  # noqa: BLE001 - shown in the dialog
            value = exc
        self.ended.emit(value)


def box_text(res: checkfiles.CheckResult, shown: int = SHOWN) -> str:
    """The scroll box's text: the paths first (capped at `shown`), then the records and notes."""
    lines = res.lines()
    paths = [ln for ln in lines if ln.startswith(("changed: ", "missing: "))]
    rest = [ln for ln in lines if not ln.startswith(("changed: ", "missing: "))]
    if len(paths) > shown:
        more = res.changed_count + res.missing_count - shown
        paths = paths[:shown] + [f"... and {more} more (gitfurl cli check lists them)"]
    return "\n".join(paths + rest)


class CheckDialog(QDialog):
    """`check(name, cancel=, on_progress=)` is checkfiles.check (tests give another)."""

    def __init__(self, parent, name: str, check=checkfiles.check):
        super().__init__(parent)
        self.name, self.check_fn = name, check
        self.check_result = None
        self.cancel = threading.Event()
        self.setWindowTitle(f"Check files: {name}")
        a11y_name(self, f"Check files: {name}")
        self.setModal(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(S["xl"], S["xl"], S["xl"], S["lg"])
        lay.setSpacing(S["md"])
        self.lead = label(RUNNING.format(name=name), "lead")
        self.lead.setMinimumHeight(self.lead.fontMetrics().lineSpacing() * 3)
        lay.addWidget(self.lead)
        self.box = a11y_name(mono_box(""), "Changed and missing files")
        lay.addWidget(self.box)
        row = QHBoxLayout()
        row.addStretch(1)
        self.stop_btn = a11y_name(QPushButton("Stop"), "Stop the check")
        self.stop_btn.setAutoDefault(False)
        self.stop_btn.clicked.connect(self.stop)
        row.addWidget(self.stop_btn)
        self.close_btn = QPushButton("Close")
        self.close_btn.setDefault(True)
        self.close_btn.clicked.connect(self.reject)
        row.addWidget(self.close_btn)
        lay.addLayout(row)
        self.setFixedWidth(WIDTH)
        self.setFixedHeight(lay.totalHeightForWidth(WIDTH) if lay.hasHeightForWidth()
                            else self.sizeHint().height())
        self.worker: _Worker | None = None

    def start(self) -> None:
        last = [0.0]
        # The worker's function must not hold the dialog (self): that would make a reference
        # cycle, and Python's cycle collector can then free the dialog's widgets on whichever
        # thread it runs, such as a worker thread, which crashes Qt.
        check_fn, name, cancel = self.check_fn, self.name, self.cancel

        def run(emit):
            def on_progress(done, total):
                now = time.monotonic()
                if now - last[0] >= PROGRESS_S or done == total:
                    last[0] = now
                    emit(done, total)
            return check_fn(name, cancel=cancel, on_progress=on_progress)

        self.worker = _Worker(run)
        self.worker.progress.connect(self.on_progress)
        self.worker.ended.connect(self.on_ended)
        self.worker.start()

    @property
    def running(self) -> bool:
        return self.worker is not None and self.check_result is None

    def on_progress(self, done: int, total: int) -> None:
        if self.check_result is None:
            self.box.setPlainText(f"{done} of {total} files checked")

    def on_ended(self, value) -> None:
        self.check_result = value
        if self.worker is not None:
            self.worker.fn = None  # nothing of the run stays reachable from the worker
        self.stop_btn.setEnabled(False)
        self.stop_btn.hide()
        if isinstance(value, Exception):
            self.lead.setText(f"The check ended with an error: {value}")
            self.box.setPlainText("")
            return
        if value.error:
            self.lead.setText(value.error)
            self.box.setPlainText("")
        elif value.empty and not value.stopped and value.status == 2:
            self.lead.setText(f"{checkfiles.EMPTY} There is nothing to check.")
            self.box.setPlainText("\n".join(value.lines()))
        elif value.stopped and not value.has_record:
            self.lead.setText(value.summary())
            self.box.setPlainText("")
        elif not value.has_record:
            self.lead.setText(f"{checkfiles.NO_RECORD}. Only files unpacked by gitfurl itself "
                              "can be checked.")
            self.box.setPlainText("\n".join(value.notes))
        else:
            problems = value.problems()
            if value.status == 0:
                extra = " Every file is as gitfurl wrote it."
            elif len(problems) == 1:
                extra = " " + problems[0]
            elif problems:
                extra = " The record itself is not whole; see below."
            else:
                extra = ""
            self.lead.setText(value.headline() + extra)
            self.box.setPlainText("\n".join([*(problems if len(problems) > 1 else []),
                                             box_text(value)]))
        if self.worker is not None:
            self.worker.wait()

    def stop(self) -> None:
        self.cancel.set()
        self.stop_btn.setEnabled(False)
        self.lead.setText(f"Stopping the check of {self.name}...")

    def reject(self) -> None:
        """Close: a check still running is stopped first (between files) and waited for."""
        if self.running:
            self.cancel.set()
            self.worker.wait()
        super().reject()
