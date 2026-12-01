"""Telling you that a run ended while the booklet window was not the active window.

Qt only: QSystemTrayIcon.showMessage when the desktop has a system tray, otherwise
QApplication.alert (the taskbar entry asks for attention). No D-Bus code of gitfurl's own, no
helper program and no new dependency. Taskbar progress is not shown: Qt 6 has no portable API
for it (QWinTaskbarProgress went with Qt 5's WinExtras; the Linux launchers' progress needs
D-Bus).

One line, with no paths: "gitfurl: PREFIX finished" (or "stopped" or "failed") and the first
sentence of What happened's headline. Called only from the end of a real run: a plan you
looked at or did not approve never reaches it. Settings > Window > "Tell me when a run ends"
(viewprefs.notify_end, on by default) turns it off.
"""
from __future__ import annotations

import re

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QWidget

from gitfurl import viewprefs

SHOW_MS = 10000  # how long the message (and the tray icon that carries it) stays
_SENTENCE_END = re.compile(r"(?<=[.!?])\s")
_PATHLIKE = re.compile(r"[/\\~]")


def end_line(prefix: str, verdict: str, outcome: str) -> str:
    """"gitfurl: PREFIX VERDICT." and the headline's first sentence, left out when it looks
    like it names a path (a slash, a backslash or a ~)."""
    first = _SENTENCE_END.split((outcome or "").strip(), maxsplit=1)[0].strip()
    head = f"gitfurl: {prefix} {verdict}"
    if not first or _PATHLIKE.search(first):
        return f"{head}."
    return f"{head}. {first}"


def window_active(window: QWidget) -> bool:
    """True when `window`, or a dialog that belongs to it, is the active window."""
    if window.isMinimized():
        return False
    w = QApplication.activeWindow()
    while w is not None:
        if w is window:
            return True
        w = w.parentWidget()
    return False


class EndNotifier:
    """The tray icon is made on the first message, shown only while its message is, and
    clicking the message brings the window back."""

    def __init__(self, window: QWidget, icon):
        self.window = window
        self.icon = icon
        self.tray = None
        self.timer = QTimer(window)
        self.timer.setSingleShot(True)
        self.timer.setInterval(SHOW_MS)
        self.timer.timeout.connect(self._hide)

    def tell(self, text: str) -> str | None:
        """Tell you `text` unless the switch is off or the window is active. Returns how:
        "tray", "alert", or None when nothing was shown."""
        if not viewprefs.load().notify_end or window_active(self.window):
            return None
        if QSystemTrayIcon.isSystemTrayAvailable():
            if self.tray is None:
                self.tray = QSystemTrayIcon(self.icon, self.window)
                self.tray.setToolTip("gitfurl")
                self.tray.messageClicked.connect(self._bring_back)
            self.tray.show()
            self.tray.showMessage("gitfurl", text, QSystemTrayIcon.MessageIcon.Information,
                                  SHOW_MS)
            self.timer.start()
            return "tray"
        QApplication.alert(self.window, 0)
        return "alert"

    def _hide(self) -> None:
        if self.tray is not None:
            self.tray.hide()

    def _bring_back(self) -> None:
        w = self.window
        if w.isMinimized():
            w.showNormal()
        w.raise_()
        w.activateWindow()
