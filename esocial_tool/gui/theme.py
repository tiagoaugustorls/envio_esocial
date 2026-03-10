from __future__ import annotations

import tkinter as tk
from tkinter import ttk


def _palette(dark: bool) -> dict[str, str]:
    if dark:
        return {
            "bg": "#0f1115",
            "surface": "#171a21",
            "text": "#e8ecf3",
            "muted": "#b8c0d0",
            "accent": "#3b82f6",
            "accent_hover": "#2563eb",
            "border": "#2a3240",
            "head": "#1d2330",
            "sel": "#2a426a",
            "trough": "#222938",
        }
    return {
        "bg": "#f6f8fc",
        "surface": "#ffffff",
        "text": "#1e293b",
        "muted": "#52607a",
        "accent": "#2563eb",
        "accent_hover": "#1d4ed8",
        "border": "#d4dceb",
        "head": "#e9eef7",
        "sel": "#dbe8ff",
        "trough": "#e5ebf6",
    }


def apply_app_theme(root: tk.Misc, dark: bool = False) -> None:
    style = ttk.Style(root)
    style.theme_use("clam")

    colors = _palette(dark)
    selected_text = "#ffffff" if dark else colors["text"]

    root.configure(background=colors["bg"])

    style.configure(".", background=colors["bg"], foreground=colors["text"])
    style.configure("TFrame", background=colors["bg"])
    style.configure("TLabelframe", background=colors["bg"], bordercolor=colors["border"], relief="solid")
    style.configure(
        "TLabelframe.Label",
        background=colors["bg"],
        foreground=colors["muted"],
        font=("Segoe UI Semibold", 10),
    )
    style.configure("TLabel", background=colors["bg"], foreground=colors["text"], font=("Segoe UI", 10))
    style.configure("Footer.TLabel", background=colors["bg"], foreground=colors["muted"], font=("Segoe UI", 8))
    style.configure("TCheckbutton", background=colors["bg"], foreground=colors["text"], font=("Segoe UI", 10))

    style.configure(
        "TButton",
        font=("Segoe UI Semibold", 10),
        padding=(12, 7),
        relief="flat",
        borderwidth=0,
        background=colors["accent"],
        foreground="#ffffff",
    )
    style.map(
        "TButton",
        background=[("active", colors["accent_hover"]), ("pressed", colors["accent_hover"])],
        foreground=[("disabled", "#c7ced8")],
    )

    style.configure(
        "TEntry",
        fieldbackground=colors["surface"],
        foreground=colors["text"],
        bordercolor=colors["border"],
        lightcolor=colors["border"],
        darkcolor=colors["border"],
        insertcolor=colors["text"],
        padding=6,
    )
    style.configure(
        "TCombobox",
        fieldbackground=colors["surface"],
        background=colors["surface"],
        foreground=colors["text"],
        bordercolor=colors["border"],
        lightcolor=colors["border"],
        darkcolor=colors["border"],
        arrowcolor=colors["muted"],
        padding=5,
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", colors["surface"])],
        foreground=[("readonly", colors["text"])],
        selectbackground=[("readonly", colors["sel"])],
        selectforeground=[("readonly", selected_text)],
    )

    style.configure(
        "Treeview",
        background=colors["surface"],
        fieldbackground=colors["surface"],
        foreground=colors["text"],
        rowheight=28,
    )
    style.configure(
        "Treeview.Heading",
        background=colors["head"],
        foreground=colors["text"],
        font=("Segoe UI Semibold", 10),
        relief="flat",
    )
    style.map("Treeview", background=[("selected", colors["sel"])], foreground=[("selected", selected_text)])

    style.configure("TNotebook", background=colors["bg"], borderwidth=0, tabmargins=(8, 8, 8, 0))
    style.configure(
        "TNotebook.Tab",
        padding=(14, 8),
        background=colors["head"],
        foreground=colors["muted"],
        font=("Segoe UI Semibold", 10),
        borderwidth=0,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", colors["surface"]), ("active", colors["head"])],
        foreground=[("selected", colors["accent"]), ("active", colors["text"])],
    )

    style.configure(
        "Horizontal.TProgressbar",
        troughcolor=colors["trough"],
        background=colors["accent"],
        bordercolor=colors["trough"],
        lightcolor=colors["accent"],
        darkcolor=colors["accent"],
    )

    style.configure(
        "Vertical.TScrollbar",
        background=colors["head"],
        troughcolor=colors["bg"],
        arrowcolor=colors["muted"],
        bordercolor=colors["border"],
        lightcolor=colors["head"],
        darkcolor=colors["head"],
    )
    style.configure(
        "Horizontal.TScrollbar",
        background=colors["head"],
        troughcolor=colors["bg"],
        arrowcolor=colors["muted"],
        bordercolor=colors["border"],
        lightcolor=colors["head"],
        darkcolor=colors["head"],
    )


def apply_text_widgets_theme(root: tk.Misc, dark: bool = False) -> None:
    colors = _palette(dark)
    text_bg = "#121722" if dark else "#ffffff"
    text_fg = colors["text"]
    sel_bg = colors["sel"]
    sel_fg = colors["text"] if not dark else "#ffffff"

    def _walk(widget: tk.Misc):
        if isinstance(widget, tk.Text):
            widget.configure(
                bg=text_bg,
                fg=text_fg,
                insertbackground=text_fg,
                selectbackground=sel_bg,
                selectforeground=sel_fg,
                relief="flat",
                highlightthickness=1,
                highlightbackground=colors["border"],
                highlightcolor=colors["accent"],
            )
        for child in widget.winfo_children():
            _walk(child)

    _walk(root)
