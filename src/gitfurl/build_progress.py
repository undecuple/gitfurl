"""Illustrate measured native work without inventing installer completion."""
from __future__ import annotations

from gitfurl import theme

BRICKS = 8
LABELS = {
    "idle": "Ready to build",
    "working": "Working — total installation progress is unknown",
    "measured": "Native extraction — measured output, verification still required",
    "complete": "Run finished successfully — program not tested",
    "attention": "Run ended with warnings or was stopped — review the result",
    "failed": "Run did not finish successfully — review the result",
}


def brick_count(state, done=0, total=0):
    if state == "complete":
        return BRICKS
    if state != "measured" or total <= 0:
        return 0
    return min(BRICKS - 1, max(0, done * BRICKS // total))


class BuildProgress:
    def __init__(self, parent, font):
        import tkinter as tk

        self.frame = tk.Frame(parent, bg=theme.PAPER, padx=12, pady=10)
        self.canvas = tk.Canvas(self.frame, bg=theme.PAPER, height=112,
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
        self.state = state
        if state not in ("attention", "failed"):
            self.count = brick_count(state, done, total)
        else:
            self.count = min(self.count, BRICKS - 1)
        self.label.configure(text=LABELS[state])
        self.draw()

    def draw(self):
        c = self.canvas
        c.delete("all")
        width = max(1, c.winfo_width())
        scale = min(1.0, max(0.4, width / 300))
        left = max(8, (width - 260 * scale) / 2)
        colors = (theme.APRICOT, theme.MINT_SAGE, theme.SAND)
        for i in range(BRICKS):
            x = left + (i % 4) * 60 * scale + (i // 4) * 12 * scale
            y = 79 - (i // 4) * 34
            fill = colors[i % 3] if i < self.count else theme.PAPER
            edge = theme.PAPER_TEXT if i < self.count else theme.PAPER_BORDER
            w, h, d = 56 * scale, 23, 12 * scale
            c.create_rectangle(x, y, x+w, y+h, fill=fill, outline=edge)
            c.create_polygon(x+w, y, x+w+d, y-9, x+w+d, y+h-9, x+w, y+h,
                             fill=theme.shade(fill) if i < self.count else fill, outline=edge)
            c.create_polygon(x, y, x+d, y-9, x+w+d, y-9, x+w, y,
                             fill=theme.lit(fill) if i < self.count else fill, outline=edge)
            for offset in (0.3, 0.7):
                stud = x + w*offset
                c.create_oval(stud-5*scale, y-14, stud+5*scale, y-6,
                              fill=fill, outline=edge)
        if self.state in ("working", "attention", "failed"):
            color = theme.PAPER_TEXT
            mark = "…" if self.state == "working" else "!"
            c.create_text(width/2, 14, text=mark, fill=color, font=("TkDefaultFont", 16, "bold"))
