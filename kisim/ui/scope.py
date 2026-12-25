"""The oscilloscope's window: a screen with up to 8 channels and the knobs of a bench scope.

It is an ordinary window, so the desktop gives it minimize, maximize and close buttons. Closing
only hides it: clicking the scope's symbol on the schematic shows it again. It stays above other
windows unless its pin is turned off. What it shows comes from kisim.scope; this module only
draws it and turns clicks, drags and keys into settings.

Most settings can be changed on the screen itself, where their effect shows:

- the wheel zooms the time base around the pointer, Ctrl+wheel the selected channel's volts per
  division, and Shift+wheel pans through time;
- dragging pans: across through time, up and down the selected channel (in XY mode, the first
  channel across and the second up and down). A double click brings the screen back to the
  trigger;
- each channel's marker at the left edge, the trigger level's at the right edge, the trigger's
  at the top and the cursors can be dragged. The pointer changes over them, and the line under
  the screen says what a drag there does.

Every button explains itself in a tooltip, most have a key, and "?" lists them all. A value
between - and + buttons can be clicked and typed, such as "2.5 V" or "200 us".

Its channels are the scope's wired inputs, A to D, or the probes on the schematic (see
kisim.scope.channels). Each has a row in the channel list: clicking it selects the channel, for
the controls below the list; its dot shows or hides it.

Built on the Tk root of kisim.ui.panel, so it runs in KiSim's main loop. Without Tk it does
nothing.
"""

from __future__ import annotations

import contextlib
import csv
import math
import time
from collections.abc import Callable, Sequence
from dataclasses import replace

from kisim.circuit.quantity import Quantity
from kisim.circuit.units import setting, si
from kisim.scope import analysis
from kisim.scope.analysis import DIVISIONS_X, DIVISIONS_Y, TIME_PER_DIV, VOLTS_PER_DIV
from kisim.scope.capture import Record
from kisim.scope.channels import Source
from kisim.scope.display import MATH, STOPPED, Display, Frame, math_label
from kisim.scope.settings import COUPLINGS, MATHS, TRIGGER_MODES, Settings

FRAME_INTERVAL = 0.04  # seconds between redraws at most
SETTLE_MS = 400  # a change is saved, and may restart the simulation, once this long passes quietly
CURSOR_GRAB = 10  # pixels from a cursor within which a drag moves it rather than panning
HANDLE_GRAB = 10  # pixels from a marker on the screen's edge within which a drag moves it
MEASURE_INTERVAL = 0.25  # seconds between updates of the measurements
TOOLTIP_MS = 500  # how long the pointer rests on a control before its tooltip shows
LEVEL_LINE_SECONDS = 1.5  # how long the trigger level's line stays after a change
NOTE_SECONDS = 4.0  # how long a note under the screen stays
MARGIN = (24, 72)  # pixels a new window keeps from the screen's right and lower edges
DEFAULT_SIZE = (900, 620)  # at most; the controls may need more height

BACKGROUND = "#1e2226"
PANEL = "#272c31"
SCREEN = "#0b0f12"
GRID = "#253038"
AXES = "#3a4954"
TEXT = "#d8dee4"
DIM = "#7b8794"
BUTTON = "#353c43"
BUTTON_ON = "#4f6b84"
PALETTE = ("#f5d547", "#4fc3f7", "#ef6fd0", "#5ee08a", "#ff6b6b", "#a78bfa", "#2dd4bf", "#c0ca33")
MATH_COLOR = "#ff9f43"
TRIGGER_COLOR = "#f0f0f0"
SELECTED = "#3d4650"
SOURCES_PER_ROW = 4
TABLE_ROWS = 5  # measurement rows in view; more scroll
CURSOR = "#c8c8c8"
TIP_BACKGROUND = "#f4f4ef"
STATUS_COLORS = {"Trig'd": "#5ee08a", "Auto": "#f5d547", "Roll": "#4fc3f7"}
STATUS_TIPS = {
    "Trig'd": "Triggered: the screen is lined up on the trigger, so the trace stands still.",
    "Auto": "No trigger found, so the screen runs free. Set the level within the signal,\n"
    "or press Autoset.",
    "Roll": "The time base is slow, so the trace rolls across the screen.",
    "Waiting": "Waiting for a trigger. The last screen stays until one comes.",
    STOPPED: "Held. The screen can still be zoomed and panned. Press Run to go on.",
}
FONT = ("", 9)
BOLD = ("", 9, "bold")
MONO = ("TkFixedFont", 9)
SMALL = ("", 8)
MEASURES = ("Vpp", "Vrms", "Mean", "Max", "Min", "Freq", "Duty")
CURSOR_COLUMNS = ("@ 1", "@ 2", "\u0394V")  # with the cursors on: each trace at both, and between

# What the steppers set. The trigger level reaches as far as the largest V/div can show
TIME = Quantity("time per division", "s", 1e-3, TIME_PER_DIV[0], TIME_PER_DIV[-1], prefixed=True)
DELAY = Quantity("offset", "s", 0.0, 0.0, 0.0, prefixed=True)  # its limits follow the time base
LEVEL_LIMIT = VOLTS_PER_DIV[-1] * DIVISIONS_Y
LEVEL = Quantity("trigger level", "V", 0.0, -LEVEL_LIMIT, LEVEL_LIMIT, prefixed=True)
TRIGGER_AT = Quantity("trigger position", "%", 50.0, 0.0, 100.0)
VOLTS = Quantity("volts per division", "V", 1.0, VOLTS_PER_DIV[0], VOLTS_PER_DIV[-1], prefixed=True)
POSITION = Quantity("position", "div", 0.0, -DIVISIONS_Y / 2, DIVISIONS_Y / 2)

HINT = (
    "Wheel: zoom    Ctrl+wheel: volts    Drag: pan    Drag the edge markers    Double-click:"
    " recentre    ?: help"
)
HINTS = {
    "level": "Drag up or down to set the trigger level",
    "trigger": "Drag across to move where the trigger sits on the screen",
    "ground": "Drag up or down to move {}. A drag also selects it",
    "cursor": "Drag to move cursor {}",
}
POINTERS = {
    "level": "sb_v_double_arrow",
    "ground": "sb_v_double_arrow",
    "trigger": "sb_h_double_arrow",
    "cursor": "sb_h_double_arrow",
}
HELP = (
    ("ON THE SCREEN", ""),
    ("Wheel", "zoom time around the pointer"),
    ("Ctrl + wheel", "zoom the selected channel's volts"),
    ("Shift + wheel", "pan through time"),
    ("Drag", "pan through time, move the selected channel"),
    ("Double-click", "back to the trigger"),
    ("\u25b6 at the left edge", "drag to move that channel up or down"),
    ("\u25c0 at the right edge", "drag to set the trigger level"),
    ("\u25bc at the top", "drag to move the trigger across"),
    ("Cursor lines", "drag to measure between two times"),
    ("", ""),
    ("IN THE CONTROLS", ""),
    ("A number", "click to type it; its limits show under the screen"),
    ("A channel's row", "select it; its dot shows or hides it"),
    ("", ""),
    ("KEYS", ""),
    ("Space   S   A", "run or stop, single shot, autoset"),
    ("C   X   M", "cursors, XY, next math"),
    ("1 to 8   H", "select a channel, hide or show it"),
    ("\u2190 \u2192   + \u2212", "pan, zoom time"),
    ("\u2191 \u2193   PgUp PgDn", "move, zoom the selected channel"),
    ("0 or Home", "back to the trigger"),
    ("? or F1", "show or hide this help"),
)


def nearest(steps: Sequence[float], value: float) -> float:
    """The step closest to `value` on a log scale, such as 2 ms for 1.7 ms."""
    if not value > 0:
        raise ValueError(value)
    return min(steps, key=lambda step: abs(math.log(step / value)))


def _clamp(value: float, low: float, high: float) -> float:
    return min(max(value, low), high)


class _Tooltip:
    """A note that shows under a widget when the pointer rests on it. `text` may be a function,
    for a note that changes."""

    def __init__(self, tk, widget, text: str | Callable[[], str]):
        self._tk, self._widget, self._text = tk, widget, text
        self._timer = None
        self._tip = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<Button-1>", self._hide, add="+")

    def _schedule(self, _event=None) -> None:
        self._cancel()
        self._timer = self._widget.after(TOOLTIP_MS, self._show)

    def _cancel(self) -> None:
        if self._timer is not None:
            with contextlib.suppress(Exception):
                self._widget.after_cancel(self._timer)
            self._timer = None

    def _show(self) -> None:
        self._timer = None
        text = self._text() if callable(self._text) else self._text
        if not text:
            return
        tk = self._tk
        with contextlib.suppress(Exception):  # the window went while waiting
            tip = tk.Toplevel(self._widget)
            tip.wm_overrideredirect(True)
            with contextlib.suppress(tk.TclError):
                tip.attributes("-topmost", True)
            tk.Label(
                tip, text=text, bg=TIP_BACKGROUND, fg=BACKGROUND, font=FONT, justify="left",
                padx=7, pady=4, relief="solid", bd=1, wraplength=360,
            ).pack()  # fmt: skip
            x = self._widget.winfo_rootx() + 6
            y = self._widget.winfo_rooty() + self._widget.winfo_height() + 4
            tip.geometry(f"+{x}+{y}")
            self._tip = tip

    def _hide(self, _event=None) -> None:
        self._cancel()
        if self._tip is not None:
            with contextlib.suppress(Exception):
                self._tip.destroy()
            self._tip = None


