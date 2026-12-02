"""The booklet window for the keyboard and screen readers: names for controls whose own text
is not a good name, empty names for decorative pictures, the first control of a page, and the
progress bar whose accessible value is its words ("Stage 2 of 3: Unpack the archives, 42 %"),
not only a number. The shortcut list itself is toolkit-free (planview.BOOKLET_SHORTCUTS)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible, QAccessibleValueChangeEvent
from PySide6.QtWidgets import QAccessibleWidget, QProgressBar, QWidget

_installed = False


def name(widget: QWidget, text: str, description: str | None = None) -> QWidget:
    """The name a screen reader says for `widget` (and, when given, its description)."""
    widget.setAccessibleName(text)
    if description is not None:
        widget.setAccessibleDescription(description)
    return widget


def decorative(widget: QWidget) -> QWidget:
    """A picture that only decorates: the words beside it say the same. An empty name, and it
    never takes the keyboard focus."""
    widget.setAccessibleName("")
    widget.setAccessibleDescription("")
    widget.setFocusPolicy(Qt.NoFocus)
    widget.setProperty("decorative", True)
    return widget


def with_key(text: str, key: str) -> str:
    """A tooltip that names the control's key: "Build it (Ctrl+Return)"."""
    return f"{text} ({key})"


def shown_in(widget: QWidget, root: QWidget) -> bool:
    """`widget` is shown with `root`: neither it nor a parent up to root was hidden. A widget
    just added to a shown layout counts (Qt shows it a moment later)."""
    w = widget
    while w is not None and w is not root:
        if w.isHidden() and (w.testAttribute(Qt.WA_WState_ExplicitShowHide)
                             or not w.parentWidget() or not w.parentWidget().layout()):
            return False
        w = w.parentWidget()
    return w is root


def focusable(widget: QWidget, root: QWidget) -> bool:
    return (shown_in(widget, root) and widget.isEnabled()
            and bool(widget.focusPolicy() & Qt.TabFocus))


def chain(root: QWidget, limit: int = 5000) -> list[QWidget]:
    """The controls in `root` in the order Tab visits them (the window's focus chain, from
    `root` round to it again)."""
    out: list[QWidget] = []
    w = root.nextInFocusChain()
    steps = 0
    while w is not None and w is not root and steps < limit:
        steps += 1
        if root.isAncestorOf(w) and focusable(w, root):
            out.append(w)
        w = w.nextInFocusChain()
    return out


def first_field(root: QWidget) -> QWidget | None:
    """The first control in `root` that Tab would reach."""
    found = chain(root)
    return found[0] if found else None


class ProgressBar(QProgressBar):
    """The footer's thin bar. Its accessible value is `words` (the stage line and the rate),
    so a screen reader says what is happening, not only a percentage."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.words = ""

    def set_words(self, text: str) -> None:
        if text == self.words:
            return
        self.words = text
        if QAccessible.isActive():
            QAccessible.updateAccessibility(QAccessibleValueChangeEvent(self, text))

    def value_text(self) -> str:
        return self.words or f"{self.value()} %"


class _ProgressAccessible(QAccessibleWidget):
    def __init__(self, bar: ProgressBar):
        super().__init__(bar, QAccessible.ProgressBar)

    def text(self, kind):
        if kind == QAccessible.Value:
            bar = self.widget()
            if isinstance(bar, ProgressBar):
                return bar.value_text()
        return super().text(kind)


def _factory(_key, obj):
    if isinstance(obj, ProgressBar):
        return _ProgressAccessible(obj)
    return None


def install() -> None:
    """Teach Qt's accessibility about ProgressBar (once per process)."""
    global _installed
    if not _installed:
        QAccessible.installFactory(_factory)
        _installed = True


def accessible_text(widget: QWidget, kind=None) -> str:
    """What a screen reader gets for `widget` (its Name by default)."""
    iface = QAccessible.queryAccessibleInterface(widget)
    if iface is None:
        return ""
    return iface.text(QAccessible.Name if kind is None else kind) or ""
