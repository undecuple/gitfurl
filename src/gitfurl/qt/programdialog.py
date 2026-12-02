"""The Library's "Program…": choose the program to start for a prefix, and copy its start
command (gitfurl.prefixrecord). One to three plain lines lead (the runtime, the choice), then
a fixed-height list of the .exe files under the prefix's drive_c (names only; links skipped;
nothing is read), with one line under it when gitfurl stopped looking before the end. A
suggestion may be named, but nothing is selected for the user: Save choice works only after
the user picks a row. Copy start command puts the command line on the clipboard; nothing is
started. Wine prefixes only; Copy is off when the runtime is not known (never guessed), when
the record is not usable, or when the wine path is not there or not executable. The list is
made on the GUI thread, capped at prefixrecord.MAX_SECONDS."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
)

from gitfurl import prefixrecord as pr
from gitfurl.prefixes import prefix_path
from gitfurl.qt.access import name as a11y_name
from gitfurl.qt.common import label
from gitfurl.qt.style import S

WIDTH = 720
LIST_ROWS = 12
PICK = "Pick the program to start from the list, then Save choice. Nothing is started."
PROTON = f"Choosing a program is {pr.PROTON_NOT_YET}."
NONE_FOUND = "No .exe files were found under this prefix's drive_c (outside drive_c/windows)."
MORE = ("Only the first {n} .exe files gitfurl found are listed (it stops looking after "
        "{limit} files, {entries:,} folder entries or {seconds:g} seconds); the suggestion is "
        "from these only.")
NO_RUNTIME = (f"{pr.NOT_RECORDED} (prefixes made before gitfurl kept this record), and "
              "gitfurl's logs do not name it: you can choose a program, but no start command "
              "is given")
COPIED = "Copied. Nothing was started; the command runs only if you paste it into a terminal."


class ProgramDialog(QDialog):
    """`clipboard()` returns the object whose setText takes the command (tests give another);
    `listing` is passed to prefixrecord.list_programs (tests: a low limit)."""

    def __init__(self, parent, name: str, clipboard=None, listing=None):
        super().__init__(parent)
        self.name = name
        self.clipboard = clipboard or QApplication.clipboard
        self.setWindowTitle(f"Program: {name}")
        a11y_name(self, f"Program: {name}")
        self.setModal(True)
        record = pr.load(name)
        # the runtime, and why a start command cannot use it (not usable, not there)
        self.runtime_known, self.runtime_problem = pr.usable_runtime(name)
        self.proton = self.runtime_known is not None and self.runtime_known.kind == "proton"
        lay = QVBoxLayout(self)
        lay.setContentsMargins(S["xl"], S["xl"], S["xl"], S["lg"])
        lay.setSpacing(S["md"])
        if self.runtime_problem:
            line = self.runtime_problem
        else:
            line = self.runtime_known.line() if self.runtime_known else NO_RUNTIME
        self.runtime = label(line, "muted")
        lay.addWidget(self.runtime)
        self.lead = label("", "lead")
        lay.addWidget(self.lead)
        self.list = a11y_name(QListWidget(), "Programs under drive_c")
        self.list.setSelectionMode(QListWidget.SingleSelection)
        self.list.setFixedHeight(self.list.fontMetrics().lineSpacing() * LIST_ROWS + 8)
        lay.addWidget(self.list)
        self.more = label("", "muted")  # gitfurl stopped looking before the end
        self.more.hide()
        lay.addWidget(self.more)
        self.status = label("", "muted")
        lay.addWidget(self.status)
        row = QHBoxLayout()
        row.addStretch(1)
        self.save_btn = QPushButton("Save choice")
        self.save_btn.setAutoDefault(False)
        self.save_btn.clicked.connect(self.save)
        row.addWidget(self.save_btn)
        self.copy_btn = QPushButton("Copy start command")
        self.copy_btn.setAutoDefault(False)
        self.copy_btn.clicked.connect(self.copy)
        row.addWidget(self.copy_btn)
        self.close_btn = QPushButton("Close")
        self.close_btn.setDefault(True)
        self.close_btn.clicked.connect(self.reject)
        row.addWidget(self.close_btn)
        lay.addLayout(row)
        self.programs: list[tuple[str, int]] = []
        self.suggestion: str | None = None
        self.chosen = record.program
        if self.proton:
            self.list.hide()
            self.lead.setText(PROTON)
        else:
            listing = {"limit": pr.MAX_LISTED, "max_entries": pr.MAX_ENTRIES,
                       "max_seconds": pr.MAX_SECONDS, **(listing or {})}
            self.programs = pr.list_programs(prefix_path(name), **listing)
            if self.programs.truncated:
                self.more.setText(MORE.format(n=len(self.programs), limit=listing["limit"],
                                              entries=listing["max_entries"],
                                              seconds=listing["max_seconds"]))
                self.more.show()
            self.suggestion = pr.guess(self.programs)
            for rel, size in self.programs:
                text = f"{pr.windows_path(rel)}  ({size / 1e6:.1f} MB)"
                if rel == self.suggestion:
                    text += "  [suggestion]"
                item = QListWidgetItem(text)
                item.setData(Qt.UserRole, rel)
                self.list.addItem(item)
            self.list.setCurrentRow(-1)
            self.list.clearSelection()
            self.list.itemSelectionChanged.connect(self.update_buttons)
        self.show_choice()
        self.update_buttons()
        self.setFixedWidth(WIDTH)

    def selected(self) -> str | None:
        items = self.list.selectedItems()
        return items[0].data(Qt.UserRole) if items else None

    def show_choice(self) -> None:
        if self.proton:
            return
        lines = [f"Chosen: {self.chosen.windows()}" if self.chosen
                 else f"{pr.NO_PROGRAM.capitalize()}."]
        if not self.programs:
            lines.append(NONE_FOUND)
        else:
            if self.suggestion:
                lines.append(f"Suggestion (a guess from names and sizes, not chosen): "
                             f"{pr.windows_path(self.suggestion)}")
            lines.append(PICK)
        self.lead.setText("\n".join(lines))

    def update_buttons(self) -> None:
        self.save_btn.setEnabled(not self.proton and self.selected() is not None)
        self.copy_btn.setEnabled(not self.proton and self.chosen is not None
                                 and self.runtime_known is not None
                                 and not self.runtime_problem)

    def save(self) -> None:
        rel = self.selected()
        if rel is None:
            return
        try:
            self.chosen = pr.choose_program(self.name, rel)
        except (pr.RecordRefused, OSError) as exc:
            self.status.setText(f"Not saved: {exc}")
            return
        self.status.setText("Saved. Nothing was started.")
        self.show_choice()
        self.update_buttons()

    def copy(self) -> str | None:
        try:
            cmd = pr.start_command(self.name)
        except pr.RecordRefused as exc:
            self.status.setText(f"Nothing copied: {exc}")
            return None
        text = cmd.text()
        self.clipboard().setText(text)
        self.status.setText(" ".join([COPIED, *cmd.notes]))
        return text
