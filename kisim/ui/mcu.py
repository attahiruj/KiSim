"""A microcontroller's window: its program, a reset button and its serial monitor.

An ordinary window that stays above others. Closing only hides it: clicking the part on the
schematic shows it again. Built on the Tk root of kisim.ui.panel, so it runs in KiSim's main loop.
Without Tk it does nothing.
"""

from __future__ import annotations

import codecs
import contextlib
import shlex
import time
from collections.abc import Callable
from pathlib import Path

from kisim.mcu.firmware import SUFFIXES, FirmwareError
from kisim.mcu.program import Program
from kisim.mcu.sketch import SUFFIX

BACKGROUND = "#1e2226"
SCREEN = "#0b0f12"
TEXT = "#d8dee4"
DIM = "#7b8794"
BUTTON = "#353c43"
BUTTON_ON = "#4f6b84"
GOOD, BAD = "#5ee08a", "#ffb86b"
MOST_LINES = 5000  # kept in the serial monitor
UPDATE_EVERY = 0.05  # seconds
SETTLING = 0.5  # seconds for a window just shown to find its size
ENDINGS = {"New line": b"\n", "No line ending": b"", "CR and LF": b"\r\n"}
HINT = (
    "Choose an Arduino sketch (.ino), which KiSim compiles if you have the Arduino IDE 2 or"
    " arduino-cli, or a compiled program: .hex, .elf or .bin. KiSim loads it again whenever it"
    " changes."
)


