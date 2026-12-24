"""A small window to set a part's value in, opened by double-clicking the value beside it.

The field holds only a number. Its unit stands beside it, its limits under it, and − and + step it
as the part's own buttons do. Enter sets the value; Esc or closing the window leaves it. What
cannot be set is explained as it is typed, and can be corrected. The window is KiSim's own, as
KiCad's field editor would change the schematic for good.
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable

from kisim.circuit.quantity import Quantity

BACKGROUND = "#303030"
FIELD = "#222222"
BUTTON = "#454545"
BUTTON_ON = "#5a5a5a"
TEXT = "#f0f0f0"
DIM = "#a0a0a0"
EDGE = "#5dade2"
ERROR = "#ffb86b"


class ValueEntry:
    def __init__(
        self, master, title: str, quantity: Quantity, value: float,
        on_enter: Callable[[float], object], at: tuple[int, int] | None = None,
    ):  # fmt: skip
        """Opens on the Tk `master`, just below the screen point `at`. `on_enter` gets the value,
        always within the quantity's limits."""
        import tkinter as tk

        self._on_enter, self._quantity = on_enter, quantity
        number, self.unit = quantity.shown(value)
        self.limits = f"From {quantity.limits(self.unit)}"
        window = tk.Toplevel(master, bg=BACKGROUND, padx=12, pady=10)
        self._window = window
        window.withdraw()  # until it is where it belongs
        window.title(title)
        window.resizable(False, False)
        window.attributes("-topmost", True)
        tk.Label(window, text=title, bg=BACKGROUND, fg=TEXT, font=("", 9, "bold")).pack(anchor="w")

        row = tk.Frame(window, bg=BACKGROUND)
        row.pack(fill="x", pady=(6, 4))

        def button(text, by):
            made = tk.Label(row, text=text, bg=BUTTON, fg=TEXT, font=("", 12, "bold"), width=2,
                            cursor="hand2")  # fmt: skip
            made.bind("<Button-1>", lambda _: self.step(by))
            made.bind("<Enter>", lambda _: made.configure(bg=BUTTON_ON))
            made.bind("<Leave>", lambda _: made.configure(bg=BUTTON))
            return made

        button("\u2212", -1).pack(side="left", fill="y")
        self._text = tk.StringVar(window, number)
        self.entry = tk.Entry(
            row, textvariable=self._text, bg=FIELD, fg=TEXT, insertbackground=TEXT, font=("", 12),
            width=9, justify="right", relief="flat", highlightthickness=1,
            highlightbackground=BUTTON, highlightcolor=EDGE,
        )  # fmt: skip
        self.entry.pack(side="left", padx=(6, 4), ipady=3)
        tk.Label(row, text=self.unit, bg=BACKGROUND, fg=TEXT, font=("", 12), anchor="w").pack(
            side="left", padx=(0, 8)
        )
        button("+", 1).pack(side="left", fill="y")

        self._note = tk.Label(
            window, text=self.limits, bg=BACKGROUND, fg=DIM, font=("", 9), wraplength=260,
            justify="left",
        )  # fmt: skip
        self._note.pack(anchor="w")
        tk.Label(window, text="Enter sets it, Esc cancels", bg=BACKGROUND, fg=DIM,
                 font=("", 8)).pack(anchor="w")  # fmt: skip
        self._text.trace_add("write", lambda *_: self._check())
        for key in ("<Return>", "<KP_Enter>"):
            window.bind(key, lambda _: self._enter())
        window.bind("<Escape>", lambda _: self.close())
        window.bind("<Up>", lambda _: self.step(1))
        window.bind("<Down>", lambda _: self.step(-1))
        window.bind("<Button-4>", lambda _: self.step(1))
        window.bind("<Button-5>", lambda _: self.step(-1))
        window.bind("<MouseWheel>", lambda e: self.step(1 if e.delta > 0 else -1))
        window.protocol("WM_DELETE_WINDOW", self.close)
        window.update_idletasks()
        if at is not None:
            x = min(at[0] + 12, window.winfo_screenwidth() - window.winfo_reqwidth() - 12)
            y = min(at[1] + 16, window.winfo_screenheight() - window.winfo_reqheight() - 60)
            window.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        window.deiconify()
        window.lift()
        self._select()
        self.entry.focus_force()

    @property
    def open(self) -> bool:
        return self._window is not None

    @property
    def note(self) -> str:
        """What stands under the field: the limits, or what is wrong with the text."""
        return self._note.cget("text")

    def step(self, by: int) -> None:
        """Move the number a step up or down, within the limits. Enter still sets it."""
        try:
            value = self._quantity.read(self._text.get(), self.unit)
        except ValueError:
            return  # the note says what is wrong
        self._text.set(self._quantity.number(self._quantity.moved(value, by), self.unit))
        self._select()

    def _select(self) -> None:
        self.entry.select_range(0, "end")
        self.entry.icursor("end")

    def _check(self) -> float | None:
        """The value typed so far, or None, saying why under the field."""
        text = self._text.get()
        try:
            value = self._quantity.read(text, self.unit)
        except ValueError as error:
            # A field being emptied or begun is not wrong yet
            begun = text.strip() in ("", "-", "+", "\u2212", ".", "-.")
            self._say(self.limits if begun else str(error), DIM if begun else ERROR)
            return None
        self._say(self.limits, DIM)
        return value

    def _say(self, text: str, color: str) -> None:
        self._note.configure(text=text, fg=color)

    def _enter(self) -> None:
        value = self._check()
        if value is None:
            if self._text.get().strip():
                self._select()
            self._say(self.note, ERROR)
            return
        self._on_enter(value)
        self.close()

    def close(self) -> None:
        if self._window is not None:
            window, self._window = self._window, None
            with contextlib.suppress(Exception):  # already gone with the floating window
                window.destroy()
