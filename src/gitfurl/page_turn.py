"""Cancellable, reversible paper-leaf animation with no screenshot dependencies."""
from __future__ import annotations

import math

from gitfurl import theme

FRAMES = 16
FRAME_MS = 16
DRAG_THRESHOLD = .45


def fold_geometry(width, height, progress, direction):
    """Paper edge and fold width in pixels; forward reveals right to left."""
    progress = max(0.0, min(1.0, progress))
    edge = width * (1 - progress) if direction > 0 else width * progress
    fold = min(width * 0.12, 4 * width * progress * (1 - progress) * 0.12)
    return edge, min(fold, height / 4)


def leaf_geometry(width, height, progress, direction, *, spread=True):
    """Return hinge, moving edge and curl width; the spread hinge never moves."""
    progress = max(0.0, min(1.0, progress))
    if not spread:
        edge, fold = fold_geometry(width, height, progress, direction)
        return (0 if direction > 0 else width), edge, fold
    hinge = width / 2
    edge = hinge + direction * hinge * math.cos(math.pi * progress)
    curl = min(abs(edge - hinge) * .35, height * .09,
               width * .09 * math.sin(math.pi * progress))
    return hinge, edge, curl


def drag_fraction(start_x, current_x, leaf_width, direction):
    return max(0.0, min(1.0, direction * (start_x - current_x) / max(1, leaf_width)))


def drag_committed(progress):
    return progress >= DRAG_THRESHOLD


class PageTurn:
    def __init__(self, parent):
        self.parent = parent
        self.overlay = None
        self.timer = None

    @property
    def running(self):
        return self.overlay is not None

    def cancel(self):
        if self.timer is not None:
            self.parent.after_cancel(self.timer)
            self.timer = None
        if self.overlay is not None:
            self.overlay.destroy()
            self.overlay = None

    def preview(self, direction, progress, *, spread=False, front="", back=""):
        """Draw the projected paper face, not a raster capture of live widgets."""
        import tkinter as tk

        if self.overlay is None:
            self.overlay = tk.Canvas(self.parent, bg=theme.PAPER, highlightthickness=0,
                                     takefocus=False)
        overlay = self.overlay
        width = max(1, self.parent.winfo_width())
        height = max(1, self.parent.winfo_height())
        hinge, edge, curl = leaf_geometry(width, height, progress, direction, spread=spread)
        left = min(hinge, edge)
        span = max(1, round(abs(edge - hinge)))
        overlay.place(x=round(left), y=0, width=span, height=height)
        overlay.tk.call("raise", str(overlay))
        overlay.delete("all")
        h, e = hinge - left, edge - left
        sign = 1 if e >= h else -1
        curl = min(curl, span * .35)
        # The face changes at the edge-on position; the spine stays fixed.
        reverse = spread and progress > .5
        face = theme.PAPER_SURFACE if reverse else theme.PAPER
        overlay.configure(bg=face)
        overlay.create_rectangle(0, 0, span, height, fill=face, outline="")
        for i in range(12):
            f = i / 12
            a = e - sign * curl * (1 - f)
            b = e - sign * curl * (1 - (i + 1) / 12)
            shade = theme.mix(face, theme.CHARCOAL, .04 + .25 * f ** 2)
            overlay.create_polygon(a, 0, b, height * .08 * f, b, height * (1 - .08 * f),
                                   a, height, fill=shade, outline="")
        if span > 90:
            overlay.create_text(span / 2, height * .18, text=back if reverse else front,
                                font=("sans-serif", 12, "bold"), fill=theme.PAPER_TEXT,
                                width=max(1, span - 26))
            overlay.create_line(14, height * .25, span - 14, height * .25,
                                fill=theme.PAPER_BORDER)
        if span > 2:
            overlay.create_line(e - sign, 0, e - sign, height,
                                fill=theme.PAPER_MUTED)

    def play(self, direction, reduced_motion, finished, *, spread=False, start=0.0,
             goal=1.0, front="", back=""):
        self.cancel()
        if reduced_motion:
            return
        frames = max(1, round(FRAMES * abs(goal - start)))
        frame = 0

        def tick():
            nonlocal frame
            self.timer = None
            if frame > frames:
                self.cancel()
                finished()
                return
            t = frame / frames
            eased = t * t * (3 - 2 * t)
            progress = start + (goal - start) * eased
            self.preview(direction, progress, spread=spread, front=front, back=back)
            frame += 1
            self.timer = self.parent.after(FRAME_MS, tick)

        tick()
