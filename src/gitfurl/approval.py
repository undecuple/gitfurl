"""The run approval: a short summary (what runs, where it goes) above the full plan text.

The full text is the same text the approval always showed, unchanged; "Show full plan" opens
it inside the dialog, so it can be read before approving. Cancel is the default button.
"""
from __future__ import annotations

SANDBOX_LINE = "A Wine prefix is not a sandbox: Setup can reach files your user can reach."


def _also(scan: bool, cleanup: bool) -> list[str]:
    parts = []
    if scan:
        parts.append("ClamAV scans the installer first")
    if cleanup:
        parts.append("the installer is deleted after a good run")
    return [f"Also: {'; '.join(parts)}."] if parts else []


def native_summary(installer: str, target: str, prefix: str, create: bool, scan: bool = False,
                   cleanup: bool = False) -> str:
    """Three or four lines for the native route's approval."""
    where = f'Into {target} in prefix "{prefix}"'
    where += " (Wine creates the prefix first)." if create else "."
    return "\n".join([f"gitfurl unpacks the game files from {installer} itself; Setup is not run.",
                      where, *_also(scan, cleanup)])


def wine_summary(installer: str, runtime: str, prefix: str, create: bool, unattended: bool,
                 scan: bool = False, cleanup: bool = False) -> str:
    """Three or four lines for the Wine/Proton route's approval."""
    how = ("it runs without its windows, with the answers chosen here." if unattended
           else "its own windows ask what to install.")
    where = f'In prefix "{prefix}"' + (", created first." if create else ".")
    name = "Proton" if runtime == "proton" else "Wine"
    return "\n".join([f"{installer} runs under {name}; {how}", where, *_also(scan, cleanup),
                      SANDBOX_LINE])


class ApprovalDialog:
    """A modal yes/no dialog: the summary, a "Show full plan" toggle and Cancel / approve."""

    def __init__(self, parent, title: str, summary: str, full: str, approve: str = "Approve"):
        import tkinter as tk

        from gitfurl import theme

        bg, fg = theme.PAPER_SURFACE, theme.PAPER_TEXT
        self.result = False
        self.top = top = tk.Toplevel(parent, bg=bg, padx=16, pady=16)
        top.title(title)
        top.transient(parent)
        self.summary = tk.Label(top, text=summary, bg=bg, fg=fg, justify="left", anchor="w",
                                wraplength=560)
        self.summary.pack(fill="x")
        self.box = tk.Frame(top, bg=bg)  # the full plan and its scroll bar, shown on request
        self.details = tk.Text(self.box, width=96, height=22, wrap="word", bg=theme.PAPER_INPUT,
                               fg=fg, relief="flat", highlightthickness=1)
        bar = tk.Scrollbar(self.box, command=self.details.yview)
        self.details.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.details.pack(side="left", fill="both", expand=True)
        self.details.insert("1.0", full)
        self.details.configure(state="disabled")
        self.toggle = tk.Button(top, text="Show full plan", command=self._toggle)
        self.toggle.pack(anchor="w", pady=(12, 0))
        buttons = tk.Frame(top, bg=bg)
        buttons.pack(fill="x", side="bottom", pady=(12, 0))
        self.cancel = tk.Button(buttons, text="Cancel", default="active",
                                command=lambda: self._close(False))
        self.approve = tk.Button(buttons, text=approve, command=lambda: self._close(True))
        self.cancel.pack(side="right")
        self.approve.pack(side="right", padx=(0, 8))
        top.bind("<Escape>", lambda _e: self._close(False))
        top.protocol("WM_DELETE_WINDOW", lambda: self._close(False))
        self.cancel.focus_set()

    def _toggle(self):
        if self.box.winfo_manager():
            self.box.pack_forget()
            self.toggle.configure(text="Show full plan")
        else:
            self.box.pack(fill="both", expand=True, pady=(8, 0), after=self.toggle)
            self.toggle.configure(text="Hide full plan")

    def _close(self, result: bool):
        self.result = result
        self.top.destroy()

    def show(self) -> bool:
        self.top.wait_visibility()
        self.top.grab_set()
        self.top.wait_window()
        return self.result


def ask(parent, title: str, summary: str, full: str, approve: str = "Approve") -> bool:
    """True only when the user pressed the approve button."""
    return ApprovalDialog(parent, title, summary, full, approve).show()
