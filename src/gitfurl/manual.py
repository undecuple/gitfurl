"""Presentation-only instruction pages over the existing installer widgets."""
from __future__ import annotations

STEPS = (
    ("Choose your installer", "Choose a Windows installer you already have."),
    ("Prepare your build space", "Review the separate Windows folder and installation options."),
    ("Choose your pieces", "Review supported installer choices; some require the Setup wizard."),
    ("Review your instructions", "Check the plan. Run installer opens the existing approval."),
    ("Start building", "Follow the current activity, result and logs here."),
)


def can_advance(page, installer_ok, busy, *, space_ok=True):
    return (not busy and page < 3 and (page != 0 or installer_ok)
            and (page != 1 or space_ok))


def may_run(page, guided):
    return not guided or page == 3


class ManualPages:
    """Keep the existing controls alive; show one group at a time."""

    def __init__(self, groups, canvas, anchor):
        self.groups = [
            [(widget, {k: v for k, v in widget.pack_info().items() if k != "in"})
             for widget in group]
            for group in groups
        ]
        self.canvas = canvas
        self.anchor = anchor
        self.original = [item for widget in anchor.master.pack_slaves()
                         for group in self.groups for item in group if item[0] is widget]
        self.guided = False
        self.page = 0

    def display(self):
        for group in self.groups:
            for widget, _options in group:
                widget.pack_forget()
        visible = self.groups[self.page] if self.guided else self.original
        for widget, options in visible:
            widget.pack(before=self.anchor, **options)
        self.canvas.yview_moveto(0)

    def move(self, direction, *, installer_ok, busy, space_ok=True):
        if busy or not self.guided:
            return False
        if direction == 1 and not can_advance(self.page, installer_ok, busy, space_ok=space_ok):
            return False
        target = self.page + direction
        if not 0 <= target < len(STEPS):
            return False
        self.page = target
        self.display()
        return True

    def start(self):
        if self.guided:
            self.page = 4
            self.display()