class McuWindow:
    def __init__(
        self, master, reference: str, about: str, program: Program,
        choose: Callable[[Path], None], folder: Path,
    ):  # fmt: skip
        """`choose` runs another program, or raises FirmwareError. `folder` is where to look for
        the first one."""
        self._program, self._choose, self._folder = program, choose, folder
        self._reference = reference
        self._failed = ""  # why the file last chosen here was refused
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._updated = 0.0
        self._follow = True  # whether the serial monitor keeps its last line in view
        self._shown_at = 0.0
        self._loads = program.loads
        self._window = None
        if master is not None:
            self._build(master, about)

    def _build(self, master, about: str) -> None:
        import tkinter as tk

        self._window = window = tk.Toplevel(master, bg=BACKGROUND, padx=10, pady=10)
        window.withdraw()
        window.title(f"{self._reference} \u2014 KiSim microcontroller")
        window.geometry("620x460")
        window.minsize(420, 300)
        window.attributes("-topmost", True)
        window.protocol("WM_DELETE_WINDOW", self.hide)

        def button(parent, text, command):
            made = tk.Button(
                parent, text=text, command=command, bg=BUTTON, fg=TEXT, relief="flat",
                activebackground=BUTTON_ON, activeforeground=TEXT, highlightthickness=0,
                padx=10, pady=3,
            )  # fmt: skip
            made.pack(side="left", padx=(0, 6))
            return made

        top = tk.Frame(window, bg=BACKGROUND)
        top.pack(fill="x")
        self.load_button = button(top, "Load program\u2026", self._ask)
        self.reset_button = button(top, "Reset", self._reset)
        self.debug_button = button(top, "Debug", self._debug)
        tk.Label(top, text=about, bg=BACKGROUND, fg=DIM).pack(side="right")

        self._file = tk.Label(window, bg=BACKGROUND, fg=TEXT, anchor="w", justify="left")
        self._file.pack(fill="x", pady=(8, 0))
        self._state = tk.Label(window, bg=BACKGROUND, fg=DIM, anchor="w", justify="left")
        self._state.pack(fill="x", pady=(0, 8))
        for label in (self._file, self._state):
            label.bind("<Configure>", lambda e: e.widget.configure(wraplength=e.width - 4))

        self.command = tk.Entry(  # so that it can be copied
            window, state="readonly", readonlybackground=SCREEN, fg=TEXT, relief="flat",
            highlightthickness=0, font="TkFixedFont",
        )  # fmt: skip
        for event in ("<FocusIn>", "<ButtonRelease-1>"):  # all of it, as it may not fit
            self.command.bind(event, lambda _: self.command.select_range(0, "end"))
        self._command = ""

        bottom = tk.Frame(window, bg=BACKGROUND)
        bottom.pack(side="bottom", fill="x", pady=(8, 0))
        self.entry = tk.Entry(
            bottom, bg=SCREEN, fg=TEXT, insertbackground=TEXT, relief="flat",
            highlightthickness=1, highlightbackground=BUTTON, highlightcolor="#5dade2",
        )  # fmt: skip
        self.entry.pack(side="left", fill="x", expand=True, padx=(0, 6), ipady=3)
        for key in ("<Return>", "<KP_Enter>"):
            self.entry.bind(key, lambda _: self._send())
        button(bottom, "Send", self._send)
        self._ending = tk.StringVar(window, next(iter(ENDINGS)))
        menu = tk.OptionMenu(bottom, self._ending, *ENDINGS)
        menu.configure(
            bg=BUTTON, fg=TEXT, relief="flat", highlightthickness=0,
            activebackground=BUTTON_ON, activeforeground=TEXT,
        )  # fmt: skip
        menu.pack(side="left", padx=(0, 6))
        button(bottom, "Clear", self._clear)

        middle = tk.Frame(window, bg=BACKGROUND)
        middle.pack(fill="both", expand=True)
        scroll = tk.Scrollbar(middle)
        scroll.pack(side="right", fill="y")
        self._text = tk.Text(
            middle, bg=SCREEN, fg=TEXT, relief="flat", wrap="char", state="disabled",
            font="TkFixedFont", yscrollcommand=scroll.set, highlightthickness=0, padx=6, pady=4,
        )  # fmt: skip
        self._text.pack(side="left", fill="both", expand=True)
        scroll.configure(command=self._text.yview)
        self._text.bind("<Configure>", lambda _: self._settle())

    # --- For the main loop

    @property
    def visible(self) -> bool:
        return self._window is not None and self._window.state() != "withdrawn"

    def show(self) -> None:
        if self._window is not None:
            self._window.deiconify()
            self._window.lift()
            self._shown_at = time.monotonic()
            self._settle()

    def _settle(self) -> None:
        """Keep the last line in view while the window, just shown, finds its size."""
        if self._follow and time.monotonic() - self._shown_at < SETTLING:
            self._text.see("end")

    def hide(self) -> None:
        if self._window is not None:
            self._window.withdraw()

    def close(self) -> None:
        window, self._window = self._window, None
        if window is not None:
            with contextlib.suppress(Exception):  # already gone with the floating window
                window.destroy()

    def update(self, now: float) -> None:
        if self._window is None or now - self._updated < UPDATE_EVERY:
            return
        self._updated = now
        if self._program.loads != self._loads:
            self._loads, self._failed = self._program.loads, ""
        self._write(self._decoder.decode(self._program.received()))
        self._show_status()

    @property
    def serial(self) -> str:
        """All that the serial monitor shows."""
        return self._text.get("1.0", "end-1c")

    @property
    def status(self) -> str:
        return f"{self._file.cget('text')}\n{self._state.cget('text')}"

    # --- Inside

    def _show_status(self) -> None:
        program = self._program
        if program.path is None:
            file, state, color = "No program", HINT, DIM
        else:
            size = f"   {program.image.size:,} bytes" if program.image else ""
            file, state = f"{program.path.name}{size}", program.state
            if program.compiling:
                state = "Compiling\u2026"
            color = GOOD if state == "Running" else DIM
            if state.startswith(("Cannot", "Crashed")):
                color = BAD
        if error := self._failed or program.error:
            going_on = " The program it had goes on." if program.image else ""
            state, color = f"{error}.{going_on}", BAD
        if self._file.cget("text") != file:
            self._file.configure(text=file)
        if self._state.cget("text") != state:
            self._state.configure(text=state, fg=color)

        self._show_command()

    def _debug(self) -> None:
        try:
            self._program.debug(self._program.debugger is None)
        except OSError as error:
            self._failed = f"Cannot debug: {error.strerror}"
        self._show_status()

    def _show_command(self) -> None:
        """What to type to debug, while that is on."""
        server, symbols = self._program.debugger, self._program.symbols
        command = ""
        if server is not None:
            file = f"{shlex.quote(str(symbols))} " if symbols else ""
            command = f"avr-gdb {file}-ex 'target remote 127.0.0.1:{server.port}'"
        if command == self._command:
            return
        self._command = command
        self.debug_button.configure(bg=BUTTON_ON if command else BUTTON)
        self.command.configure(state="normal")
        self.command.delete(0, "end")
        self.command.insert(0, command)
        self.command.configure(state="readonly")
        if command:
            self.command.pack(fill="x", pady=(0, 8), ipady=3, after=self._state)
        else:
            self.command.pack_forget()

    def _ask(self) -> None:
        from tkinter import filedialog

        path = self._program.path
        found = filedialog.askopenfilename(
            parent=self._window,
            title=f"Program for {self._reference}",
            initialdir=str(path.parent if path and path.parent.is_dir() else self._folder),
            initialfile=path.name if path and path.exists() else "",
            filetypes=[
                ("Programs and sketches", " ".join(f"*{s}" for s in (*SUFFIXES, SUFFIX))),
                ("All files", "*"),
            ],
        )
        if found:
            self.load(Path(found))

    def load(self, path: Path) -> None:
        try:
            self._choose(path)
            self._failed = ""
        except FirmwareError as error:
            self._failed = f"Cannot use {path.name}: {error}"
        self._loads = self._program.loads

    def _reset(self) -> None:
        self._program.reset()

    def _send(self) -> None:
        self._program.send(self.entry.get().encode() + ENDINGS[self._ending.get()])
        self.entry.delete(0, "end")

    def _write(self, text: str) -> None:
        if not text:
            return
        if self.visible:
            self._follow = self._text.yview()[1] >= 0.999  # else the user reads further up
        self._text.configure(state="normal")
        self._text.insert("end", text.replace("\r", "").replace("\0", ""))
        lines = int(self._text.index("end-1c").split(".")[0])
        if lines > MOST_LINES:
            self._text.delete("1.0", f"{lines - MOST_LINES + 1}.0")
        self._text.configure(state="disabled")
        if self._follow:
            self._text.see("end")

    def _clear(self) -> None:
        self._text.configure(state="normal")
        self._text.delete("1.0", "end")
        self._text.configure(state="disabled")
