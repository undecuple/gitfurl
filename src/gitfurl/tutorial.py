"""Read-only first-run guide; no installer or execution imports."""
from __future__ import annotations

from gitfurl import theme
from gitfurl.i18n import LANGUAGES, tr

PAGES = ("language", "purpose", "space", "installer", "pieces", "review")


def next_page(page: int, direction: int) -> int:
    return max(0, min(len(PAGES) - 1, page + direction))


def show_guide(root, language, on_finish, *, scale=1.0):
    """Open a modal guide. Only explicit Skip/Finish commits preferences."""
    import tkinter as tk
    from tkinter import font

    win = tk.Toplevel(root)
    win.transient(root)
    win.configure(bg=theme.BG)
    win.title(tr(language, "title"))
    win.geometry("660x500")
    win.minsize(480, 430)
    win.grab_set()
    selected = tk.StringVar(win, value=language if language in LANGUAGES else "en")
    page = 0
    body_font = font.nametofont("TkDefaultFont", root=win).copy()
    body_font.configure(size=max(10, round(11 * scale)))
    heading_font = body_font.copy()
    heading_font.configure(size=round(18 * scale), weight="bold")
    paper = tk.Frame(win, bg=theme.PAPER, padx=24, pady=16)
    paper.pack(fill="both", expand=True, padx=12, pady=(12, 0))
    controls = tk.Frame(win, bg=theme.BG, padx=12, pady=12)
    controls.pack(fill="x")
    counter = tk.Label(paper, bg=theme.PAPER, fg=theme.PAPER_MUTED, font=body_font)
    counter.pack(anchor="w")
    art = tk.Canvas(paper, height=92, bg=theme.PAPER, highlightthickness=0)
    art.pack(fill="x", pady=6)
    title = tk.Label(paper, bg=theme.PAPER, fg=theme.PAPER_TEXT, font=heading_font,
                     justify="left", anchor="w")
    title.pack(fill="x")
    message = tk.Label(paper, bg=theme.PAPER, fg=theme.PAPER_TEXT, font=body_font,
                       justify="left", anchor="w")
    message.pack(fill="x", pady=8)
    choices = tk.Frame(paper, bg=theme.PAPER)
    choices.pack(fill="x")

    def resize(event):
        width = max(140, event.width - 48)
        title.configure(wraplength=width)
        message.configure(wraplength=width)

    paper.bind("<Configure>", resize)

    def finish():
        on_finish(selected.get())
        win.destroy()

    def move(direction):
        nonlocal page
        page = next_page(page, direction)
        render()

    def button(text, callback, primary=False):
        return tk.Button(controls, text=text, command=callback, font=body_font,
                         bg=theme.APRICOT if primary else theme.PANEL,
                         fg=theme.CHARCOAL if primary else theme.CREAM,
                         activebackground=theme.SAND if primary else theme.HOVER,
                         activeforeground=theme.CHARCOAL if primary else theme.CREAM,
                         highlightbackground=theme.BG, highlightcolor=theme.APRICOT,
                         highlightthickness=2, takefocus=True, padx=8)

    back = button("", lambda: move(-1))
    back.pack(side="left")
    skip = button("", finish)
    skip.pack(side="left", padx=8)
    advance = button("", lambda: move(1), True)
    advance.pack(side="right")

    def draw():
        art.delete("all")
        colors = (theme.APRICOT, theme.MINT_SAGE, theme.SAND)
        for i in range(min(6, page + 1)):
            x, y = 10 + (i % 3) * 76 + (i // 3) * 13, 55 - (i // 3) * 28
            color = colors[i % len(colors)]
            art.create_polygon(x, y, x+60, y, x+60, y+20, x, y+20,
                               fill=color, outline=theme.PAPER_TEXT)
            art.create_polygon(x+60, y, x+72, y-9, x+72, y+11, x+60, y+20,
                               fill=theme.shade(color), outline=theme.PAPER_TEXT)
            art.create_polygon(x, y, x+12, y-9, x+72, y-9, x+60, y,
                               fill=theme.lit(color), outline=theme.PAPER_TEXT)
            for dx in (19, 43):
                art.create_oval(x+dx-6, y-15, x+dx+6, y-7,
                                fill=color, outline=theme.PAPER_TEXT)

    def render_language():
        render()
        advance.focus_set()

    def render():
        lang = selected.get()
        win.title(tr(lang, "title"))
        counter.configure(text=tr(lang, "page", page=page+1, total=len(PAGES)))
        key = PAGES[page]
        title.configure(text=tr(lang, "language" if page == 0 else key+".title"))
        message.configure(text=tr(lang, "language_note" if page == 0 else key+".body"))
        for child in choices.winfo_children():
            child.destroy()
        if page == 0:
            for code, name in LANGUAGES.items():
                tk.Radiobutton(choices, text=name, value=code, variable=selected,
                               command=lambda: render_language(), font=body_font, bg=theme.PAPER,
                               fg=theme.PAPER_TEXT, selectcolor=theme.SAND,
                               activebackground=theme.PAPER, activeforeground=theme.PAPER_TEXT,
                               highlightcolor=theme.PAPER_FOCUS_RING,
                               highlightbackground=theme.PAPER, takefocus=True).pack(anchor="w")
        back.configure(text=tr(lang, "back"), state="normal" if page else "disabled")
        skip.configure(text=tr(lang, "skip"))
        advance.configure(text=tr(lang, "finish" if page == len(PAGES)-1 else "next"),
                          command=finish if page == len(PAGES)-1 else lambda: move(1))
        draw()

    win.protocol("WM_DELETE_WINDOW", win.destroy)
    win.bind("<Escape>", lambda _event: (win.destroy(), "break")[1])
    render()
    advance.focus_set()
    return win