class ScopeWindow:
    def __init__(
        self,
        master,
        title: str,
        channels: list[Source] | dict[str, str],
        settings: Settings,
        record: Callable[[float], Record],
        clock: Callable[[], float],
        status: Callable[[], str],
        on_change: Callable[[Settings], None],
        probes: bool = False,
    ):
        """A window on the Tk `master`, for its `channels` in order, or for inputs and their
        nets, such as {"A": "OUT"}.

        `record(since)` gives what was recorded from a simulated time on, `clock()` the latest
        simulated time, and `status()` a note on the simulation, such as its speed. `on_change`
        runs when the user changes a setting, and when the window closes. `probes` says the
        channels are the schematic's probes rather than the scope's inputs.
        """
        self.settings = settings
        if isinstance(channels, dict):
            channels = [Source(name, net) for name, net in channels.items()]
        self._sources = {source.name: source for source in channels}
        self.display = Display({source.name: (source.plus, source.minus) for source in channels})
        self._colors = {name: PALETTE[i % len(PALETTE)] for i, name in enumerate(self._sources)}
        self._colors[MATH] = MATH_COLOR
        self._selected = next(iter(self._sources), None)
        # Channels nobody has set yet, with the scale they have been given: see _fit_new()
        self._new = {
            name: settings.channels[name].volts_per_div
            for name in self._sources
            if name not in settings.channels
        }
        self._probes = probes
        self._record, self._clock, self._status = record, clock, status
        self._on_change = on_change
        self._window = None
        self._last_draw = self._last_measure = 0.0
        self._drawn_at: float | None = None
        self._dragging: tuple[str, object] | None = None  # the marker being dragged
        self._hovering: tuple[str, object] | None = None  # the marker under the pointer
        self._panning: tuple[int, int] | None = None  # where the last drag event was
        self._pending = None  # the Tk timer that will pass a change on
        self._pointer: tuple[int, int] | None = None
        self._pinned = True  # above other windows; Tk cannot tell until the window shows
        self._size = (1, 1)
        self._traces: dict[str, int] = {}
        self._widgets: dict[str, object] = {}
        self._channel_rows: dict[str, tuple] = {}
        self._level_until = 0.0  # the trigger level's line shows until then
        self._note_until = 0.0  # a note replaces the hint under the screen until then
        self._prompt = ""  # replaces that hint while a number is being typed
        self._finish_edit: Callable[[bool], None] | None = None  # ends that
        self._help = None  # the window listing the controls, while it shows
        self._scale = 1.0  # how much larger than usual the fonts are, in pixels
        self._math_choice = None
        if master is None:
            return
        try:
            import tkinter as tk

            self._tk = tk
            self._open(master, title)
        except Exception:  # noqa: BLE001 - no display or Tk refused: run without the window
            self._window = None

    # --- Public

    @property
    def visible(self) -> bool:
        if self._window is None:
            return False
        try:
            return self._window.state() == "normal"
        except Exception:  # noqa: BLE001
            return False

    def show(self) -> None:
        if self._window is not None:
            self._window.deiconify()
            self._window.lift()

    def hide(self) -> None:
        if self._window is not None:
            self._save_geometry()
            self._toggle_help(False)
            self._window.withdraw()
            self._flush()

    def close(self) -> None:
        if self._window is not None:
            self._save_geometry()
            with contextlib.suppress(Exception):  # already gone with Tk
                if self._pending is not None:
                    self._window.after_cancel(self._pending)
                self._window.destroy()
            self._window = None
        self._pending = None
        self._on_change(self.settings)

    def history(self) -> float:
        """Seconds of recording this scope needs kept."""
        return self.display.kept(self.settings)

    def update(self, now: float) -> None:
        """Redraw if it is time to. `now` is time.monotonic(). Tk itself runs in the panel's
        update, so call this just before."""
        if not self.visible or now - self._last_draw < FRAME_INTERVAL:
            return
        clock = self._clock()
        if clock == self._drawn_at and self.settings.running:
            return  # nothing new
        self._last_draw = now
        self._drawn_at = clock
        span = self.settings.time_per_div * DIVISIONS_X
        record = self._record(self.display.since(self.settings, clock))
        was_running = self.settings.running
        frame = self.display.update(record, self.settings)
        if was_running and not self.settings.running:
            self._hold()  # a single shot has triggered
            frame = self.display.frame
            self._refresh_controls()
        self._fit_new(frame)
        self._draw(frame, span)
        if now - self._last_measure >= MEASURE_INTERVAL:
            self._last_measure = now
            self._measure(frame)
        self._show_status()

    def _fit_new(self, frame: Frame | None) -> None:
        """Give channels larger scales until their traces fit the screen, as long as the user has
        not set them: a trace that starts off the screen looks like no trace at all."""
        changed = False
        for name, given in list(self._new.items()):
            channel = self.settings.channels[name]
            if (channel.volts_per_div, channel.position) != (given, 0.0):
                del self._new[name]  # the user's own from now on
                continue
            values = frame.shown.get(name) if frame else None
            if not values:
                continue
            highest = max(max(values), -min(values))
            if highest > given * DIVISIONS_Y / 2:
                fitting = analysis.step_up(VOLTS_PER_DIV, highest / (DIVISIONS_Y / 2 - 0.5))
                if fitting != given:
                    self._new[name] = channel.volts_per_div = fitting
                    changed = True
        if changed:
            self._refresh_controls()

    # --- Building the window

    def _open(self, master, title: str) -> None:
        tk = self._tk
        window = tk.Toplevel(master, bg=BACKGROUND)
        self._window = window
        window.title(title)
        window.minsize(760, 460)
        window.protocol("WM_DELETE_WINDOW", self.hide)
        window.attributes("-topmost", True)
        # On a high-density screen the fonts are larger in pixels, and so is the window
        line = int(window.tk.call("font", "metrics", FONT, "-linespace"))
        self._scale = max(line / 16, 1.0)
        default = [round(size * self._scale) for size in DEFAULT_SIZE]
        geometry = self.settings.geometry or f"{default[0]}x{default[1]}"
        try:
            window.geometry(geometry)
        except tk.TclError:
            window.geometry(f"{default[0]}x{default[1]}")

        # The screen, the hint under it and the measurements share the left column; the
        # controls have the right one to themselves, so neither crowds the other out
        window.columnconfigure(0, weight=1)
        window.rowconfigure(1, weight=1)
        top = self._build_top(window)
        top.grid(row=0, column=0, columnspan=2, sticky="ew")
        self._canvas = tk.Canvas(
            window, bg=SCREEN, highlightthickness=1, highlightbackground=AXES, width=600,
            height=360, cursor="crosshair", takefocus=1,
        )  # fmt: skip
        self._canvas.grid(row=1, column=0, sticky="nsew", padx=(8, 4))
        controls = self._build_controls(window)
        controls.grid(row=1, column=1, rowspan=3, sticky="n", padx=(4, 8))
        self._hint = tk.Label(window, text=HINT, bg=BACKGROUND, fg=DIM, font=SMALL, anchor="w")
        self._hint.grid(row=2, column=0, sticky="ew", padx=10, pady=(2, 0))
        self._build_measurements(window).grid(
            row=3, column=0, sticky="ew", padx=(8, 4), pady=(4, 8)
        )

        canvas = self._canvas
        canvas.bind("<Configure>", self._resized)
        canvas.bind("<Button-1>", self._press)
        canvas.bind("<B1-Motion>", self._drag)
        canvas.bind("<ButtonRelease-1>", self._release)
        canvas.bind("<Double-Button-1>", lambda _: self._recentre())
        canvas.bind("<Motion>", self._hover)
        canvas.bind("<Leave>", lambda _: self._hover(None))
        for sequence, by in (("<Button-4>", -1), ("<Button-5>", 1)):  # X11 mouse wheel
            canvas.bind(sequence, lambda e, by=by: self._wheel(e, by))
        canvas.bind("<MouseWheel>", lambda e: self._wheel(e, -1 if e.delta > 0 else 1))
        window.bind("<KeyPress>", self._key)
        for name in (*self.display.names, MATH):
            self._traces[name] = canvas.create_line(
                0, 0, 0, 0, fill=self._colors[name], width=1.5, tags="trace"
            )
        self._refresh_controls()
        window.update_idletasks()
        top_height = top.winfo_reqheight()
        controls_height = controls.winfo_reqheight() + 16
        width = max(default[0], controls.winfo_reqwidth() + round(560 * self._scale))
        height = max(default[1], top_height + controls_height)
        width = min(width, round(window.winfo_screenwidth() * 0.9))
        height = min(height, round(window.winfo_screenheight() * 0.9))
        window.minsize(
            controls.winfo_reqwidth() + round(400 * self._scale), top_height + controls_height
        )
        if not self.settings.geometry:
            # In the lower right corner, where it covers the least of the schematic
            x = max(window.winfo_vrootwidth() - width - MARGIN[0], 0)
            y = max(window.winfo_vrootheight() - height - MARGIN[1], 0)
            window.geometry(f"{width}x{height}+{x}+{y}")
        canvas.focus_set()

    def _button(self, parent, text, command, width=None, tip=None, **options):
        tk = self._tk
        button = tk.Label(
            parent, text=text, bg=BUTTON, fg=options.pop("fg", TEXT), font=options.pop("font", FONT),
            padx=6, pady=3, cursor="hand2", width=width or 0, **options,
        )  # fmt: skip

        def pressed(_event) -> None:
            self._end_edit()  # as clicking a button does not take the focus from the field
            command()

        button.bind("<Button-1>", pressed)
        button.bind("<Enter>", lambda _: button.configure(relief="raised"), add="+")
        button.bind("<Leave>", lambda _: button.configure(relief="flat"), add="+")
        if tip:
            _Tooltip(tk, button, tip)
        return button

    def _segments(self, parent, key: str, choices, command, width=None) -> None:
        """Buttons side by side, of which one is chosen, such as the trigger's modes. `choices`
        are (value, text, tip); each button is self._widgets[f"{key}_{value}"]."""
        for value, text, tip in choices:
            button = self._button(parent, text, lambda v=value: command(v), width=width, tip=tip)
            button.pack(side="left", padx=(0, 2))
            self._widgets[f"{key}_{value}"] = button

    def _section(self, parent, title):
        tk = self._tk
        frame = tk.Frame(parent, bg=PANEL, padx=8, pady=6)
        tk.Label(frame, text=title, bg=PANEL, fg=DIM, font=BOLD).pack(anchor="w")
        return frame

    def _stepper(self, parent, key: str, on_step, tip: str):
        """The control for what _knob(key) gives: its number and unit between - and + buttons. The
        mouse wheel over it steps it too, and a click on the number lets it be typed."""
        tk = self._tk
        row = tk.Frame(parent, bg=PANEL)
        self._button(row, "\u2212", lambda: on_step(-1), width=2, tip="Step down").pack(side="left")
        cell = tk.Frame(row, bg=SCREEN, cursor="xterm")
        cell.pack(side="left", padx=2, fill="y")
        number = tk.Label(cell, bg=SCREEN, fg=TEXT, font=MONO, width=7, anchor="e", padx=0)
        number.pack(side="left")
        unit = tk.Label(cell, bg=SCREEN, fg=DIM, font=MONO, width=4, anchor="w", padx=2)
        unit.pack(side="left")
        self._button(row, "+", lambda: on_step(1), width=2, tip="Step up").pack(side="left")
        for widget in (row, cell, number, unit):
            widget.bind("<Button-4>", lambda _: on_step(1))
            widget.bind("<Button-5>", lambda _: on_step(-1))
            widget.bind("<MouseWheel>", lambda e: on_step(1 if e.delta > 0 else -1))
        about = f"{tip}\n\nClick to type a number. The wheel steps it."
        for widget in (cell, number, unit):
            widget.bind("<Button-1>", lambda _: self._edit(key))
            _Tooltip(tk, widget, lambda: "" if self._finish_edit else about)  # not over the typing
        self._widgets[key], self._widgets[f"{key}_unit"] = number, unit
        return row

    def _knob(self, key: str) -> tuple[Quantity, float, Callable[[float], None]] | None:
        """What a stepper sets, its value now, and what sets it to a typed one. None for a
        channel's without a channel."""
        s = self.settings
        channel = s.channels[self._selected] if self._selected is not None else None
        if key == "time":
            return TIME, s.time_per_div, self._enter_time
        if key == "delay":
            most = self.display.most_delay(s)
            return replace(DELAY, low=-most, high=most), s.delay, self._enter_delay
        if key == "level":
            return LEVEL, s.trigger_level, self._enter_level
        if key == "trigger_at":
            return TRIGGER_AT, s.trigger_at * 100, self._enter_trigger_at
        if channel is None:
            return None
        if key == "volts":
            return VOLTS, channel.volts_per_div, self._enter_volts
        return POSITION, channel.position, self._enter_position

    def _show_knob(self, key: str) -> None:
        knob = self._knob(key)
        if knob is None:
            return
        quantity, value, _ = knob
        number, unit = quantity.shown(value)
        self._widgets[key].configure(text=number)
        self._widgets[f"{key}_unit"].configure(text=unit)

    def _edit(self, key: str) -> None:
        """Type over a stepper's number, its unit staying beside it and its limits under the
        screen: Enter or leaving it sets it, Esc puts it back."""
        self._end_edit()
        knob = self._knob(key)
        if knob is None:
            return
        tk = self._tk
        label, unit = self._widgets[key], self._widgets[f"{key}_unit"].cget("text")
        quantity, _, on_enter = knob
        entry = tk.Entry(
            label.master, bg=SCREEN, fg=TEXT, insertbackground=TEXT, font=MONO, justify="right",
            relief="flat", highlightthickness=1, highlightcolor=BUTTON_ON, width=label["width"],
        )  # fmt: skip
        before = label.cget("text")
        entry.insert(0, before)
        entry.select_range(0, "end")
        entry.place(in_=label, x=0, y=0, relwidth=1, relheight=1)
        entry.focus_set()
        limits = f"{quantity.name[:1].upper()}{quantity.name[1:]}: from {quantity.limits(unit)}."
        self._prompt = f"{limits} Enter sets it, Esc puts it back."
        self._note_until = 0.0
        self._show_hint()
        done = []

        def finish(commit: bool, stay: bool = False) -> None:
            if done:
                return
            text, problem = entry.get().strip(), ""
            if commit and text and text != before:
                try:
                    value = quantity.read(text, unit)
                except ValueError as error:
                    problem = str(error)
            if problem and stay:
                entry.select_range(0, "end")
                self._note(problem)
                return
            done.append(True)
            self._prompt, self._finish_edit = "", None
            entry.destroy()
            self._canvas.focus_set()
            self._show_hint()
            if problem:
                self._note(problem)
            elif commit and text and text != before:
                on_enter(value)

        self._finish_edit = finish
        entry.bind("<Return>", lambda _: finish(True, stay=True))
        entry.bind("<KP_Enter>", lambda _: finish(True, stay=True))
        entry.bind("<Escape>", lambda _: finish(False))
        entry.bind("<FocusOut>", lambda _: finish(True))

    def _end_edit(self) -> None:
        """Set what is being typed, if anything is."""
        if self._finish_edit is not None:
            self._finish_edit(True)

    def _build_top(self, window):
        tk = self._tk
        bar = tk.Frame(window, bg=BACKGROUND, padx=8, pady=6)
        run = self._button(
            bar, "", self._toggle_run, width=7, font=BOLD,
            tip="Run, or hold the screen (Space).\nA held screen can still be zoomed and panned.",
        )  # fmt: skip
        run.pack(side="left")
        self._widgets["run"] = run
        self._widgets["single_shot"] = self._button(
            bar, "Single", self._single, tip="Wait for one trigger, capture it and hold (S)"
        )
        self._widgets["single_shot"].pack(side="left", padx=(6, 0))
        self._button(
            bar, "Autoset", self._autoset,
            tip="Fit every shown channel, the time base and the trigger to the signals (A)",
        ).pack(side="left", padx=(6, 0))  # fmt: skip
        status = tk.Label(bar, text="", bg=BACKGROUND, fg=TEXT, font=BOLD, width=10, anchor="w")
        status.pack(side="left", padx=(14, 0))
        _Tooltip(tk, status, lambda: STATUS_TIPS.get(self._status_text(), ""))
        self._widgets["status"] = status

        self._widgets["help"] = self._button(
            bar, "?", lambda: self._toggle_help(), width=2, font=BOLD,
            tip="Mouse and keyboard controls (? or F1)",
        )  # fmt: skip
        self._widgets["help"].pack(side="right")
        self._widgets["pin"] = self._button(
            bar, "On top", self._toggle_pin,
            tip="Keep this window above KiCad. Turn off to let it go behind.",
        )  # fmt: skip
        self._widgets["pin"].pack(side="right", padx=(0, 4))
        self._button(
            bar, "Export CSV", self._export, tip="Save what the screen shows as a CSV file"
        ).pack(side="right", padx=(0, 14))
        self._widgets["cursors"] = self._button(
            bar, "Cursors", self._toggle_cursors,
            tip="Two time cursors, to measure \u0394t, frequency and each trace's\n"
            "voltage at both. Drag their lines on the screen (C).",
        )  # fmt: skip
        self._widgets["cursors"].pack(side="right", padx=(0, 4))
        self._widgets["xy"] = self._button(
            bar, "XY", self._toggle_xy,
            tip=lambda: (
                f"Plot {self._pair()[1]} against {self._pair()[0]}, such as for Lissajous"
                " figures (X)" if self._pair() else "XY needs two channels"
            ),
        )  # fmt: skip
        self._widgets["xy"].pack(side="right", padx=(0, 4))
        self._widgets["math"] = self._button(
            bar, "", self._math_menu,
            tip=lambda: (
                f"Add a trace of {self._pair()[0]} plus, minus or times {self._pair()[1]} (M)"
                if self._pair() else "Math needs two channels"
            ),
        )  # fmt: skip
        self._widgets["math"].pack(side="right", padx=(0, 4))
        return bar

    def _build_measurements(self, window):
        """A table: one row per trace shown, one column per measurement, and with the cursors
        on, each trace at both cursors. Beyond TABLE_ROWS rows, the rows scroll under a fixed
        heading."""
        tk = self._tk
        outer = tk.Frame(window, bg=PANEL, padx=8, pady=4)
        outer.columnconfigure(0, weight=1)
        heading = tk.Frame(outer, bg=PANEL)
        heading.grid(row=0, column=0, sticky="ew")
        self._rows = tk.Canvas(outer, bg=PANEL, highlightthickness=0, height=1)
        self._rows.grid(row=1, column=0, sticky="ew")
        scrollbar = tk.Scrollbar(
            outer, orient="vertical", command=self._rows.yview, width=10,
            bg=BUTTON, troughcolor=PANEL, highlightthickness=0, bd=0,
        )  # fmt: skip
        self._rows.configure(yscrollcommand=scrollbar.set)
        self._scrollbar = scrollbar
        body = tk.Frame(self._rows, bg=PANEL)
        inside = self._rows.create_window(0, 0, window=body, anchor="nw")
        self._rows.bind("<Configure>", lambda e: self._rows.itemconfigure(inside, width=e.width))
        body.bind(
            "<Configure>", lambda _: self._rows.configure(scrollregion=self._rows.bbox("all"))
        )
        for widget in (self._rows, body):
            widget.bind("<Button-4>", lambda _: self._rows.yview_scroll(-1, "units"))
            widget.bind("<Button-5>", lambda _: self._rows.yview_scroll(1, "units"))
            widget.bind("<MouseWheel>", lambda e: self._rows.yview_scroll(-e.delta // 120, "units"))

        # The heading and the rows share column widths, so their columns line up: the first
        # fits the longest trace name, and the rest share what is left evenly
        columns = (*MEASURES, *CURSOR_COLUMNS)
        names = [*self.display.names, math_label("A-B", self.display.names)]
        first = max(self._text_width(BOLD, name) for name in names) + 12
        self._table_grids = (heading, body)
        for grid in (heading, body):
            grid.columnconfigure(0, minsize=first)
            for column in range(1, len(columns) + 1):
                grid.columnconfigure(column, weight=1, uniform="measure")
        tk.Label(heading, text="", bg=PANEL, font=BOLD).grid(row=0, column=0)
        self._headings = []
        for column, name in enumerate(columns, start=1):
            color = CURSOR if name in CURSOR_COLUMNS else DIM
            label = tk.Label(heading, text=name, bg=PANEL, fg=color, font=BOLD, anchor="e")
            label.grid(row=0, column=column, sticky="e", padx=4)
            self._headings.append(label)
        self._cells = {}
        for row, name in enumerate((*self.display.names, MATH)):
            label = tk.Label(body, text="", bg=PANEL, fg=self._colors[name], font=BOLD, anchor="w")
            label.grid(row=row, column=0, sticky="w")
            cells = [label]
            for column in range(1, len(columns) + 1):
                cell = tk.Label(body, text="", bg=PANEL, fg=TEXT, font=FONT, anchor="e")
                cell.grid(row=row, column=column, sticky="e", padx=4)
                cells.append(cell)
            self._cells[name] = cells
        self._line = label.winfo_reqheight()
        self._readout = tk.Label(
            outer, text="", bg=PANEL, fg=TEXT, font=FONT, anchor="w", justify="left"
        )
        self._readout.grid(row=2, column=0, columnspan=2, sticky="w")
        return outer

    def _build_controls(self, window):
        tk = self._tk
        panel = tk.Frame(window, bg=BACKGROUND)

        horizontal = self._section(panel, "HORIZONTAL")
        horizontal.pack(fill="x")
        row = self._row(horizontal, "Time/div")
        self._stepper(
            row, "time", self._step_time,
            tip="Time per division across the screen.\nThe wheel on the screen zooms around"
            " the pointer.",
        ).pack(side="left")  # fmt: skip
        row = self._row(horizontal, "Offset")
        self._stepper(
            row, "delay", self._step_delay,
            tip="How far the screen is panned from the trigger.\nDrag the screen, or Shift+wheel,"
            " to pan.",
        ).pack(side="left")  # fmt: skip
        self._button(
            row, "0", self._recentre, width=2,
            tip="Back to the trigger (0, or double-click the screen)",
        ).pack(side="left", padx=(6, 0))  # fmt: skip

        trigger = self._section(panel, "TRIGGER")
        trigger.pack(fill="x", pady=(6, 0))
        row = self._row(trigger, "Mode")
        self._segments(
            row, "mode",
            (
                ("auto", "Auto",
                 "Trigger when it can, and run free when it cannot,\nso there is always a trace."),
                ("normal", "Normal",
                 "Redraw only on a trigger. The last screen stays while waiting."),
                ("single", "Single", "Wait for one trigger, capture it and hold (S)."),
            ),
            self._set_mode,
        )  # fmt: skip
        row = self._row(trigger, "Source")
        sources = tk.Frame(row, bg=PANEL)
        sources.pack(side="left")
        width = max([len(name) for name in self._sources] + [2])
        for i, name in enumerate(self._sources):
            chip = self._button(
                sources, name, lambda n=name: self._set_source(n), width=width, font=BOLD,
                fg=self._colors[name], tip=f"Trigger on {name}: {self._sources[name].describe()}",
            )  # fmt: skip
            chip.grid(row=i // SOURCES_PER_ROW, column=i % SOURCES_PER_ROW, padx=(0, 2), pady=1)
            self._widgets[f"source_{name}"] = chip
        row = self._row(trigger, "Edge")
        self._segments(
            row, "edge",
            (
                ("rising", "\u2191 Rising", "Trigger as the signal rises through the level"),
                ("falling", "\u2193 Falling", "Trigger as the signal falls through the level"),
            ),
            lambda edge: self._set(trigger_rising=edge == "rising"),
        )  # fmt: skip
        row = self._row(trigger, "Level")
        self._stepper(
            row, "level", self._step_level,
            tip="The voltage the source must cross to trigger.\nOr drag the \u25c0 marker at the"
            " screen's right edge.",
        ).pack(side="left")  # fmt: skip
        self._button(
            row, "50%", self._level_to_middle,
            tip="Set the level halfway between the source's highest and lowest",
        ).pack(side="left", padx=(6, 0))  # fmt: skip
        row = self._row(trigger, "Position")
        self._stepper(
            row, "trigger_at", self._step_trigger_at,
            tip="Where the trigger sits across the screen, 0 % at the left.\nOr drag the \u25bc"
            " marker at the screen's top.",
        ).pack(side="left")  # fmt: skip

        count = len(self._sources)
        title = f"CHANNELS: {count} PROBE{'S' * (count != 1)}" if self._probes else "CHANNELS"
        channels = self._section(panel, title)
        channels.pack(fill="x", pady=(6, 0))
        self._build_channels(channels)

        simulation = self._section(panel, "SIMULATION")
        simulation.pack(fill="x", pady=(6, 0))
        self._widgets["sim"] = tk.Label(
            simulation, text="", bg=PANEL, fg=TEXT, font=FONT, justify="left", anchor="w", height=2
        )
        self._widgets["sim"].pack(fill="x")
        return panel

    def _build_channels(self, parent) -> None:
        """A row per channel, with its dot to show or hide it and a summary of its settings,
        then the controls of the selected one."""
        tk = self._tk
        if not self._sources:
            tk.Label(
                parent, text="Nothing to show: wire the scope's inputs,\nor place test points.",
                bg=PANEL, fg=DIM, font=FONT, justify="left",
            ).pack(anchor="w")  # fmt: skip
            return
        rows = tk.Frame(parent, bg=PANEL)
        rows.pack(fill="x", pady=(2, 4))
        width = max([len(name) for name in self._sources] + [2])
        for i, name in enumerate(self._sources):
            row = tk.Frame(rows, bg=PANEL, cursor="hand2")
            row.pack(fill="x", pady=1)
            dot = tk.Label(row, text="", bg=PANEL, font=BOLD, width=2, cursor="hand2")
            dot.pack(side="left")
            dot.bind("<Button-1>", lambda _, n=name: self._toggle_shown(n))
            _Tooltip(tk, dot, f"Show or hide {name}")
            label = tk.Label(row, text=name, bg=PANEL, fg=self._colors[name], font=BOLD,
                             width=width, anchor="w")  # fmt: skip
            label.pack(side="left")
            info = tk.Label(row, text="", bg=PANEL, fg=DIM, font=SMALL, anchor="w")
            info.pack(side="left", fill="x", expand=True, padx=(6, 0))
            key = f" (key {i + 1})" if i < 8 else ""
            for widget in (row, label, info):
                widget.bind("<Button-1>", lambda _, n=name: self._select_channel(n))
            _Tooltip(tk, label, f"{name}: {self._sources[name].describe()}\n"
                     f"Click to select it{key}.")  # fmt: skip
            self._channel_rows[name] = (row, dot, label, info)

        self._widgets["selected"] = tk.Label(
            parent, text="", bg=PANEL, fg=TEXT, font=BOLD, anchor="w"
        )
        self._widgets["selected"].pack(fill="x", pady=(4, 0))
        row = self._row(parent, "V/div")
        self._stepper(
            row, "volts", lambda by: self._step_volts(self._selected, by),
            tip="Volts per division up the screen, for the selected channel.\nCtrl+wheel on the"
            " screen zooms around the pointer.",
        ).pack(side="left")  # fmt: skip
        row = self._row(parent, "Position")
        self._stepper(
            row, "position", lambda by: self._step_position(self._selected, by),
            tip="How far the selected channel is moved up, in divisions.\nOr drag its \u25b6"
            " marker at the screen's left edge.",
        ).pack(side="left")  # fmt: skip
        self._button(
            row, "0", lambda: self._centre_channel(self._selected), width=2,
            tip="Put the channel's 0 V back on the middle line",
        ).pack(side="left", padx=(6, 0))  # fmt: skip
        row = self._row(parent, "Coupling")
        self._segments(
            row, "coupling",
            (
                ("DC", "DC", "Show the signal as it is"),
                ("AC", "AC", "Take away the average, to look at ripple on a DC level"),
                ("GND", "GND", "Show a flat line at the channel's 0 V, to find it"),
            ),
            lambda coupling: self._set_coupling(self._selected, coupling),
            width=3,
        )  # fmt: skip
        invert = self._button(
            row, "Invert", lambda: self._toggle_invert(self._selected),
            tip="Turn the selected channel upside down",
        )  # fmt: skip
        invert.pack(side="left", padx=(4, 0))
        self._widgets["invert"] = invert

    def _row(self, parent, text):
        """A row in a section, labelled `text`, to put controls in."""
        tk = self._tk
        row = tk.Frame(parent, bg=PANEL)
        row.pack(fill="x", pady=2)
        tk.Label(row, text=text, bg=PANEL, fg=TEXT, font=FONT, width=9, anchor="w").pack(
            side="left"
        )
        return row

    # --- Settings from clicks

    def _changed(self, redraw_held: bool = True) -> None:
        """Show a change at once, from what is already recorded. Saving it, which may restart
        the simulation with smaller steps, waits until the changes stop for SETTLE_MS, so that
        turning the wheel stays smooth."""
        self._refresh_controls()
        if redraw_held:
            self._redraw()
        self._drawn_at = None
        if self._window is None:
            self._on_change(self.settings)
            return
        if self._pending is not None:
            self._window.after_cancel(self._pending)
        self._pending = self._window.after(SETTLE_MS, self._flush)

    def _flush(self) -> None:
        if self._pending is not None and self._window is not None:
            with contextlib.suppress(Exception):
                self._window.after_cancel(self._pending)
        self._pending = None
        self._on_change(self.settings)

    def _redraw(self) -> None:
        """Draw at once; measure at most every MEASURE_INTERVAL, so dragging stays smooth, and
        once more when the changes stop."""
        frame = self.display.rewindow(self.settings)
        self._draw(frame, self.settings.time_per_div * DIVISIONS_X)
        now = time.monotonic()
        if now - self._last_measure >= MEASURE_INTERVAL:
            self._last_measure = now
            self._measure(frame)
        else:
            self._last_measure = 0.0  # the next update measures

    def _hold(self) -> None:
        """The screen is held from now: keep a longer recording to pan through."""
        clock = self._clock()
        self.display.hold(self._record(max(clock - self.display.kept(self.settings), 0.0)))

    def _set(self, **values) -> None:
        for key, value in values.items():
            setattr(self.settings, key, value)
        self._changed()

    def _step_time(self, by: int) -> None:
        self.settings.time_per_div = analysis.nudge(TIME_PER_DIV, self.settings.time_per_div, by)
        self._changed()

    def _enter_time(self, seconds: float) -> None:
        step = nearest(TIME_PER_DIV, seconds)
        self._tell_step(TIME, seconds, step)
        self.settings.time_per_div = step
        self._changed()

    def _step_delay(self, by: int) -> None:
        self._pan(by * self.settings.time_per_div)

    def _enter_delay(self, seconds: float) -> None:
        self._pan(seconds - self.settings.delay)

    def _pan(self, seconds: float) -> None:
        """Move the screen later by `seconds`, or earlier if negative, as far as allowed."""
        most = self.display.most_delay(self.settings)
        self.settings.delay = _clamp(self.settings.delay + seconds, -most, most)
        self._changed()

    def _recentre(self) -> None:
        self.settings.delay = 0.0
        self._changed()

    def _wheel(self, event, by: int) -> None:
        """The wheel over the screen: zoom time around the pointer; with Ctrl, volts; with
        Shift, pan. In XY mode it zooms both channels' volts."""
        shift, control = bool(event.state & 0x1), bool(event.state & 0x4)
        if shift:
            self._pan(by * self.settings.time_per_div)
        elif self.settings.xy:
            for name in self.display.names[:2]:
                self._zoom_volts(name, by, None)
        elif control:
            if self._selected is not None:
                self._zoom_volts(self._selected, by, event.y)
        else:
            self._zoom_time(by, event.x)

    def _zoom_time(self, by: int, x: float | None) -> None:
        """Step the time base, keeping the time under screen column `x` where it is."""
        s = self.settings
        old = s.time_per_div * DIVISIONS_X
        s.time_per_div = analysis.nudge(TIME_PER_DIV, s.time_per_div, by)
        new = s.time_per_div * DIVISIONS_X
        frame = self.display.frame
        if x is not None and frame is not None:
            fraction = x / self._size[0]
            anchored = s.trigger_at if frame.trigger is not None else 1.0
            s.delay += (fraction - anchored) * (old - new)
            most = self.display.most_delay(s)
            s.delay = _clamp(s.delay, -most, most)
        self._changed()

    def _zoom_volts(self, name: str, by: int, y: float | None) -> None:
        """Step a channel's volts per division, keeping the voltage at screen row `y` there."""
        channel = self.settings.channels[name]
        old = channel.volts_per_div
        channel.volts_per_div = analysis.nudge(VOLTS_PER_DIV, old, by)
        if y is not None:
            divisions = self._divisions(y)
            volts = (divisions - channel.position) * old
            limit = DIVISIONS_Y / 2
            position = divisions - volts / channel.volts_per_div
            channel.position = round(_clamp(position, -limit, limit), 2)
        self._changed()

    def _step_trigger_at(self, by: int) -> None:
        self.settings.trigger_at = round(_clamp(self.settings.trigger_at + by * 0.1, 0.0, 1.0), 2)
        self._changed()

    def _enter_trigger_at(self, percent: float) -> None:
        self._set(trigger_at=round(percent / 100, 3))

    def _step_level(self, by: int) -> None:
        source = self.display.source(self.settings)
        if source is None:
            return
        channel = self.settings.channels[source]
        step = channel.volts_per_div / 10
        level = round((self.settings.trigger_level + by * step) / step) * step
        self.settings.trigger_level = _clamp(level, LEVEL.low, LEVEL.high)
        self._show_level()
        self._changed()

    def _enter_level(self, volts: float) -> None:
        self.settings.trigger_level = volts
        self._show_level()
        self._changed()

    def _level_to_middle(self) -> None:
        """The trigger level halfway between the source's highest and lowest on the screen."""
        frame = self.display.frame
        source = self.display.source(self.settings)
        values = frame.values.get(source) if frame is not None and source else None
        measurement = analysis.measure(frame.times, values) if values else {}
        if not measurement:
            self._note("Nothing recorded yet to set the level from.")
            return
        self.settings.trigger_level = (measurement["max"] + measurement["min"]) / 2
        self._show_level()
        self._changed()

    def _show_level(self) -> None:
        """Show the trigger level's line across the screen for a moment."""
        self._level_until = time.monotonic() + LEVEL_LINE_SECONDS
        if self._window is not None:
            self._window.after(int(LEVEL_LINE_SECONDS * 1000) + 50, self._draw_marks_only)

    def _set_mode(self, mode: str) -> None:
        self._set(trigger_mode=mode, running=True)

    def _set_source(self, name: str) -> None:
        self._set(trigger_source=name)

    def _toggle_run(self) -> None:
        if self.settings.running:
            self._hold()
        self._set(running=not self.settings.running)

    def _single(self) -> None:
        self._set(trigger_mode="single", running=True)

    def _select_channel(self, name: str) -> None:
        """Select a channel for the controls below the list, showing it if it was hidden."""
        self._end_edit()  # that number was for the channel selected before
        if name not in self._sources:
            return
        self._selected = name
        self.settings.channels[name].shown = True
        self._changed()

    def _toggle_shown(self, name: str | None) -> None:
        if name not in self._sources:
            return
        channel = self.settings.channels[name]
        channel.shown = not channel.shown
        self._changed()

    def _step_volts(self, name: str, by: int) -> None:
        if name is None:
            return
        channel = self.settings.channels[name]
        channel.volts_per_div = analysis.nudge(VOLTS_PER_DIV, channel.volts_per_div, by)
        self._changed()

    def _enter_volts(self, volts: float) -> None:
        if self._selected is None:
            return
        step = nearest(VOLTS_PER_DIV, volts)
        self._tell_step(VOLTS, volts, step)
        self.settings.channels[self._selected].volts_per_div = step
        self._changed()

    def _tell_step(self, quantity: Quantity, wanted: float, step: float) -> None:
        """Say so when a typed value is between two steps."""
        if abs(step / wanted - 1) > 1e-6:
            self._note(
                f"Set to {quantity.text(step)}, the nearest step to {quantity.text(wanted)}."
            )

    def _step_position(self, name: str, by: int) -> None:
        if name is None:
            return
        channel = self.settings.channels[name]
        limit = DIVISIONS_Y / 2
        channel.position = round(_clamp(channel.position + by * 0.2, -limit, limit), 1)
        self._changed()

    def _enter_position(self, divisions: float) -> None:
        if self._selected is None:
            return
        self.settings.channels[self._selected].position = round(divisions, 2)
        self._changed()

    def _centre_channel(self, name: str | None) -> None:
        if name is None:
            return
        self.settings.channels[name].position = 0.0
        self._changed()

    def _set_coupling(self, name: str, coupling: str) -> None:
        if name is None:
            return
        self.settings.channels[name].coupling = coupling
        self._changed()

    def _toggle_invert(self, name: str) -> None:
        if name is None:
            return
        channel = self.settings.channels[name]
        channel.inverted = not channel.inverted
        self._changed()

    def _pair(self) -> tuple[str, str] | None:
        """The two channels that math and XY use, if there are two."""
        names = self.display.names
        return (names[0], names[1]) if len(names) >= 2 else None

    def _math_menu(self) -> None:
        """A menu of the math traces, under the Math button."""
        if self._pair() is None:
            self._note("Math needs two channels.")
            return
        tk = self._tk
        menu = tk.Menu(
            self._window, tearoff=0, bg=PANEL, fg=TEXT, activebackground=BUTTON_ON,
            activeforeground=TEXT, selectcolor=MATH_COLOR, font=FONT,
        )  # fmt: skip
        self._math_choice = tk.StringVar(self._window, value=self.settings.math)
        for choice in MATHS:
            label = "Off" if choice == "off" else math_label(choice, self.display.names)
            menu.add_radiobutton(
                label=label, value=choice, variable=self._math_choice,
                command=lambda c=choice: self._set(math=c),
            )  # fmt: skip
        button = self._widgets["math"]
        menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())

    def _cycle_math(self) -> None:
        if self._pair() is None:
            self._note("Math needs two channels.")
            return
        self._set(math=MATHS[(MATHS.index(self.settings.math) + 1) % len(MATHS)])

    def _toggle_xy(self) -> None:
        if self._pair() is None and not self.settings.xy:
            self._note("XY needs two channels.")
            return
        self._set(xy=not self.settings.xy)

    def _toggle_cursors(self) -> None:
        self._set(cursors=not self.settings.cursors)

    def _toggle_pin(self) -> None:
        self._pinned = not self._pinned
        self._window.attributes("-topmost", self._pinned)
        self._refresh_controls()

    def _autoset(self) -> None:
        """Fit each shown channel into its own band of the screen, and the time base and
        trigger to the first shown channel with a repeating signal."""
        frame = self.display.frame
        if frame is None:
            self._note("Nothing recorded yet. Autoset once a trace shows.")
            return
        measured = {}
        for name in self.display.names:
            if not self.settings.channels[name].shown:
                continue
            values = frame.values.get(name)
            measurement = analysis.measure(frame.times, values) if values else {}
            if measurement:
                measured[name] = measurement
        # Each channel gets its own band of the screen, top to bottom
        band = DIVISIONS_Y / max(len(measured), 1)
        timed = False
        for i, (name, measurement) in enumerate(measured.items()):
            centre = DIVISIONS_Y / 2 - band * (i + 0.5)
            volts, position, seconds = analysis.autoset(measurement, band, centre)
            channel = self.settings.channels[name]
            channel.volts_per_div, channel.position = volts, position
            if seconds and not timed:
                timed = True
                self.settings.time_per_div = seconds
                self.settings.trigger_source = name
                self.settings.trigger_level = (measurement["max"] + measurement["min"]) / 2
        self.settings.trigger_mode = "auto"
        self.settings.running = True
        self.settings.delay = 0.0
        self._changed()

    def _refresh_controls(self) -> None:
        if self._window is None:
            return
        s, w = self.settings, self._widgets
        w["run"].configure(
            text="\u25b6 Run" if not s.running else "\u25a0 Stop",
            bg="#2f8f5b" if not s.running else "#b8433a",
        )
        for key in ("time", "delay", "level", "trigger_at"):
            self._show_knob(key)
        for edge in ("rising", "falling"):
            chosen = (edge == "rising") == s.trigger_rising
            w[f"edge_{edge}"].configure(bg=BUTTON_ON if chosen else BUTTON)
        source = self.display.source(s)
        for name in self._sources:
            w[f"source_{name}"].configure(bg=BUTTON_ON if name == source else BUTTON)
        for name, (row, dot, label, info) in self._channel_rows.items():
            channel = s.channels[name]
            background = SELECTED if name == self._selected else PANEL
            for widget in (row, dot, label, info):
                widget.configure(bg=background)
            dot.configure(
                text="\u25cf" if channel.shown else "\u25cb",
                fg=self._colors[name] if channel.shown else DIM,
            )
            label.configure(fg=self._colors[name] if channel.shown else DIM)
            summary = f"{setting(channel.volts_per_div, 'V')}/div"
            if channel.coupling != "DC":
                summary += f"  {channel.coupling}"
            if channel.inverted:
                summary += "  inverted"
            if not channel.shown:
                summary += "  hidden"
            info.configure(text=summary)
        if self._selected is not None:
            name = self._selected
            channel = s.channels[name]
            state = "  (hidden)" if not channel.shown else ""
            w["selected"].configure(
                text=f"{name}  \u00b7  {self._sources[name].describe()}{state}",
                fg=self._colors[name],
            )
            self._show_knob("volts")
            self._show_knob("position")
            for coupling in COUPLINGS:
                chosen = channel.coupling == coupling
                w[f"coupling_{coupling}"].configure(bg=BUTTON_ON if chosen else BUTTON)
            w["invert"].configure(bg=BUTTON_ON if channel.inverted else BUTTON)
        for mode in TRIGGER_MODES:
            w[f"mode_{mode}"].configure(bg=BUTTON_ON if s.trigger_mode == mode else BUTTON)
        paired = self._pair() is not None
        label = math_label(s.math, self.display.names)
        w["math"].configure(
            text="Math \u25be" if s.math == "off" else f"Math: {label} \u25be",
            bg=BUTTON if s.math == "off" else BUTTON_ON, fg=TEXT if paired else DIM,
        )  # fmt: skip
        w["xy"].configure(bg=BUTTON_ON if s.xy else BUTTON, fg=TEXT if paired else DIM)
        w["cursors"].configure(bg=BUTTON_ON if s.cursors else BUTTON)
        w["help"].configure(bg=BUTTON_ON if self._help is not None else BUTTON)
        w["pin"].configure(bg=BUTTON_ON if self._pinned else BUTTON)

    # --- Keys

    def _key(self, event) -> str | None:
        """The window's keys. They are left alone while a value is being typed."""
        if isinstance(event.widget, self._tk.Entry):
            return None
        key = event.keysym
        s = self.settings
        if len(key) == 1 and key.isalpha():
            key = key.lower()
        selected = self._selected
        actions = {
            "space": self._toggle_run,
            "s": self._single,
            "a": self._autoset,
            "c": self._toggle_cursors,
            "x": self._toggle_xy,
            "m": self._cycle_math,
            "h": lambda: self._toggle_shown(selected),
            "question": self._toggle_help,
            "F1": self._toggle_help,
            "Escape": lambda: self._toggle_help(False),
            "0": self._recentre,
            "Home": self._recentre,
            "KP_0": self._recentre,
            "Left": lambda: self._pan(-s.time_per_div),
            "Right": lambda: self._pan(s.time_per_div),
            "Up": lambda: self._step_position(selected, 1),
            "Down": lambda: self._step_position(selected, -1),
            "Prior": lambda: self._step_volts(selected, -1),
            "Next": lambda: self._step_volts(selected, 1),
            "plus": lambda: self._zoom_time(-1, None),
            "equal": lambda: self._zoom_time(-1, None),
            "KP_Add": lambda: self._zoom_time(-1, None),
            "minus": lambda: self._zoom_time(1, None),
            "KP_Subtract": lambda: self._zoom_time(1, None),
        }
        names = list(self._sources)
        if key.isdigit() and 1 <= int(key) <= min(len(names), 9):
            self._select_channel(names[int(key) - 1])
            return "break"
        action = actions.get(key)
        if action is None:
            return None
        action()
        return "break"

    # --- Help and notes

    def _toggle_help(self, show: bool | None = None) -> None:
        """Open or close a small window listing every mouse gesture and key."""
        show = self._help is None if show is None else show
        if self._window is None or show == (self._help is not None):
            return
        if not show:
            with contextlib.suppress(Exception):
                self._help.destroy()
            self._help = None
            self._refresh_controls()
            self._canvas.focus_set()
            return
        tk = self._tk
        help_window = tk.Toplevel(self._window, bg=PANEL, padx=16, pady=12)
        help_window.title("Oscilloscope controls")
        help_window.transient(self._window)
        help_window.resizable(False, False)
        with contextlib.suppress(tk.TclError):
            help_window.attributes("-topmost", True)
        help_window.protocol("WM_DELETE_WINDOW", lambda: self._toggle_help(False))
        for key in ("<Escape>", "<question>", "<F1>"):
            help_window.bind(key, lambda _: self._toggle_help(False))
        row = 0
        for key, text in HELP:
            if not key:
                tk.Frame(help_window, bg=PANEL, height=8).grid(row=row, column=0)
            elif not text:
                tk.Label(help_window, text=key, bg=PANEL, fg=DIM, font=BOLD).grid(
                    row=row, column=0, columnspan=2, sticky="w", pady=(0, 2)
                )
            else:
                tk.Label(help_window, text=key, bg=PANEL, fg=TEXT, font=BOLD).grid(
                    row=row, column=0, sticky="w", padx=(0, 18)
                )
                tk.Label(help_window, text=text, bg=PANEL, fg=TEXT, font=FONT).grid(
                    row=row, column=1, sticky="w"
                )
            row += 1
        tk.Label(help_window, text="Esc or ? closes this", bg=PANEL, fg=DIM, font=SMALL).grid(
            row=row, column=0, columnspan=2, sticky="e", pady=(8, 0)
        )
        help_window.update_idletasks()
        x = self._canvas.winfo_rootx() + max(
            (self._canvas.winfo_width() - help_window.winfo_reqwidth()) // 2, 0
        )
        y = self._canvas.winfo_rooty() + 20
        help_window.geometry(f"+{x}+{y}")
        help_window.focus_set()
        self._help = help_window
        self._refresh_controls()

    def _note(self, text: str) -> None:
        """Say something under the screen for a few seconds, such as why a click did nothing."""
        if self._window is None:
            return
        self._note_until = time.monotonic() + NOTE_SECONDS
        self._hint.configure(text=text, fg="#ffb86b")
        self._window.after(int(NOTE_SECONDS * 1000) + 50, self._show_hint)

    def _show_hint(self) -> None:
        """What a drag under the pointer would do, or the screen's controls in short."""
        if self._window is None or time.monotonic() < self._note_until:
            return
        hit = self._dragging or self._hovering
        text = self._prompt or HINT
        if hit is not None and not self._prompt:
            kind, what = hit
            text = HINTS[kind].format(what + 1 if kind == "cursor" else what)
        self._hint.configure(text=text, fg=DIM)

    # --- Drawing

    def _resized(self, event) -> None:
        self._size = (max(event.width, 2), max(event.height, 2))
        self._draw_grid()
        self._draw(self.display.frame, self.settings.time_per_div * DIVISIONS_X)

    def _draw_grid(self) -> None:
        canvas = self._canvas
        canvas.delete("grid")
        width, height = self._size
        for i in range(1, DIVISIONS_X):
            x = width * i / DIVISIONS_X
            canvas.create_line(x, 0, x, height, fill=AXES if i == 5 else GRID, tags="grid")
        for i in range(1, DIVISIONS_Y):
            y = height * i / DIVISIONS_Y
            canvas.create_line(0, y, width, y, fill=AXES if i == 4 else GRID, tags="grid")
        # Minor ticks along the centre lines, five per division
        for i in range(DIVISIONS_X * 5):
            x = width * i / (DIVISIONS_X * 5)
            canvas.create_line(x, height / 2 - 3, x, height / 2 + 3, fill=AXES, tags="grid")
        for i in range(DIVISIONS_Y * 5):
            y = height * i / (DIVISIONS_Y * 5)
            canvas.create_line(width / 2 - 3, y, width / 2 + 3, y, fill=AXES, tags="grid")
        canvas.tag_lower("grid")

    def _divisions(self, y: float) -> float:
        """How many divisions screen row `y` is above the middle."""
        return DIVISIONS_Y / 2 - y / (self._size[1] / DIVISIONS_Y)

    def _y(self, value: float, name: str) -> float:
        """Screen y of a voltage on a trace. The math trace uses the first channel's scale."""
        if name == MATH:
            first = self.display.names[0] if self.display.names else name
            channel = self.settings.channels[first]
        else:
            channel = self.settings.channels[name]
        divisions = value / channel.volts_per_div + (0 if name == MATH else channel.position)
        return self._size[1] / 2 - divisions * self._size[1] / DIVISIONS_Y

    def _draw(self, frame: Frame | None, span: float) -> None:
        if self._window is None:
            return
        canvas = self._canvas
        canvas.delete("marks")
        width, height = self._size
        shown = frame.shown if frame else {}
        for name, item in self._traces.items():
            points = []
            values = shown.get(name)
            if frame and values and self.settings.xy:
                points = self._xy_points(frame, name)
            elif frame and values:
                for t, v in analysis.thin(
                    frame.times, values, frame.start, frame.start + span, width
                ):
                    x = (t - frame.start) / span * width
                    points += (x, _clamp(self._y(v, name), -2, height + 2))
            if len(points) >= 4:
                canvas.coords(item, *points)
                canvas.itemconfigure(item, state="normal")
            else:
                canvas.itemconfigure(item, state="hidden")
        if not self.settings.xy:
            self._draw_marks(frame)
        self._draw_scale(frame, span)
        self._show_pointer()
        if not frame or not frame.times:
            self._tag(width / 2, height / 2, "Waiting for the simulation to record something\u2026",
                      DIM, "center", "marks")  # fmt: skip

    def _xy_points(self, frame: Frame, name: str) -> list[float]:
        """In XY mode only the second channel's trace is drawn: the first channel across, the
        second up, each on its own scale."""
        names = self.display.names
        if len(names) < 2 or name != names[1] or names[0] not in frame.shown:
            return []
        first, second = names[0], names[1]
        width, height = self._size
        a, b = self.settings.channels[first], self.settings.channels[second]
        points = []
        step = max(len(frame.times) // (4 * width), 1)
        for x_value, y_value in list(zip(frame.shown[first], frame.shown[second]))[::step]:
            x = width / 2 + (x_value / a.volts_per_div + a.position) * width / DIVISIONS_X
            y = height / 2 - (y_value / b.volts_per_div + b.position) * height / DIVISIONS_Y
            points += (x, y)
        return points

    def _ground_y(self, name: str) -> float:
        """Where a channel's marker sits at the left edge: its 0 V, kept on the screen."""
        return _clamp(self._y(0.0, name), 7, self._size[1] - 7)

    def _level_y(self, source: str) -> float:
        return _clamp(self._y(self.settings.trigger_level, source), 7, self._size[1] - 7)

    def _draw_marks(self, frame: Frame | None) -> None:
        canvas = self._canvas
        width, _ = self._size
        s = self.settings
        active = self._dragging or self._hovering
        # Each channel's 0 V, at the left edge; the selected one's marker is larger
        for name in self.display.channels:
            channel = s.channels[name]
            if not channel.shown:
                continue
            y = self._ground_y(name)
            color = self._colors[name]
            size = 8 if name == self._selected or active == ("ground", name) else 6
            canvas.create_polygon(0, y - size, size + 4, y, 0, y + size, fill=color, tags="marks")
            canvas.create_text(size + 7, y, text=name, fill=color, anchor="w", font=BOLD,
                               tags="marks")  # fmt: skip
        # The trigger's level, at the right edge, and its place, at the top
        source = self.display.source(s)
        if source is not None and s.channels[source].shown:
            y = self._level_y(source)
            color = self._colors[source]
            grabbed = active is not None and active[0] == "level"
            size = 8 if grabbed else 6
            canvas.create_polygon(
                width, y - size, width - size - 4, y, width, y + size, fill=color, tags="marks"
            )
            if grabbed or time.monotonic() < self._level_until:
                canvas.create_line(0, y, width, y, fill=color, dash=(6, 4), tags="marks")
                self._tag(width - 18, y - 10, f"Trigger level {si(s.trigger_level, 'V')}",
                          color, "e", "marks")  # fmt: skip
        x = s.trigger_at * width
        size = 8 if active is not None and active[0] == "trigger" else 6
        canvas.create_polygon(x - size, 0, x + size, 0, x, size + 3, fill=TRIGGER_COLOR,
                              tags="marks")  # fmt: skip
        if s.cursors:
            self._draw_cursors(frame)

    def _draw_cursors(self, frame: Frame | None) -> None:
        """The two cursor lines, numbered near the top, with a dot where each crosses a trace."""
        canvas = self._canvas
        width, height = self._size
        for i, fraction in enumerate(self.settings.cursor_times):
            x = fraction * width
            grabbed = (self._dragging or self._hovering) == ("cursor", i)
            canvas.create_line(x, 0, x, height, fill=CURSOR, dash=(4, 3),
                               width=2 if grabbed else 1, tags="marks")  # fmt: skip
            self._tag(x, 30, f" {i + 1} ", SCREEN, "center", "marks", patch=CURSOR)
            if frame is None or not frame.times:
                continue
            t = frame.start + fraction * frame.span
            for name, values in frame.shown.items():
                value = analysis.sample_at(frame.times, values, t)
                if value is None:
                    continue
                y = self._y(value, name)
                if 0 <= y <= height:
                    canvas.create_oval(x - 3, y - 3, x + 3, y + 3, outline=self._colors[name],
                                       width=2, tags="marks")  # fmt: skip

    def _measure(self, frame: Frame | None) -> None:
        if self._window is None:
            return
        s = self.settings
        rows = 0
        cursors = frame is not None and s.cursors and not s.xy and bool(frame.times)
        count = len(MEASURES) + 1
        for heading in self._headings[len(MEASURES) :]:
            if cursors:
                heading.grid()
            else:
                heading.grid_remove()
        # Hidden cursor columns give their room to the others
        for grid in self._table_grids:
            for column in range(count, count + len(CURSOR_COLUMNS)):
                grid.columnconfigure(
                    column, weight=1 if cursors else 0, uniform="measure" if cursors else ""
                )
        if cursors:
            t1, t2 = (frame.start + f * frame.span for f in s.cursor_times)
        for name, cells in self._cells.items():
            values = frame.shown.get(name) if frame else None
            if values is None:
                for cell in cells:
                    cell.grid_remove()
                continue
            rows += 1
            for cell in cells[:count]:
                cell.grid()
            for cell in cells[count:]:
                if cursors:
                    cell.grid()
                else:
                    cell.grid_remove()
            m = analysis.measure(frame.times, values)
            cells[0].configure(
                text=math_label(s.math, self.display.names) if name == MATH else name
            )
            texts = [
                si(m["pp"], "V") if m else "", si(m["rms"], "V") if m else "",
                si(m["mean"], "V") if m else "", si(m["max"], "V") if m else "",
                si(m["min"], "V") if m else "",
                si(m["freq"], "Hz") if "freq" in m else "\u2014",
                f"{m['duty'] * 100:.1f} %" if "duty" in m else "\u2014",
            ]  # fmt: skip
            if cursors:
                v1 = analysis.sample_at(frame.times, values, t1)
                v2 = analysis.sample_at(frame.times, values, t2)
                both = v1 is not None and v2 is not None
                texts += [
                    si(v1, "V") if v1 is not None else "\u2014",
                    si(v2, "V") if v2 is not None else "\u2014",
                    si(v2 - v1, "V") if both else "\u2014",
                ]
            for cell, text in zip(cells[1:], texts):
                cell.configure(text=text)
        self._rows.configure(height=max(min(rows, TABLE_ROWS), 1) * self._line)
        if rows > TABLE_ROWS:
            self._scrollbar.grid(row=1, column=1, sticky="ns")
        else:
            self._scrollbar.grid_remove()
            self._rows.yview_moveto(0)
        if cursors:
            self._readout.configure(text=self._cursor_text(frame), fg=CURSOR)
            self._readout.grid()
        elif not rows:
            self._readout.configure(text="No trace shown: click a channel's dot to show it.",
                                    fg=DIM)  # fmt: skip
            self._readout.grid()
        else:
            self._readout.grid_remove()

    def _cursor_text(self, frame: Frame) -> str:
        t1, t2 = (frame.start + f * frame.span for f in self.settings.cursor_times)
        delta = t2 - t1
        # Times from the trigger, or else from the screen's right edge, as along its bottom
        zero = frame.trigger if frame.trigger is not None else frame.start + frame.span
        text = f"Cursor 1 at {si(t1 - zero, 's')}     Cursor 2 at {si(t2 - zero, 's')}"
        text += f"     \u0394t {si(delta, 's')}"
        if delta:
            text += f"     1/\u0394t {si(abs(1 / delta), 'Hz')}"
        return text

    def _status_text(self) -> str:
        frame = self.display.frame
        return frame.status if frame else ("Waiting" if self.settings.running else STOPPED)

    def _show_status(self) -> None:
        status = self._status_text()
        self._widgets["status"].configure(
            text=f"\u25cf {status}", fg=STATUS_COLORS.get(status, "#ff8a7a")
        )
        self._widgets["sim"].configure(text=self._status())

    # --- Dragging on the screen

    def _hit(self, x: float, y: float) -> tuple[str, object] | None:
        """The marker a press at (x, y) would drag: ("cursor", 0 or 1), ("level", source),
        ("trigger", None) or ("ground", channel); or None for none."""
        s = self.settings
        if s.xy:
            return None
        width, _height = self._size
        if s.cursors:
            distances = [abs(x - f * width) for f in s.cursor_times]
            nearest_cursor = min(range(2), key=lambda i: distances[i])
            if distances[nearest_cursor] <= CURSOR_GRAB:
                return ("cursor", nearest_cursor)
        source = self.display.source(s)
        if (
            source is not None and s.channels[source].shown and x >= width - 16
            and abs(y - self._level_y(source)) <= HANDLE_GRAB
        ):  # fmt: skip
            return ("level", source)
        if y <= 16 and abs(x - s.trigger_at * width) <= HANDLE_GRAB:
            return ("trigger", None)
        # The selected channel first, as its marker may lie on another's
        names = sorted(self.display.names, key=lambda n: n != self._selected)
        for name in names:
            if not s.channels[name].shown:
                continue
            if x <= 22 + 8 * len(name) and abs(y - self._ground_y(name)) <= HANDLE_GRAB:
                return ("ground", name)
        return None

    def _press(self, event) -> None:
        """Grab a marker if one is near, or else start panning."""
        if self._window is not None:
            self._canvas.focus_set()
        self._dragging = self._panning = None
        hit = self._hit(event.x, event.y)
        if hit is not None:
            self._dragging = hit
            if hit[0] == "ground":
                self._selected = hit[1]
                self._refresh_controls()
            self._drag(event)
            return
        self._panning = (event.x, event.y)
        if self._window is not None:
            self._canvas.configure(cursor="fleur")

    def _drag(self, event) -> None:
        width, height = self._size
        s = self.settings
        if self._dragging is not None:
            kind, what = self._dragging
            if kind == "cursor":
                times = list(s.cursor_times)
                times[what] = _clamp(event.x / width, 0.0, 1.0)
                s.cursor_times = (times[0], times[1])
                self._draw_marks_only()
                return
            if kind == "trigger":
                s.trigger_at = round(_clamp(event.x / width, 0.0, 1.0), 3)
            elif kind == "level":
                channel = s.channels[what]
                step = channel.volts_per_div / 20
                volts = (self._divisions(event.y) - channel.position) * channel.volts_per_div
                s.trigger_level = round(volts / step) * step
            elif kind == "ground":
                limit = DIVISIONS_Y / 2
                channel = s.channels[what]
                channel.position = round(_clamp(self._divisions(event.y), -limit, limit), 2)
            self._changed()
            return
        if self._panning is None:
            return
        dx, dy = event.x - self._panning[0], event.y - self._panning[1]
        self._panning = (event.x, event.y)
        division_height = height / DIVISIONS_Y
        if s.xy:
            names = self.display.names
            if len(names) >= 2:
                self._move(names[0], dx / (width / DIVISIONS_X))
                self._move(names[1], -dy / division_height)
        else:
            if dx:
                most = self.display.most_delay(s)
                span = s.time_per_div * DIVISIONS_X
                s.delay = _clamp(s.delay - dx / width * span, -most, most)
            if dy and self._selected is not None:
                self._move(self._selected, -dy / division_height)
        self._changed()

    def _move(self, name: str, divisions: float) -> None:
        channel = self.settings.channels[name]
        limit = DIVISIONS_Y / 2
        channel.position = round(_clamp(channel.position + divisions, -limit, limit), 2)

    def _release(self, event) -> None:
        self._dragging = self._panning = None
        if self._window is not None:
            self._hover(event)

    # --- Scales and the pointer's readout

    def _draw_scale(self, frame: Frame | None, span: float) -> None:
        """Label the screen's edges: times along the bottom and the selected channel's volts up
        the right, or in XY mode each axis in its channel's volts; and a legend of the scales."""
        canvas = self._canvas
        canvas.delete("scale")
        width, height = self._size
        s = self.settings
        names = self.display.names
        up = 1 if height / DIVISIONS_Y >= 28 else 2

        def label(x, y, text, color=DIM, anchor="center"):
            self._tag(x, y, text, color, anchor, "scale")

        if s.xy and len(names) >= 2:
            a, b = (s.channels[n] for n in names[:2])
            texts = {
                i: setting((i - DIVISIONS_X / 2 - a.position) * a.volts_per_div, "V")
                for i in range(1, DIVISIONS_X)
            }
            for i, text in self._spaced(texts).items():
                label(width * i / DIVISIONS_X, height - 9, text, self._colors[names[0]])
            for i in range(up, DIVISIONS_Y, up):
                volts = (DIVISIONS_Y / 2 - i - b.position) * b.volts_per_div
                label(4, height * i / DIVISIONS_Y, setting(volts, "V"), self._colors[names[1]], "w")
            legend = [
                (f"X {names[0]} {setting(a.volts_per_div, 'V')}/div", self._colors[names[0]]),
                (f"Y {names[1]} {setting(b.volts_per_div, 'V')}/div", self._colors[names[1]]),
            ]
        else:
            if frame is not None:
                zero = frame.trigger if frame.trigger is not None else frame.start + frame.span
                texts = {}
                for i in range(1, DIVISIONS_X):
                    t = frame.start + span * i / DIVISIONS_X - zero
                    texts[i] = "0" if abs(t) < span * 1e-6 else setting(t, "s")
                for i, text in self._spaced(texts).items():
                    label(width * i / DIVISIONS_X, height - 9, text)
            name = self._selected
            if name is not None and s.channels[name].shown:
                channel = s.channels[name]
                for i in range(up, DIVISIONS_Y, up):
                    volts = (DIVISIONS_Y / 2 - i - channel.position) * channel.volts_per_div
                    label(width - 16, height * i / DIVISIONS_Y, setting(volts, "V"),
                          self._colors[name], "e")  # fmt: skip
            legend = [
                (f"{n} {setting(s.channels[n].volts_per_div, 'V')}/div", self._colors[n])
                for n in names
                if s.channels[n].shown
            ]
            text = f"{setting(s.time_per_div, 's')}/div"
            if s.delay:
                text += f"  offset {setting(s.delay, 's')}"
            legend.append((text, TEXT))
        x = 24
        for text, color in legend:
            x = self._tag(x, 11, text, color, "w", "scale") + 10

    def _text_width(self, font: tuple, text: str) -> int:
        """In pixels. Asks Tk about the font its widgets already use: a tkinter.font.Font would
        load the font anew each time, which takes longer than drawing the whole screen."""
        return int(self._window.tk.call("font", "measure", font, text))

    def _spaced(self, texts: dict[int, str]) -> dict[int, str]:
        """Of labels for the divisions across, every one, every other one or fewer: as many as
        fit side by side."""
        widest = max((self._text_width(SMALL, text) for text in texts.values()), default=0) + 10
        stride = 1
        while stride < DIVISIONS_X and widest > stride * self._size[0] / DIVISIONS_X:
            stride += 1
        return {i: text for i, text in texts.items() if i % stride == 0}

    def _tag(self, x, y, text, color, anchor, tag, patch=SCREEN) -> float:
        """Small text on a patch of the screen's colour, so traces do not hide it. Gives the
        right edge of the patch."""
        canvas = self._canvas
        item = canvas.create_text(x, y, text=text, fill=color, anchor=anchor, font=SMALL, tags=tag)
        left, top, right, bottom = canvas.bbox(item)
        rectangle = canvas.create_rectangle(
            left - 2, top, right + 2, bottom, fill=patch, outline="", tags=tag
        )
        canvas.tag_lower(rectangle, item)
        return right + 2

    def _hover(self, event) -> None:
        self._pointer = None if event is None else (event.x, event.y)
        hovering = None if event is None else self._hit(event.x, event.y)
        if hovering != self._hovering:
            self._hovering = hovering
            if self._window is not None:
                self._draw_marks_only(measure=False)
        if self._window is not None and self._panning is None:
            pointer = POINTERS.get(hovering[0], "crosshair") if hovering else "crosshair"
            self._canvas.configure(cursor=pointer)
            self._show_hint()
        self._show_pointer()

    def _show_pointer(self) -> None:
        """What the screen shows under the pointer, in the top right corner."""
        canvas = self._canvas
        canvas.delete("pointer")
        if self._pointer is None:
            return
        x, y = self._pointer
        width, _ = self._size
        s = self.settings
        names = self.display.names
        rows = self._divisions(y)  # divisions above the centre
        if s.xy and len(names) >= 2:
            a, b = (s.channels[n] for n in names[:2])
            across = x / (width / DIVISIONS_X) - DIVISIONS_X / 2
            text = (f"{names[0]} {si((across - a.position) * a.volts_per_div, 'V')}   "
                    f"{names[1]} {si((rows - b.position) * b.volts_per_div, 'V')}")  # fmt: skip
        else:
            frame = self.display.frame
            parts = []
            if frame is not None:
                zero = frame.trigger if frame.trigger is not None else frame.start + frame.span
                parts.append(f"t {si(frame.start + x / width * frame.span - zero, 's')}")
            name = self._selected
            if name is not None:
                channel = s.channels[name]
                parts.append(f"{name} {si((rows - channel.position) * channel.volts_per_div, 'V')}")
            text = "   ".join(parts)
        self._tag(width - 8, 11, text, TEXT, "e", "pointer")

    def _draw_marks_only(self, measure: bool = True) -> None:
        if self._window is None or self.settings.xy:
            return
        self._canvas.delete("marks")
        self._draw_marks(self.display.frame)
        if measure:
            self._measure(self.display.frame)

    def _export(self) -> None:
        frame = self.display.frame
        if frame is None or not frame.times:
            self._note("Nothing to export yet.")
            return
        from tkinter import filedialog

        path = filedialog.asksaveasfilename(
            parent=self._window, title="Export the screen as CSV", defaultextension=".csv",
            filetypes=[("CSV", "*.csv")], initialfile="scope.csv",
        )  # fmt: skip
        if path:
            try:
                write_csv(path, frame)
            except OSError as error:
                self._note(f"Cannot write {path}: {error.strerror}")
            else:
                self._note(f"Saved {path}")

    def _save_geometry(self) -> None:
        with contextlib.suppress(Exception):  # already gone with Tk
            self.settings.geometry = self._window.geometry()


def write_csv(path: str, frame: Frame) -> None:
    """The frame's traces as shown, one row per sample: time from the trigger, then each trace."""
    names = list(frame.shown)
    zero = frame.trigger if frame.trigger is not None else frame.start
    with open(path, "w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["time_s", *(f"{name}_V" for name in names)])
        for i, t in enumerate(frame.times):
            writer.writerow([f"{t - zero:.9g}", *(f"{frame.shown[n][i]:.9g}" for n in names)])
