"""A small window to type a part's value into, opened by double-clicking the value beside it.

Enter sets the value, Esc or closing the window leaves it. What cannot be read is explained, and
can be corrected. It is KiSim's own, as KiCad's field editor would change the schematic for good.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable

BACKGROUND = "#303030"
FIELD = "#222222"
TEXT = "#f0f0f0"
DIM = "#a0a0a0"
ERROR = "#ffb86b"


class ValueEntry:
    def __init__(
        self, master, title: str, value: str, on_enter: Callable[[str], object],
        at: tuple[int, int] | None = None,
    ):  # fmt: skip
        """Opens on the Tk `master`, just below the screen point `at`. `on_enter` gets the text,
        and may raise ValueError with what is wrong with it."""
        import tkinter as tk

        self._on_enter = on_enter
        window = tk.Toplevel(master, bg=BACKGROUND, padx=10, pady=8)
        self._window = window
        window.title(title)
        window.resizable(False, False)
        window.attributes("-topmost", True)
        tk.Label(window, text=title, bg=BACKGROUND, fg=TEXT, font=("", 9, "bold")).pack(anchor="w")
        self._entry = tk.Entry(
            window, bg=FIELD, fg=TEXT, insertbackground=TEXT, font=("", 11), width=16,
            relief="flat", highlightthickness=1, highlightcolor="#5dade2",
        )  # fmt: skip
        self._entry.insert(0, value)
        self._entry.select_range(0, "end")
        self._entry.icursor("end")
        self._entry.pack(fill="x", pady=4)
        self._note = tk.Label(
            window, text="Enter sets it, Esc cancels", bg=BACKGROUND, fg=DIM, font=("", 8),
            wraplength=260, justify="left",
        )  # fmt: skip
        self._note.pack(anchor="w")
        for key in ("<Return>", "<KP_Enter>"):
            window.bind(key, lambda _: self._enter())
        window.bind("<Escape>", lambda _: self.close())
        window.protocol("WM_DELETE_WINDOW", self.close)
        window.update_idletasks()
        if at is not None:
            x = min(at[0] + 12, window.winfo_screenwidth() - window.winfo_reqwidth() - 12)
            y = min(at[1] + 16, window.winfo_screenheight() - window.winfo_reqheight() - 60)
            window.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        window.lift()
        self._entry.focus_force()

    @property
    def open(self) -> bool:
        return self._window is not None

    def _enter(self) -> None:
        try:
            self._on_enter(self._entry.get())
        except ValueError as error:
            self._note.configure(text=str(error), fg=ERROR)
            self._entry.select_range(0, "end")
            return
        self.close()

    def close(self) -> None:
        if self._window is not None:
            window, self._window = self._window, None
            with contextlib.suppress(Exception):  # already gone with the floating window
                window.destroy()
