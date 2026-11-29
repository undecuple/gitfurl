"""Short, cancellable paper-turn overlay for the guided pages."""
from __future__ import annotations

from gitfurl import theme

FRAMES = 12
FRAME_MS = 16


def fold_geometry(width, height, progress, direction):
    """Paper edge and fold width in pixels; forward reveals right to left."""
    progress = max(0.0, min(1.0, progress))
    edge = width * (1 - progress) if direction > 0 else width * progress
    fold = min(width * 0.12, 4 * width * progress * (1 - progress) * 0.12)
    return edge, min(fold, height / 4)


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

    def play(self, direction, reduced_motion, finished):
        self.cancel()
        if reduced_motion:
            return
        import tkinter as tk

        # Canvas is clipped to the scrolling viewport; action bar remains accessible.
        overlay = tk.Canvas(self.parent, bg=theme.PAPER, highlightthickness=0, takefocus=False)
        self.overlay = overlay
        frame = 0

        def tick():
            nonlocal frame
            self.timer = None
            if self.overlay is not overlay or not overlay.winfo_exists():
                return
            if frame >= FRAMES:
                self.cancel()
                finished()
                return
            width = max(1, self.parent.winfo_width())
            height = max(1, self.parent.winfo_height())
            edge, fold = fold_geometry(width, height, frame / FRAMES, direction)
            # A paper flap narrows as the next page is revealed. The crease is
            # shaded rather than trying to capture and rasterize Tk widgets.
            if direction > 0:
                overlay.place(x=0, y=0, width=max(1, round(edge)), height=height)
                local_edge, inward = edge, -1
            else:
                overlay.place(x=round(edge), y=0, width=max(1, round(width-edge)), height=height)
                local_edge, inward = 0, 1
            overlay.delete("all")
            overlay.create_polygon(local_edge, 0, local_edge+inward*fold, height*0.12,
                                   local_edge+inward*fold, height*0.88, local_edge, height,
                                   fill=theme.PAPER_BORDER, outline="")
            overlay.create_line(local_edge+inward*fold, height*0.12,
                                local_edge+inward*fold, height*0.88,
                                fill=theme.PAPER_MUTED, width=2)
            frame += 1
            self.timer = self.parent.after(FRAME_MS, tick)

        tick()
