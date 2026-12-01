"""Step 4 of the booklet, Watch it build: the run as it goes.

The route's stages as numbered sub-steps (the current one highlighted, done ones ticked), the
Activity panel (gitfurl.activity, read once a second), the timeline (gitfurl.timeline) and the
run's own log, each in a fixed-height box that follows the newest line unless you scroll up.
Read only: the log is read through planview.read_log_tail (a private regular file, bounded).
"""
from __future__ import annotations

from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QPlainTextEdit, QVBoxLayout, QWidget

from gitfurl import activity
from gitfurl import planview as core
from gitfurl.qt.common import BOX_LINES, clear, label, mono_box, restyle
from gitfurl.qt.style import S

TL_EMPTY = ("No run in this window yet. When a run starts, each step shows here with the "
            "reason for it.")
LOG_WAIT = "Waiting for this run to open its log…"
LOG_NONE = "No log for this run. See the timeline for details."
LOG_NOTE = ("Local output may include your user name and paths. Scroll up to pause; turn "
            "Follow latest on again to catch up.")
BOX_SHORT = 6  # the activity, timeline and log boxes' height in lines


def follow_text(box: QPlainTextEdit, text: str, follow: bool = True) -> None:
    """Show `text`; keep following the end when the box was at its end (or `follow`)."""
    if box.toPlainText() == text:
        return
    bar = box.verticalScrollBar()
    at_end = bar.value() >= bar.maximum() - 2
    keep = bar.value()
    box.setPlainText(text)
    bar.setValue(bar.maximum() if (at_end and follow) else min(keep, bar.maximum()))


class RunView(QFrame):
    def __init__(self, header: QWidget):
        super().__init__(objectName="section")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(S["lg"], S["md"], S["lg"], S["lg"])
        lay.setSpacing(S["sm"])
        lay.addWidget(header)
        row = QHBoxLayout()
        row.setSpacing(S["xl"])
        steps = QVBoxLayout()
        steps.setSpacing(2)
        self.steps = QVBoxLayout()
        self.steps.setSpacing(2)
        steps.addLayout(self.steps)
        steps.addStretch(1)
        row.addLayout(steps, 0)
        right = QVBoxLayout()
        right.setSpacing(S["xs"])
        right.addWidget(label("What it is doing now", "settingname"))
        self.activity = mono_box(activity.panel_text(None), BOX_SHORT)
        self.activity.setObjectName("activity")
        right.addWidget(self.activity)
        row.addLayout(right, 1)
        lay.addLayout(row)
        lay.addWidget(label("Timeline: what each step did and why", "settingname"))
        self.timeline = QPlainTextEdit(objectName="steps")
        self.timeline.setReadOnly(True)
        self.timeline.ensurePolished()
        self.timeline.setFixedHeight(self.timeline.fontMetrics().lineSpacing() * BOX_SHORT + 14)
        self.timeline.setPlainText(TL_EMPTY)
        lay.addWidget(self.timeline)
        head = QHBoxLayout()
        head.addWidget(label("Run log", "settingname"))
        head.addStretch(1)
        self.follow = QCheckBox("Follow latest")
        self.follow.setChecked(True)
        self.follow.toggled.connect(lambda on: on and self.tick(self.source))
        head.addWidget(self.follow)
        lay.addLayout(head)
        self.log = mono_box("", BOX_LINES)
        lay.addWidget(self.log)
        lay.addWidget(label(LOG_NOTE, "muted"))
        self.source: dict | None = None
        self.stage_labels: list = []

    def begin(self, stages: list[str]) -> None:
        self.source = None
        self.activity.setPlainText("Waiting for the first look at the run…")
        self.timeline.setPlainText("")
        self.log.setPlainText(LOG_WAIT)
        self.follow.setChecked(True)
        self.set_stage(stages, 0, 0)
        self.show()

    def set_stage(self, stages: list[str], current: int | None, done: int) -> None:
        """The route's stages but the last ("Ready") as 4a, 4b ...: done ones ticked, the
        current one in bold with an arrow."""
        clear(self.steps)
        self.stage_labels = []
        for i, name in enumerate(stages[:-1] if len(stages) > 1 else stages):
            state = "done" if i < done else "current" if i == current else "todo"
            mark = "✓" if state == "done" else "▸" if state == "current" else " "
            lab = label(f"{mark} 4{chr(ord('a') + i)}  {name}", "runstage", wrap=False)
            restyle(lab, state=state)
            self.steps.addWidget(lab)
            self.stage_labels.append(lab)

    def current_stage(self) -> str:
        return next((lab.text() for lab in self.stage_labels
                     if lab.property("state") == "current"), "")

    def tick(self, run: dict | None) -> None:
        """Read the run's record once: the activity, the timeline and the log."""
        self.source = run
        if run is None:
            return
        source = run.get("activity")
        if source is not None:
            try:  # a snapshot reads counters only; it never waits for the run
                self.activity.setPlainText(source())
            except Exception:  # noqa: BLE001 - the panel must never stop the window
                self.activity.setPlainText("Activity is unavailable for this run.")
        tl = run.get("timeline")
        if tl is not None:
            follow_text(self.timeline, "\n".join(tl.lines()))
            if self.follow.isChecked():
                path = tl.log_path
                if path is None:
                    text = LOG_NONE if tl.ended else LOG_WAIT
                else:
                    try:
                        text = core.read_log_tail(path) or "Waiting for log output…"
                    except OSError as exc:
                        text = f"The log could not be read ({exc.strerror or exc})."
                follow_text(self.log, text)
