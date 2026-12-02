"""The support report dialog and the Wine-missing banner.

The report is the one `gitfurl cli report` prints for the same run (planview.support_report_view,
gitfurl.report): shown read-only first, in a fixed-height box; Copy and Save need a press, and
nothing is sent anywhere. The banner says Wine is missing, with the package manager's command as
a preview for your terminal; gitfurl runs none of it."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
)

from gitfurl import planview as core
from gitfurl.qt.access import name as a11y_name
from gitfurl.qt.common import BOX_LINES, label, mono_box, restyle
from gitfurl.qt.settings_page import short_home
from gitfurl.qt.style import S


def save_path(parent) -> str:
    path, _ = QFileDialog.getSaveFileName(parent, "Save the support report",
                                          "gitfurl-support-report.txt", "Text (*.txt)")
    return path


class SupportDialog(QDialog):
    """The notice in 1-3 lines, the report in a scroll box, then Copy, Save... and Close (the
    default). `ask_path(parent)` is the save dialog (tests replace it)."""

    def __init__(self, parent, source, names=(), wine_version=None, umu=None,
                 ask_path=save_path):
        super().__init__(parent)
        self.setWindowTitle("Support report")
        a11y_name(self, "Support report")
        self.setModal(True)
        self.ask_path = ask_path
        notice, self.text, self.shareable = core.support_report_view(source, names,
                                                                     wine_version, umu)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(S["xl"], S["xl"], S["xl"], S["lg"])
        lay.setSpacing(S["md"])
        self.lead = label(notice, "lead")
        restyle(self.lead, tone="warn" if self.shareable else "")
        lay.addWidget(self.lead)
        self.box = a11y_name(mono_box(self.text, BOX_LINES + 6), "The support report")
        lay.addWidget(self.box)
        self.status = label("", "muted")
        lay.addWidget(self.status)
        row = QHBoxLayout()
        row.addStretch(1)
        self.copy_btn = a11y_name(QPushButton("Copy"), "Copy the report")
        self.copy_btn.clicked.connect(self.copy)
        self.save_btn = a11y_name(QPushButton("Save…"), "Save the report to a file")
        self.save_btn.clicked.connect(self.save)
        for b in (self.copy_btn, self.save_btn):
            b.setAutoDefault(False)
            b.setVisible(self.shareable)
            row.addWidget(b)
        self.close_btn = QPushButton("Close")
        self.close_btn.setDefault(True)
        self.close_btn.clicked.connect(self.reject)
        row.addWidget(self.close_btn)
        lay.addLayout(row)
        self.setFixedWidth(820)
        self.setFixedHeight(self.sizeHint().height())
        self.close_btn.setFocus()

    def copy(self) -> None:
        QGuiApplication.clipboard().setText(self.text)
        self.status.setText("Copied to the clipboard. Nothing was sent anywhere.")

    def save(self) -> None:
        from gitfurl import report

        path = self.ask_path(self)
        if not path:
            return
        try:
            report.write_report(Path(path), self.text)
        except FileExistsError:
            self.status.setText("That file exists (or is a link); nothing was written. Choose a "
                              "new name.")
            return
        except OSError as exc:
            self.status.setText(f"The file could not be written ({exc.strerror or exc}).")
            return
        self.status.setText(f"Saved to {short_home(Path(path))} (readable only by you). Nothing "
                          "was sent anywhere.")


class WineBanner(QFrame):
    """Wine was not found: the classic window's words, the package preview, and Check again."""

    def __init__(self, check_again):
        super().__init__(objectName="banner")
        row = QHBoxLayout(self)
        row.setContentsMargins(S["md"], S["sm"], S["md"], S["sm"])
        col = QVBoxLayout()
        col.setSpacing(S["xs"])
        self.text = label(core.WINE_MISSING, "warn")
        col.addWidget(self.text)
        self.preview = label("", "muted")
        self.preview.hide()
        col.addWidget(self.preview)
        row.addLayout(col, 1)
        self.button = a11y_name(QPushButton("Check again"), "Look for Wine again")
        self.button.clicked.connect(check_again)
        row.addWidget(self.button)
        self.hide()

    def show_for(self, show: bool, preview: list[str]) -> None:
        self.preview.setText("\n".join(preview))
        self.preview.setVisible(bool(preview))
        self.setVisible(show)
