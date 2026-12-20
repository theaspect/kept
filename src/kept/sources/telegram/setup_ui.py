"""A small window to enter the Telegram API keys (tkinter, standard library). Returns them; the secret store keeps them."""

import contextlib
import ctypes
import re
import tkinter as tk
import webbrowser
from tkinter import ttk

API_PAGE = "https://my.telegram.org"


def ask_api_keys(current_id: int | None = None) -> tuple[int, str] | None:
    """Show the window; return (api_id, api_hash), or None if cancelled."""
    with contextlib.suppress(AttributeError, OSError):
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # crisp text on high-DPI screens

    result: list[tuple[int, str]] = []
    root = tk.Tk()
    root.title("kept: Telegram API keys")
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=16)
    frame.grid()

    ttk.Label(frame, text="Telegram API keys", font=("Segoe UI", 12, "bold")).grid(columnspan=2, sticky="w")
    ttk.Label(
        frame,
        text="Get them at my.telegram.org, then API development tools: create an app\n"
        "(any name), and copy its api_id and api_hash here.",
        justify="left",
    ).grid(columnspan=2, sticky="w", pady=(4, 2))
    link = ttk.Label(frame, text=API_PAGE, foreground="#2a6ad8", cursor="hand2")
    link.grid(columnspan=2, sticky="w", pady=(0, 10))
    link.bind("<Button-1>", lambda _: webbrowser.open(API_PAGE))

    api_id = tk.StringVar(value=str(current_id) if current_id else "")
    api_hash = tk.StringVar()
    ttk.Label(frame, text="api_id").grid(row=3, column=0, sticky="w", padx=(0, 8))
    id_entry = ttk.Entry(frame, textvariable=api_id, width=40)
    id_entry.grid(row=3, column=1, sticky="we", pady=2)
    ttk.Label(frame, text="api_hash").grid(row=4, column=0, sticky="w", padx=(0, 8))
    hash_entry = ttk.Entry(frame, textvariable=api_hash, width=40, show="•")
    hash_entry.grid(row=4, column=1, sticky="we", pady=2)
    shown = tk.BooleanVar(value=False)
    ttk.Checkbutton(
        frame,
        text="show api_hash",
        variable=shown,
        command=lambda: hash_entry.configure(show="" if shown.get() else "•"),
    ).grid(row=5, column=1, sticky="w")

    ttk.Label(
        frame,
        text="Saving asks for your fingerprint (Windows Hello). The keys are encrypted under it\n"
        "and kept in Windows Credential Manager; no file holds them.",
        foreground="#555",
        justify="left",
    ).grid(row=6, columnspan=2, sticky="w", pady=(10, 4))
    error = ttk.Label(frame, text="", foreground="#c0392b")
    error.grid(row=7, columnspan=2, sticky="w")

    def save(_event: tk.Event | None = None) -> None:
        id_text, hash_text = api_id.get().strip(), api_hash.get().strip()
        if not id_text.isdigit():
            error.configure(text="api_id is a number.")
            return
        if not re.fullmatch(r"[0-9a-fA-F]{32}", hash_text):
            error.configure(text="api_hash is 32 hexadecimal characters.")
            return
        result.append((int(id_text), hash_text.lower()))
        root.destroy()

    buttons = ttk.Frame(frame)
    buttons.grid(row=8, columnspan=2, sticky="e", pady=(8, 0))
    ttk.Button(buttons, text="Cancel", command=root.destroy).grid(row=0, column=0, padx=(0, 8))
    ttk.Button(buttons, text="Save", command=save).grid(row=0, column=1)
    root.bind("<Return>", save)
    root.bind("<Escape>", lambda _: root.destroy())

    root.attributes("-topmost", True)  # come up in front of the terminal, then behave normally
    root.after(300, lambda: root.attributes("-topmost", False))
    (hash_entry if current_id else id_entry).focus_force()
    root.mainloop()
    return result[0] if result else None
