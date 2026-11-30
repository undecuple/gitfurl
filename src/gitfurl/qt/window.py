"""The booklet window (Qt Widgets): one page for one installer.

Needed box, stage strip, Check and Approve, one Install button, a collapsed Advanced
section, the approval with the full plan in a scroll box, a thin progress bar while running,
and What happened. Nothing runs before the approval; Stop stops only what gitfurl started.
"""
from __future__ import annotations

import shutil
import sys
import threading
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication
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
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from gitfurl import __version__, activity, route
from gitfurl import planview as core
from gitfurl import summary as whatmod
from gitfurl import timeline as tlmod
from gitfurl.prefixes import list_prefixes, prefixes_root
from gitfurl.qt import model
from gitfurl.qt.style import S, stylesheet
from gitfurl.runner import describe_result, logs_root

WIDE = 1100  # from this width, Check and Approve sit side by side
BOX_LINES = 9  # the height of every scroll box, in lines

NATIVE_STOP_LEAD = ("Stop ends the unpack between files. Files already written are kept and "
                    "nothing is deleted.")
WINE_STOP_LEAD = ("Stop ends Setup and the programs it started, and nothing else gitfurl did "
                  "not start. Nothing is deleted; partly installed files can remain.")
WINE_STOP_TEXT = ("Stop sends a polite stop to the installer gitfurl started and the programs "
                  "it started in its own group, waits 10 seconds, then forces whatever is "
                  "left. Then this prefix's Wine server is asked to exit (wineserver -k).\n\n"
                  "A program that moved itself out of the run's group, or (for Proton) the "
                  "runtime's own container, may keep running. The run is reported as "
                  "cancelled and the log is kept.")


def label(text="", name=None, wrap=True) -> QLabel:
    lab = QLabel(text)
    lab.setWordWrap(wrap)
    lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
    if name:
        lab.setObjectName(name)
    return lab


def mono_box(text: str, lines: int = BOX_LINES) -> QPlainTextEdit:
    """A read-only monospace box of a fixed height that scrolls its text."""
    box = QPlainTextEdit(text)
    box.setReadOnly(True)
    box.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
    box.setLineWrapMode(QPlainTextEdit.WidgetWidth)
    height = box.fontMetrics().lineSpacing() * lines + 12
    box.setFixedHeight(height)
    return box


def clear(layout) -> None:
    """Remove and delete every item of a layout now (hidden at once, deleted later)."""
    while layout.count():
        item = layout.takeAt(0)
        if item.widget() is not None:
            item.widget().hide()
            item.widget().deleteLater()


