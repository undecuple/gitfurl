"""Setup's own message boxes in the Qt window: a small dialog with the box's text and its
buttons, the same as the classic window's (gui.prompt_dialog).

The run's on_prompt hook is planview.PromptBridge: on the watcher's helper thread it hands a
planview.PromptRequest to this window's thread (a Qt signal) and waits. The dialog calls
`on_answer` once: with the button pressed, or None when it is closed or the box went away
(answered in Setup's own window, or the run ended). Nothing is answered on its own.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QHBoxLayout, QPushButton, QVBoxLayout

from gitfurl import planview as core
from gitfurl.qt.common import label
from gitfurl.qt.style import S

WIDTH = 460


class SetupAsksDialog(QDialog):
    """"Setup asks:", the box's text, what answering does, and one button per answer. Not
    modal: the window stays usable (Stop included). The answer buttons take no keyboard focus
    and none is the default, so only a click answers: a Space or Enter typed for another
    window when the dialog opens does nothing. Escape or closing the dialog sends nothing.
    Every text is plain (common.label), so Setup's message cannot render as rich text.
    `buttons` maps each answer to its button (for tests)."""

    def __init__(self, parent, prompt, on_answer, check_ms: int = 300):
        super().__init__(parent)
        self.prompt, self.on_answer = prompt, on_answer
        self.answered = False
        self.setWindowTitle("Setup asks")
        self.setAccessibleName("Setup asks")
        self.setAccessibleDescription(prompt.text or "")
        self.setModal(False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(S["xl"], S["lg"], S["xl"], S["lg"])
        lay.setSpacing(S["sm"])
        lay.addWidget(label("Setup asks:", "settingname"))
        self.text = label(prompt.text or "(Setup's log gives no text)", "lead")
        lay.addWidget(self.text)
        lay.addWidget(label(core.PROMPT_SENT_NOTE, "muted"))
        row = QHBoxLayout()
        row.setSpacing(S["sm"])
        self.buttons: dict[str, QPushButton] = {}
        for i, answer in enumerate(prompt.buttons):
            b = QPushButton(answer)
            if i == 0:
                b.setObjectName("primary")
            b.setAutoDefault(False)
            b.setDefault(False)
            b.setFocusPolicy(Qt.NoFocus)  # only a click answers Setup
            b.clicked.connect(lambda _c=False, a=answer: self.finish(a))
            row.addWidget(b)
            self.buttons[answer] = b
        if not prompt.buttons:
            row.addWidget(label(f"gitfurl cannot press this box's buttons ({prompt.kind}); "
                                "answer it in Setup's own window.", "warn"), 1)
        row.addStretch(1)
        lay.addLayout(row)
        self.setFixedWidth(WIDTH)
        self.setFixedHeight(lay.totalHeightForWidth(WIDTH) if lay.hasHeightForWidth()
                            else self.sizeHint().height())
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check)
        self.timer.start(check_ms)

    def finish(self, answer) -> None:
        """Send `answer` (None: nothing) once, then close."""
        if self.answered:
            return
        self.answered = True
        self.timer.stop()
        self.on_answer(answer)
        self.close()

    def check(self) -> None:
        if self.prompt.gone.is_set():
            self.finish(None)

    def reject(self):  # Escape
        self.finish(None)
        super().reject()

    def closeEvent(self, event):  # noqa: N802 - Qt's name
        self.finish(None)
        super().closeEvent(event)
