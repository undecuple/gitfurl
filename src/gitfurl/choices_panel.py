"""The window's "Setup's choices" card: Setup's questions as checkboxes and radio buttons.

A thin tkinter layer over gitfurl.setup_choices (window_rows, window_choice): the rows come
from the setup data (read-only), start at the script's defaults, follow the plan (the route
decides whether the answers are used or shown for information only) and start again at the
defaults when another installer is chosen. Nothing here runs anything.
"""

from __future__ import annotations

from gitfurl.planview import NO_QUESTIONS, ChoicesState

__all__ = ["NO_QUESTIONS", "ChoicesPanel"]


class ChoicesPanel(ChoicesState):
    """Builds its widgets into `parent`; `on_change()` is called after the user changes an
    answer (the window refreshes its plan then). The state (the questions, the answers, the
    mode) is planview.ChoicesState, which the Qt window's card shares."""

    def __init__(self, parent, *, bg: str, fg: str, muted: str, font, small, on_change,
                 on_silent, on_wizard):
        import tkinter as tk

        super().__init__()
        self.tk = tk
        self.bg, self.fg, self.muted, self.font, self.small = bg, fg, muted, font, small
        self.on_change = on_change
        self.frame = tk.Frame(parent, bg=bg)
        self.note = tk.Label(self.frame, bg=bg, fg=muted, font=small, justify="left",
                             anchor="w", wraplength=640)
        self.note.pack(fill="x")
        actions = tk.Frame(self.frame, bg=bg)
        actions.pack(fill="x", pady=(6, 0))
        self.silent = tk.Button(actions, text="Choose tasks here (silent)", command=on_silent,
                                font=small)
        self.wizard = tk.Button(actions, text="Use installer wizard", command=on_wizard,
                                font=small)
        self.silent.pack(side="left")
        self.wizard.pack(side="left", padx=(6, 0))
        self.frame.bind("<Configure>", self._wrap)
        self.body = tk.Frame(self.frame, bg=bg)
        self.body.pack(fill="x")
        self.vars: dict = {}
        self.controls: dict = {}

    def _wrap(self, event):
        self.note.configure(wraplength=max(80, event.width - 12))
        for child in self.body.winfo_children():
            if isinstance(child, self.tk.Label):
                child.configure(wraplength=max(80, event.width - 48))

    # -- state --

    def update(self, installer: str, mode: str) -> None:
        """Follow the chosen installer (its questions, reset to the defaults when it changes)
        and the route's mode (how the answers are used)."""
        if self.follow(installer, mode):
            self._build()
        self.silent.configure(state="normal" if self.silent_ok else "disabled")
        self.wizard.configure(state="normal" if self.wizard_ok else "disabled")
        self.note.configure(text=self.note_text())

    def show_language(self, text: str) -> None:
        """The native plan's language line (ExtractPlan.selection; "" for none) under the
        note."""
        if text != self.language_text:
            self.language_text = text
            self.note.configure(text=self.note_text())

    # -- widgets --

    def _changed(self) -> None:
        self.set_values({k: v.get() for k, v in self.vars.items()})
        self.frame.after_idle(self._rebuild)

    def _rebuild(self) -> None:
        if not self.frame.winfo_exists():
            return
        # Rebuilding dependent choices destroys their widgets. Preserve keyboard
        # position for the same choice without taking focus from other controls.
        focused = self.frame.focus_get()
        key = next((key for key, widget in self.controls.items() if widget is focused), None)
        self._build()
        self.on_change()
        replacement = self.controls.get(key)
        if replacement is not None and replacement.cget("state") == "normal":
            replacement.focus_set()

    def _build(self) -> None:
        tk = self.tk
        for child in self.body.winfo_children():
            child.destroy()
        self.vars = {}
        self.controls = {}
        if self.loaded is None:
            return
        applied = self.live  # the language row is live on the native route
        for r in self.rows():
            pad = 18 * r.indent
            if r.kind in ("heading", "text"):
                tk.Label(self.body, text=r.text, bg=self.bg,
                         fg=self.fg if r.kind == "heading" else self.muted,
                         font=self.font if r.kind == "heading" else self.small,
                         justify="left", anchor="w", wraplength=640
                         ).pack(fill="x", padx=(pad, 0), pady=(6 if r.kind == "heading" else 0, 0))
            elif r.kind == "check":
                var = tk.BooleanVar(value=bool(r.value))
                self.vars[r.key] = var
                control = tk.Checkbutton(
                    self.body, text=r.text, variable=var, command=self._changed,
                    bg=self.bg, fg=self.fg, selectcolor=self.bg,
                    activebackground=self.bg, activeforeground=self.fg,
                    font=self.font, anchor="w", highlightthickness=1, highlightcolor=self.fg,
                    highlightbackground=self.bg, disabledforeground=self.muted,
                    state="normal" if r.enabled and applied else "disabled",
                )
                control.pack(fill="x", padx=(pad, 0))
                self.controls[r.key, None] = control
            else:  # radio
                var = tk.StringVar(value=str(r.value))
                self.vars[r.key] = var
                box = tk.Frame(self.body, bg=self.bg)
                box.pack(fill="x", padx=(pad, 0))
                tk.Label(box, text=r.text, bg=self.bg, fg=self.fg, font=self.font,
                         anchor="w").pack(fill="x")
                for value, text in r.options:
                    control = tk.Radiobutton(
                        box, text=text, value=value, variable=var,
                        command=self._changed, bg=self.bg, fg=self.fg,
                        selectcolor=self.bg, activebackground=self.bg, activeforeground=self.fg,
                        font=self.font, anchor="w", highlightthickness=1, highlightcolor=self.fg,
                        highlightbackground=self.bg, disabledforeground=self.muted,
                        state="normal" if r.enabled and applied else "disabled",
                    )
                    control.pack(fill="x", padx=(18, 0))
                    self.controls[r.key, value] = control