def restyle(widget, **props) -> None:
    for key, value in props.items():
        widget.setProperty(key, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class TextDialog(QDialog):
    """1-3 plain sentences, then (optionally) text in fixed-height scroll boxes, then the
    buttons. Cancel is the default; the dialog keeps a fixed, modest size."""

    def __init__(self, parent, title: str, lead: str, text: str = "", ok: str | None = None,
                 cancel: str = "Cancel", tabs=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(S["lg"], S["lg"], S["lg"], S["lg"])
        lay.setSpacing(S["md"])
        self.lead = label(lead)
        lay.addWidget(self.lead)
        self.boxes: dict[str, QPlainTextEdit] = {}
        if tabs:
            self.tabs = QTabWidget()
            for name, body in tabs:
                self.boxes[name] = mono_box(body, BOX_LINES + 6)
                self.tabs.addTab(self.boxes[name], name)
            lay.addWidget(self.tabs)
        elif text:
            self.boxes["plan"] = mono_box(text)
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
        width = 760 if tabs else 640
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
    def __init__(self, which=shutil.which):
        super().__init__()
        self.which = which
        self.create_prefix = route.native_prefix_create  # how a native run makes its prefix
        self.opts = model.Options()
        self.installer = ""
        self.title_override: str | None = None
        self.done_prefix: str | None = None  # the prefix of a finished run of this installer
        self.page = model.Booklet()
        self.run: dict | None = None
        self.last: dict | None = None  # the finished run: what, result text, log, timeline
        self.setWindowTitle("gitfurl")
        self._build()
        self.refresh()

    # --- building ------------------------------------------------------------------------
    def _build(self):
        root = QWidget()
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        side = QFrame(objectName="side")
        side.setFixedWidth(200)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(S["lg"], S["xl"], S["lg"], S["lg"])
        sl.addWidget(label("gitfurl", "wordmark"))
        sl.addWidget(label(f"v{__version__}", "version"))
        sl.addStretch(1)
        outer.addWidget(side)

        page = QWidget(objectName="page")
        pl = QVBoxLayout(page)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget(objectName="page")
        self.body = lay = QVBoxLayout(body)
        lay.setContentsMargins(S["xl"], S["xl"], S["xl"], S["lg"])
        lay.setSpacing(S["lg"])
        scroll.setWidget(body)
        pl.addWidget(scroll, 1)
        outer.addWidget(page, 1)
        self.setCentralWidget(root)

        top = QHBoxLayout()
        self.title = QLineEdit(objectName="title")
        self.title.setPlaceholderText("Choose the setup.exe of a game you own.")
        self.title.editingFinished.connect(self._title_edited)
        top.addWidget(self.title, 1)
        self.choose = QPushButton("Choose installer\u2026")
        self.choose.clicked.connect(self.choose_installer)
        top.addWidget(self.choose)
        lay.addLayout(top)

        self.needed = QFrame(objectName="needed")
        self.needed_grid = QGridLayout(self.needed)
        self.needed_grid.setContentsMargins(S["md"], S["sm"], S["md"], S["sm"])
        self.needed_grid.setHorizontalSpacing(S["md"])
        self.needed_grid.setVerticalSpacing(S["xs"])
        needed_row = QHBoxLayout()
        needed_row.addWidget(self.needed)
        needed_row.addStretch(1)
        lay.addLayout(needed_row)

        self.strip = QHBoxLayout()
        self.strip.setSpacing(S["md"])
        lay.addLayout(self.strip)

        self.sections = QBoxLayout(QBoxLayout.LeftToRight)
        self.sections.setSpacing(S["lg"])
        check = QFrame(objectName="section")
        cl = QVBoxLayout(check)
        cl.addWidget(label("Check", "heading"))
        self.how = label()
        cl.addWidget(self.how)
        self.checks = QVBoxLayout()
        cl.addLayout(self.checks)
        self.crc_box = QCheckBox("Read it anyway (for this installer only)")
        self.crc_lead = label("This archive's table of contents fails its checksum. If you "
                              "trust the source, gitfurl can read it anyway.", "warn")
        self.crc_box.toggled.connect(lambda on: self._set(accept_bad_index_crc=on))
        cl.addWidget(self.crc_lead)
        cl.addWidget(self.crc_box)
        cl.addStretch(1)
        approve = QFrame(objectName="section")
        al = QVBoxLayout(approve)
        al.addWidget(label("Approve", "heading"))
        self.summary = label()
        al.addWidget(self.summary)
        row = QHBoxLayout()
        self.install = QPushButton("Install", objectName="primary")
        self.install.clicked.connect(self.install_clicked)
        row.addWidget(self.install)
        self.reason = label("", "muted")
        row.addWidget(self.reason, 1)
        al.addLayout(row)
        self.adv_toggle = QPushButton("Advanced \u25b8", objectName="link")
        self.adv_toggle.clicked.connect(self.toggle_advanced)
        al.addWidget(self.adv_toggle)
        self.advanced = QScrollArea(objectName="advanced")
        self.advanced.setWidgetResizable(True)
        self.advanced.setFixedHeight(210)
        self.advanced.setWidget(self._advanced_rows())
        self.advanced.hide()
        al.addWidget(self.advanced)
        al.addStretch(1)
        self.sections.addWidget(check, 1)
        self.sections.addWidget(approve, 1)
        lay.addLayout(self.sections)

        self.what = QFrame(objectName="section")
        wl = QVBoxLayout(self.what)
        self.outcome = label("", "outcome")
        self.where = label()
        self.next = label()
        for w in (self.outcome, self.where, self.next):
            wl.addWidget(w)
        wrow = QHBoxLayout()
        self.open_btn = QPushButton("Open folder")
        self.open_btn.clicked.connect(self.open_folder)
        self.details_btn = QPushButton("Details")
        self.details_btn.clicked.connect(self.show_details)
        self.keep_btn = QPushButton("Try again and keep them")
        self.keep_btn.clicked.connect(self.retry_keeping)
        for b in (self.open_btn, self.details_btn, self.keep_btn):
            wrow.addWidget(b)
        wrow.addStretch(1)
        wl.addLayout(wrow)
        self.what.hide()
        lay.addWidget(self.what)
        lay.addStretch(1)

        self.footer = QFrame(objectName="footer")
        fl = QHBoxLayout(self.footer)
        fl.setContentsMargins(S["xl"], S["sm"], S["xl"], S["sm"])
        self.stage_line = label("", "muted", wrap=False)
        fl.addWidget(self.stage_line)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        fl.addWidget(self.bar, 1)
        self.stop = QPushButton("Stop")
        self.stop.clicked.connect(self.stop_clicked)
        fl.addWidget(self.stop)
        self.footer.hide()
        pl.addWidget(self.footer)

    def _row(self, lay, widget, note):
        lay.addWidget(widget)
        if note:
            n = label(note, "muted")
            n.setContentsMargins(26, 0, 0, S["xs"])
            lay.addWidget(n)

    def _switch(self, lay, text, note, key):
        box = QCheckBox(text)
        box.setChecked(getattr(self.opts, key))
        box.toggled.connect(lambda on: self._set(**{key: on}))
        self._row(lay, box, note)
        return box

    def _advanced_rows(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setSpacing(S["xs"])
        lay.addWidget(label("Install into an existing prefix"))
        self.prefix_pick = QComboBox()
        self.prefix_pick.currentIndexChanged.connect(self._prefix_picked)
        self._row(lay, self.prefix_pick, "")
        lay.addWidget(label("Destination (when gitfurl unpacks the files)"))
        self.dest = QLineEdit()
        self.dest.setPlaceholderText("C:\\Games\\<prefix>")
        self.dest.editingFinished.connect(lambda: self._set(destination=self.dest.text()))
        self._row(lay, self.dest, "A new folder on the prefix's drive C:.")
        self._switch(lay, "Limit memory", "Slows, then stops, a run that uses too much memory.",
                     "memory_limit")
        self._switch(lay, "Use the game's own Setup instead",
                     "Setup runs under Wine and does all of its own steps.", "setup_instead")
        lay.addWidget(label("Runtime for Setup"))
        group = QButtonGroup(inner)
        rt = QHBoxLayout()
        for key, text in (("wine", "Wine"), ("proton", "Proton")):
            radio = QRadioButton(text)
            radio.setChecked(self.opts.runtime == key)
            radio.toggled.connect(lambda on, k=key: on and self._runtime(k))
            group.addButton(radio)
            rt.addWidget(radio)
        rt.addStretch(1)
        lay.addLayout(rt)
        self.proton = QLineEdit()
        self.proton.setPlaceholderText("Proton folder (optional)")
        self.proton.editingFinished.connect(lambda: self._set(proton_path=self.proton.text()))
        self.proton.hide()
        lay.addWidget(self.proton)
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
        self.proton.setVisible(key == "proton")
        self._set(runtime=key)

    def _prefix_picked(self, _index):
        self._set(existing_prefix=self.prefix_pick.currentData() or "")

    def _title_edited(self):
        text = self.title.text().strip()
        if self.page.installer is not None and text and text != self.page.title:
            self.title_override = text
            self.refresh()

    def set_installer(self, path: str):
        """A new installer: its own name, and the CRC opt-ins back to off."""
        self.installer = path
        self.title_override = None
        self.opts.accept_bad_index_crc = self.opts.keep_bad_file_crc = False
        self.last = None
        self.done_prefix = None
        self.what.hide()
        self.refresh()

    def attach_disc(self, image: Path) -> str | None:
        """Hook for disc images (gitfurl.media on the disc-images branch): attach the picked
        image and return the setup program on it, or None when that is not possible."""
        return None

    def choose_installer(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose the installer", str(Path.home()),
            "Installers (*.exe *.EXE *.iso *.ISO);;All files (*)")
        if not path:
            return
        if path.lower().endswith(".iso"):
            setup = self.attach_disc(Path(path))
            if setup is None:
                self.notice("Disc images", "This window cannot open disc images yet. Choose "
                            "the setup program on the mounted disc instead.")
                return
            path = setup
        self.set_installer(path)

    def refresh(self):
        try:
            opts = self.opts
            if self.done_prefix:  # after a run: this page shows that run's prefix
                opts = replace(opts, existing_prefix=self.done_prefix)
            self.page = model.prepare(self.installer, opts, self.title_override, self.which)
            if self.done_prefix:
                self.page.problems, self.page.done = [], True
        except Exception as exc:  # noqa: BLE001 - shown; nothing runs
            self.page = model.Booklet(problems=[f"The plan could not be made: {exc}"])
        page = self.page
        if not self.title.hasFocus() or page.installer is None:
            self.title.setText(page.title)
        self._fill_needed(page)
        self._fill_strip(page.stages)
        self.how.setText(page.how)
        self.how.setVisible(bool(page.how))
        self._fill_checks(page)
        self.crc_lead.setVisible(page.crc_offer or self.opts.accept_bad_index_crc)
        self.crc_box.setVisible(page.crc_offer or self.opts.accept_bad_index_crc)
        self.summary.setText(page.summary)
        self.summary.setVisible(bool(page.summary))
        busy = self.run is not None
        self.install.setEnabled(page.ready and not busy)
        why = ("A run is in progress." if busy else
               "Done. Choose another installer for the next game." if page.done else
               "" if page.ready or page.installer is None else
               "Install is off until the checks pass.")
        self.reason.setText(why)
        self.choose.setEnabled(not busy)

    def _fill_needed(self, page):
        clear(self.needed_grid)
        rows = page.needed()
        self.needed.setVisible(bool(rows))
        if rows:
            self.needed_grid.addWidget(label("Needed", "muted"), 0, 0, 1, 2)
        for i, (count, what) in enumerate(rows, 1):
            self.needed_grid.addWidget(label(count, "muted", wrap=False), i, 0)
            self.needed_grid.addWidget(label(what, None, wrap=False), i, 1)

    def _fill_strip(self, stages, current: int | None = None):
        clear(self.strip)
        self.stage_numerals = []
        for i, name in enumerate(stages):
            if i:
                self.strip.addWidget(label("\u2192", "arrow", wrap=False))
            last = i == len(stages) - 1
            num = label("\u2713" if last else str(i + 1), "numeral", wrap=False)
            text = label(name, "stagename", wrap=False)
            for w in (num, text):
                restyle(w, current="true" if i == current else "false")
                self.strip.addWidget(w)
            self.stage_numerals.append(num)
        self.strip.addStretch(1)

    def _fill_checks(self, page):
        clear(self.checks)
        if page.installer is None and not page.problems:
            return
        for problem in page.problems:
            self.checks.addWidget(label("\u2717 " + problem, "fail"))
        if page.ready:
            self.checks.addWidget(label("\u2713 Ready to install.", "ok"))
        elif page.done:
            self.checks.addWidget(label("\u2713 Done: see What happened below.", "ok"))

    def toggle_advanced(self):
        show = self.advanced.isHidden()
        self.advanced.setVisible(show)
        self.adv_toggle.setText("Advanced \u25be" if show else "Advanced \u25b8")
        if show:
            self._fill_prefixes()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.sections.setDirection(QBoxLayout.LeftToRight if self.width() >= WIDE
                                   else QBoxLayout.TopToBottom)

    # --- dialogs ---------------------------------------------------------------------------
    def confirm(self, dialog: TextDialog) -> bool:
        """True only when the approve button was pressed (tests replace this)."""
        return dialog.exec() == QDialog.Accepted

    def notice(self, title: str, lead: str, text: str = ""):
        self.confirm(TextDialog(self, title, lead, text, cancel="Close"))

    # --- the run ---------------------------------------------------------------------------
    def install_clicked(self):
        if self.run is not None:
            return
        self.refresh()  # decide from the files as they are now
        page, opts = self.page, self.opts
        if not page.ready:
            return
        try:
            if page.route == "native":
                full = model.native_full_text(page, opts)
                wine = None
            else:
                now = datetime.now()
                wine = model.wine_plan(page, opts, now)
                full = wine[2]
        except (ValueError, OSError) as exc:
            self.notice("Cannot install", "The plan could not be made. Nothing was run.",
                        str(exc))
            return
        dialog = TextDialog(self, "Install this game?", page.summary, full, ok="Install")
        if not self.confirm(dialog):
            return
        if wine is None:
            self.start_native(page, opts)
        else:
            self.start_wine(page, opts, *wine[:2])

    def _timeline(self, page, prefix: Path, target=None):
        tl = tlmod.Timeline()
        tlmod.plan_entries(tl, page.det, page.choice, prefix, prefix.is_dir(), page.create,
                           target, self.opts.setup_entries)
        tlmod.approval_entry(tl, "window")
        return tl

    def _begin(self, kind, control, tl, fn):
        self.run = {"kind": kind, "control": control, "timeline": tl, "notes": [],
                    "stage": 0, "page": self.page, "stopping": False}
        self.what.hide()
        self.footer.show()
        self.stop.setEnabled(True)
        self.bar.setValue(0)
        self._show_stage(0)
        worker = Worker(fn)
        worker.sample.connect(self._sample)
        worker.ended.connect(self._ended)
        self.run["worker"] = worker
        self.refresh()
        worker.start()

    def start_native(self, page, opts):
        plan = page.native_plan
        xplan = plan.extract
        control = route.NativeControl()
        tl = self._timeline(page, xplan.prefix, xplan.target)
        record = activity.Activity()
        create = self.create_prefix

        def work(emit):
            return route.perform_native(
                plan, control, memory_limit=opts.memory_limit,
                on_progress=lambda d, t, e: emit(core.NativeSample(d, t, e)), on_note=emit,
                detailed_log=opts.detailed_log, timeline=tl, activity=record, create=create)

        self._begin("native", control, tl, work)

    def start_wine(self, page, opts, plan, staging):
        from gitfurl.namelinks import run_staged
        from gitfurl.runner import RunControl, RunOptions, run_tracked

        control = RunControl()
        tl = self._timeline(page, plan.prefix)
        tool = self.which("umu-run" if opts.runtime == "proton" else "wine")
        create = not plan.prefix.is_dir()

        def work(emit):
            options = RunOptions(on_progress=emit, progress_interval=3.0,
                                 detailed_log=opts.detailed_log, control=control, on_note=emit,
                                 stall_after_s=core.WINDOW_STALL_S, timeline=tl)
            return run_staged(staging, lambda: run_tracked(plan, tool, create, False,
                                                           options=options), on_line=emit)

        self._begin("wine", control, tl, work)

    def _show_stage(self, index: int):
        run = self.run
        stages = run["page"].stages
        index = min(index, len(stages) - 2)
        run["stage"] = index
        self._fill_strip(stages, index)
        what = "Stopping" if run["stopping"] else stages[index]
        self.stage_line.setText(f"Stage {index + 1} of {len(stages) - 1}: {what}")

    def _sample(self, smp):
        run = self.run
        if run is None:
            return
        if isinstance(smp, str):
            run["notes"].append(smp)
            return
        stages = run["page"].stages
        work = 1 if stages[0] == "Create the prefix" else 0
        if run["stage"] != work:
            self._show_stage(work)
        if isinstance(smp, core.NativeSample):
            self.bar.setValue(int(smp.percent))

    def stop_clicked(self):
        run = self.run
        if run is None or run["stopping"]:
            return
        native = run["kind"] == "native"
        dialog = TextDialog(self, "Stop the run?", NATIVE_STOP_LEAD if native else WINE_STOP_LEAD,
                            core.NATIVE_STOP_LINE if native else WINE_STOP_TEXT, ok="Stop",
                            cancel="Keep running")
        if not self.confirm(dialog) or self.run is not run:
            return
        run["stopping"] = True
        self.stop.setEnabled(False)
        self._show_stage(run["stage"])
        run["timeline"].add("note", "You pressed Stop", "you confirmed the Stop dialog; only "
                            "what gitfurl started is stopped")
        threading.Thread(target=run["control"].request_stop, daemon=True).start()

    def _ended(self, state, value):
        run, self.run = self.run, None
        run["worker"].wait()
        page, tl = run["page"], run["timeline"]
        log = None
        if state == "error":
            what = whatmod.WhatHappened(f"The run failed: {value}", next="see Details.",
                                        tone=whatmod.FAIL)
            result = str(value)
        elif run["kind"] == "native":
            xplan = page.native_plan.extract
            res = value.result
            what = whatmod.native(res.status if res else value.status,
                                  res.result if res else None, xplan.target, page.prefix,
                                  tl.entries(), core.window_words(value.message or ""))
            result, _tone = core.native_end_text(value, None, run["notes"])
            log = res.log_path if res else None
        else:
            prefix = prefixes_root() / page.prefix
            what = whatmod.wine(value, page.prefix, run["control"].cancelled, None,
                                prefix / "drive_c", None, tl.entries())
            facts = describe_result(value)
            result = (f"Installer exited with status {value.status}\n{facts or ''}\n"
                      f"Local log: {value.log_path}")
            log = value.log_path
        try:
            tl.save(logs_root(), page.prefix)
        except OSError:
            pass
        tl.end(*tlmod.end_words(what.outcome, what.where))
        self.last = {"what": what, "result": result, "log": log, "timeline": tl,
                     "crc": bool(state == "ok" and run["kind"] == "native" and value.result
                                 and value.result.result.crc_errors)}
        stopped = run["stopping"] or what.outcome.startswith("You stopped")
        self.done_prefix = (page.prefix if state == "ok" and not stopped
                            and what.tone != whatmod.FAIL else None)
        self.footer.hide()
        self._show_what()
        self.refresh()

    def _show_what(self):
        what = self.last["what"]
        self.outcome.setText(what.outcome)
        restyle(self.outcome, tone=what.tone)
        self.where.setText(what.where)
        self.where.setVisible(bool(what.where))
        self.next.setText(f"Next: {what.next}" if what.next else "")
        self.next.setVisible(bool(what.next))
        self.open_btn.setEnabled(what.folder is not None)
        self.keep_btn.setVisible(self.last["crc"])
        self.what.show()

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
                ("Run log", log)]

    def show_details(self):
        if self.last is None:
            return
        self.confirm(TextDialog(self, "What happened: details", self.last["what"].outcome,
                                cancel="Close", tabs=self.details_tabs()))

    def retry_keeping(self):
        self.opts.keep_bad_file_crc = True
        self.done_prefix = None  # a new run, into a new prefix
        self.refresh()
        self.install_clicked()


def load_fonts() -> None:
    """The bundled Open Sans (no download, nothing registered system-wide)."""
    folder = Path(__file__).resolve().parent.parent / "fonts"
    for name in ("OpenSans.ttf",):
        if (folder / name).is_file():
            QFontDatabase.addApplicationFont(str(folder / name))


def application() -> QApplication:
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("gitfurl")
    QGuiApplication.setDesktopFileName("gitfurl")
    load_fonts()
    app.setFont(QFont("Open Sans", 10))
    app.setStyleSheet(stylesheet())
    return app


def run() -> int:
    app = application()
    win = BookletWindow()
    win.resize(1440, 900)
    win.show()
    QTimer.singleShot(0, win.refresh)
    return app.exec()
