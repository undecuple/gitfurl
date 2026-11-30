"""Responsive two-leaf layout around the existing, live installer controls."""
from __future__ import annotations

import tkinter as tk

from gitfurl import theme
from gitfurl.assembly_art import draw_canvas
from gitfurl.page_turn import drag_committed, drag_fraction

# Each live controls leaf needs room for long paths and translated system fonts.
MIN_SPREAD = 1040


class Pamphlet:
    def __init__(self, parent, heading_font=None, body_font=None):
        self.frame = tk.Frame(parent, bg=theme.PAPER)
        self.frame.grid(row=1, column=0, sticky="nsew")
        self.frame.grid_rowconfigure(0, weight=1)
        self.frame.grid_columnconfigure(0, weight=1)
        self.book = tk.Frame(self.frame, bg=theme.PAPER)
        self.book.grid(row=0, column=0, sticky="nsew")
        self.book.grid_rowconfigure(0, weight=1)
        self.left = tk.Frame(self.book, bg=theme.PAPER, padx=16, pady=16)
        self.heading = tk.Label(self.left, bg=theme.PAPER, fg=theme.PAPER_TEXT,
                                font=heading_font or ("sans-serif", 15, "bold"),
                                justify="left", anchor="w")
        self.heading.pack(fill="x")
        self.note = tk.Label(self.left, bg=theme.PAPER, fg=theme.PAPER_MUTED,
                             font=body_font or ("sans-serif", 10),
                             justify="left", anchor="w")
        self.note.pack(fill="x", pady=(6, 10))
        self.art = tk.Canvas(self.left, bg=theme.WORKSHOP_STAGE, highlightthickness=0)
        self.art.pack(fill="both", expand=True)
        self.art.bind("<Configure>", self._draw)
        self.left.bind("<Configure>", self._wrap)
        self.gutter = tk.Canvas(self.book, width=14, bg=theme.PAPER, highlightthickness=0)
        self.gutter.bind("<Configure>", self._crease)
        self.right = tk.Frame(self.book, bg=theme.PAPER)
        self.corners = tk.Frame(self.frame, bg=theme.PAPER)
        self.corners.grid_columnconfigure(1, weight=1)
        self.hint = tk.Label(self.corners, text="Drag a corner to turn the page",
                             bg=theme.PAPER, fg=theme.PAPER_MUTED,
                             font=body_font or ("sans-serif", 10))
        self.hint.grid(row=0, column=1, sticky="ew")
        self.enabled = False
        self.wide = False
        self._laid_out = False
        self.count = None
        self.active = None
        self.on_layout = None
        self.turn = None
        self.handles = {}
        self._layout()
        self.book.bind("<Configure>", self._resize)

    def _wrap(self, event):
        for label in (self.heading, self.note):
            label.configure(wraplength=max(80, event.width - 32))

    def _crease(self, event):
        self.gutter.delete("all")
        for x in range(event.width):
            strength = .30 * (1 - abs(2 * x / max(1, event.width - 1) - 1))
            self.gutter.create_line(x, 0, x, event.height,
                                    fill=theme.mix(theme.PAPER, theme.CHARCOAL, strength))

    def _resize(self, _event):
        if self._layout():
            self.cancel()
            if self.on_layout:
                self.on_layout()

    def _layout(self):
        wide = self.enabled and self.book.winfo_width() >= MIN_SPREAD
        changed = wide != self.wide
        if self._laid_out and not changed:
            return False
        self._laid_out = True
        self.wide = wide
        if wide:
            self.book.grid_columnconfigure(0, weight=1, uniform="leaf")
            self.book.grid_columnconfigure(1, weight=0)
            self.book.grid_columnconfigure(2, weight=1, uniform="leaf")
            self.left.grid(row=0, column=0, sticky="nsew")
            self.gutter.grid(row=0, column=1, sticky="ns")
            self.right.grid(row=0, column=2, columnspan=1, sticky="nsew")
        else:
            self.left.grid_remove()
            self.gutter.grid_remove()
            self.book.grid_columnconfigure(0, weight=1, uniform="")
            self.book.grid_columnconfigure(1, weight=0)
            self.book.grid_columnconfigure(2, weight=0, uniform="")
            self.right.grid(row=0, column=0, columnspan=3, sticky="nsew")
        return changed

    def set_enabled(self, enabled):
        self.enabled = enabled
        if enabled:
            self.corners.grid(row=1, column=0, sticky="ew")
        else:
            self.cancel()
            self.corners.grid_remove()
        self._layout()

    def set_page(self, title, note, count):
        self.heading.configure(text=title)
        self.note.configure(text=note)
        self.count = count
        self._draw()

    def _draw(self, _event=None):
        if not self.wide:
            return
        if self.count is None:
            self.art.delete("all")
            return
        draw_canvas(self.art, self.count)

    def cancel(self):
        self.active = None
        if self.turn:
            self.turn.cancel()

    def bind_navigation(self, turn, can_move, move, reduced_motion, titles, refresh):
        self.turn = turn

        def corner(direction, column):
            handle = tk.Canvas(self.corners, width=42, height=30, bg=theme.PAPER,
                               highlightthickness=0, cursor="hand2", takefocus=False)
            handle.grid(row=0, column=column)
            self.handles[direction] = handle
            points = (0, 30, 42, 30, 0, 0) if direction < 0 else (0, 30, 42, 30, 42, 0)
            handle.create_polygon(*points, fill=theme.PRIMARY_ACTION, outline=theme.CHARCOAL)

            def press(event):
                if not self.enabled or turn.running or not can_move(direction):
                    return
                self.active = (direction, event.x_root)
                handle.focus_set()

            def fraction(event):
                leaf_width = self.book.winfo_width() / (2 if self.wide else 1)
                return drag_fraction(self.active[1], event.x_root, leaf_width, direction)

            def motion(event):
                if self.active is None or self.active[0] != direction:
                    return
                if not reduced_motion():
                    front, back = titles(direction)
                    turn.preview(direction, fraction(event), spread=self.wide,
                                 front=front, back=back)

            def release(event):
                if self.active is None or self.active[0] != direction:
                    return
                progress = fraction(event)
                self.active = None
                turn.cancel()
                if drag_committed(progress) and can_move(direction):
                    move(direction, start=progress)
                else:
                    front, back = titles(direction)
                    turn.play(direction, reduced_motion(), refresh, spread=self.wide,
                              start=progress, goal=0, front=front, back=back)
                    refresh()

            def escape(_event):
                self.cancel()
                refresh()
                return "break"

            handle.bind("<ButtonPress-1>", press)
            handle.bind("<B1-Motion>", motion)
            handle.bind("<ButtonRelease-1>", release)
            handle.bind("<Escape>", escape)

        corner(-1, 0)
        corner(1, 2)
