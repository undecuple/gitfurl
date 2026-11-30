"""Illustrate measured native work without inventing installer completion."""
from __future__ import annotations

from gitfurl import theme
from gitfurl.assembly_art import APP_MODEL, draw_canvas

PIECES = len(APP_MODEL)
LABELS = {
    "idle": "Ready to build",
    "working": "Working — total installation progress is unknown",
    "measured": "Native extraction — measured output, verification still required",
    "complete": "Run finished successfully — program not tested",
    "attention": "Run ended with warnings or was stopped — review the result",
    "failed": "Run did not finish successfully — review the result",
}


def piece_count(state, done=0, total=0):
    if state == "complete":
        return PIECES
    if state != "measured" or total <= 0:
        return 0
    return min(PIECES - 1, max(0, done * PIECES // total))


class BuildProgress:
    def __init__(self, parent, font):
        import tkinter as tk

        self.frame = tk.Frame(parent, bg=theme.PAPER, padx=12, pady=10)
        self.canvas = tk.Canvas(self.frame, bg=theme.WORKSHOP_STAGE, height=200,
                                highlightthickness=0)
        self.canvas.pack(fill="x")
        self.label = tk.Label(self.frame, bg=theme.PAPER, fg=theme.PAPER_TEXT,
                              font=font, anchor="w", justify="left")
        self.label.pack(fill="x", pady=(4, 0))
        self.label.bind("<Configure>", lambda e: self.label.configure(
            wraplength=max(120, e.width - 4)))
        self.state = "idle"
        self.count = 0
        self.canvas.bind("<Configure>", lambda _e: self.draw())
        self.set("idle")

    def set(self, state, done=0, total=0):
        old = (self.state, self.count)
        self.state = state
        if state not in ("attention", "failed"):
            self.count = piece_count(state, done, total)
        else:
            self.count = min(self.count, PIECES - 1)
        self.label.configure(text=LABELS[state])
        if old != (self.state, self.count):
            self.draw()

    def draw(self):
        draw_canvas(self.canvas, self.count, lit=self.state == "complete")
