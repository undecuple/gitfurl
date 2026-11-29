"""Headless widget lifecycle tests; the integration driver uses actual Tk."""
from unittest.mock import Mock

from gitfurl.choices_panel import ChoicesPanel


def rebuild_case(*, focused=True, enabled=True):
    panel = ChoicesPanel.__new__(ChoicesPanel)
    key = ("t:quicklaunch", None)
    old, replacement = Mock(), Mock()
    replacement.cget.return_value = "normal" if enabled else "disabled"
    panel.controls = {key: old}
    panel.frame = Mock()
    panel.frame.focus_get.return_value = old if focused else Mock()
    panel.on_change = Mock()

    def build():
        panel.controls = {key: replacement}

    panel._build = build
    panel._rebuild()
    panel.on_change.assert_called_once()
    return replacement


def test_rebuilt_choice_keeps_focus():
    replacement = rebuild_case()
    replacement.focus_set.assert_called_once()


def test_rebuilt_choice_does_not_steal_focus_or_focus_a_disabled_control():
    rebuild_case(focused=False).focus_set.assert_not_called()
    rebuild_case(enabled=False).focus_set.assert_not_called()
