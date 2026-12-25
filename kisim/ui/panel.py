"""A small floating window with Pause / Resume, Restart and Stop icons, shown while a simulation
runs.
Once a part or wire has been clicked, a row below them shows what it measures. The gear icon
opens a settings section under the icons: how fast the simulation runs, its largest step, and
whether Start waits for the play button (see kisim.session.run_settings).

KiCad's plugin buttons cannot change, so they cannot show KiSim's state. This window can: it is
there only while KiSim runs, and its first button shows a play icon while paused. What its
buttons do is up to whoever opens it, so it knows nothing about how KiSim runs.

It sits above other windows and can be dragged by its grip. It opens where it was last dragged
to, kept in the user's settings folder, or at the top right of the screen the first time. A spot
that is off the screen now, say after unplugging a monitor, is pulled back onto it.
Without a display or Tk it does nothing, and the simulation runs as before.
"""

from __future__ import annotations

import json
import math
import os
import sys
from collections.abc import Callable
from pathlib import Path

from kisim.circuit.units import si
from kisim.session.run_settings import AUTO, RunSettings, speed_text, step_speed, step_step

MARGIN = 24  # pixels from the screen's right and top edges
BACKGROUND = "#3a3a3a"
HOVER = "#505050"
ICON_SIZE = (46, 40)  # pixels
COLORS = {
    "pause": "#f0f0f0", "resume": "#2ecc71", "restart": "#5dade2", "stop": "#ff5a4f",
    "settings": "#c8c8c8",
}  # fmt: skip
SETTINGS_BACKGROUND = "#303030"
VALUE_BACKGROUND = "#222222"
TEXT = "#f0f0f0"
DIM = "#a0a0a0"
FONT = ("", 9)
BOLD = ("", 9, "bold")
SMALL = ("", 8)


def settings_path() -> Path:
    """Where the panel's position is kept: per user, not per project."""
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "kisim" / "panel.json"


def load_position() -> tuple[int, int] | None:
    try:
        data = json.loads(settings_path().read_text())
        return int(data["x"]), int(data["y"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save_position(x: int, y: int) -> None:
    path = settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(json.dumps({"x": x, "y": y}) + "\n")
        os.replace(temporary, path)
    except OSError:
        pass  # a read-only home just means the panel forgets


def placed(
    saved: tuple[int, int] | None, size: tuple[int, int], screen: tuple[int, int]
) -> tuple[int, int]:
    """Where to open a window of `size` on a `screen`: at `saved`, kept wholly on the screen,
    or at the top right."""
    width, height = size
    if saved is None:
        return max(screen[0] - width - MARGIN, 0), MARGIN
    x = min(max(saved[0], 0), max(screen[0] - width, 0))
    y = min(max(saved[1], 0), max(screen[1] - height, 0))
    return x, y


class Panel:
    def __init__(
        self,
        on_pause: Callable[[], object],
        on_stop: Callable[[], object],
        on_restart: Callable[[], object] | None = None,
        settings: RunSettings | None = None,
        on_settings: Callable[[str], object] | None = None,
        timed: bool = False,
        current_step: Callable[[], float] | None = None,
    ):
        """`on_pause` runs when pause or resume is clicked, `on_stop` when stop is, and
        `on_restart` when restart is. Without `on_restart` there is no restart button.

        With `settings`, a gear button opens a section to change them. The panel changes
        `settings` itself, then calls `on_settings` with the name of what changed: "speed",
        "step" or "start_paused". `timed` says the circuit runs over time, as only then do speed
        and step mean anything, and `current_step()` gives the step the simulation uses now."""
        self._on_pause, self._on_stop, self._on_restart = on_pause, on_stop, on_restart
        self._settings = settings
        self._on_settings = on_settings or (lambda _name: None)
        self._timed = timed
        self._current_step = current_step or (lambda: 0.0)
        self._section = None  # the settings section, while it is open
        self._gear = None
        self._values: dict[str, object] = {}
        self._root = None
        self._pause = None
        self._probe = None
        self._paused: bool | None = None
        self._reading: str | None = None
        self._grab = (0, 0)
        try:
            import tkinter as tk

            self._open(tk)
        except Exception:  # no tkinter, no display, or Tk refused: run without the window
            self.close()

    def _open(self, tk) -> None:
        root = tk.Tk()
        self._root = root
        root.title("KiSim")
        root.overrideredirect(True)  # no title bar, and no taskbar entry
        root.attributes("-topmost", True)

        frame = tk.Frame(root, bg=BACKGROUND, padx=4, pady=4)
        frame.pack(fill="x")
        grip = tk.Label(
            frame, text="\u283f", fg="#bbbbbb", bg=BACKGROUND, cursor="fleur", font=("", 18)
        )
        grip.pack(side="left", padx=(2, 6))
        for widget in (frame, grip):
            widget.bind("<Button-1>", self._press)
            widget.bind("<B1-Motion>", self._drag)
            widget.bind("<ButtonRelease-1>", self._release)

        self._pause = _IconButton(tk, frame, "pause", lambda: self._on_pause())
        self._pause.pack(side="left")
        if self._on_restart is not None:
            restart = _IconButton(tk, frame, "restart", lambda: self._on_restart())
            restart.pack(side="left", padx=(4, 0))
        _IconButton(tk, frame, "stop", lambda: self._on_stop()).pack(side="left", padx=(4, 0))
        if self._settings is not None:
            self._gear = _IconButton(tk, frame, "settings", self._toggle_settings)
            self._gear.pack(side="left", padx=(10, 0))
        self._bar = frame
        self._probe = tk.Label(
            root, fg="#ffffff", bg=BACKGROUND, anchor="w", justify="left", padx=8, pady=2
        )  # packed only once there is a reading
        self._probe.bind("<Button-1>", self._press)  # the reading drags like the grip
        self._probe.bind("<B1-Motion>", self._drag)
        self._probe.bind("<ButtonRelease-1>", self._release)

        root.update_idletasks()
        # No wider than the icons, or a long message would run off the screen's edge
        self._probe.configure(wraplength=root.winfo_reqwidth() - 20)
        x, y = placed(
            load_position(),
            (root.winfo_reqwidth(), root.winfo_reqheight()),
            (root.winfo_vrootwidth(), root.winfo_vrootheight()),  # all monitors together
        )
        root.geometry(f"+{x}+{y}")
        root.update()

    @property
    def root(self):
        """The Tk root, for other windows such as scopes, or None without Tk."""
        return self._root

    def update(self, paused: bool, reading: str = "") -> None:
        """Show `paused` and the probe `reading`, and handle clicks. Call it often, as Tk does
        nothing in between."""
        if self._root is None:
            return
        try:
            if paused != self._paused:
                self._pause.show("resume" if paused else "pause")
                self._paused = paused
            if self._section is not None:
                self._refresh_settings()  # the step may change by itself, for a scope
            if reading != self._reading:
                self._probe.configure(text=reading)
                if reading:
                    self._probe.pack(fill="x")
                else:
                    self._probe.pack_forget()
                self._reading = reading
        except Exception:  # the window went away; carry on without it
            self.close()
        self.serve()

    def serve(self) -> None:
        """Let Tk handle what has happened in any of KiSim's windows, and draw them."""
        if self._root is None:
            return
        try:
            self._root.update()
        except Exception:  # the window went away; carry on without it
            self.close()

    def close(self) -> None:
        if self._root is not None:
            try:
                self._root.destroy()
            except Exception:
                pass
        self._root = None

    # --- Settings

    def _toggle_settings(self) -> None:
        """Open the settings section under the icons, or close it."""
        if self._section is not None:
            self._section.destroy()
            self._section = None
            self._gear.set_active(False)
            return
        import tkinter as tk

        section = tk.Frame(self._root, bg=SETTINGS_BACKGROUND, padx=10, pady=6)
        section.pack(fill="x", after=self._bar)
        section.columnconfigure(1, weight=1)
        self._section = section
        self._gear.set_active(True)
        row = 0
        if self._timed:
            row = self._setting_row(section, row, "Speed", "speed", self._change_speed)
            self._caption(section, row, "simulated time per real second")
            row = self._setting_row(section, row + 1, "Largest step", "step", self._change_step)
            self._values["step_note"] = self._caption(section, row, "")
            row += 1
        else:
            tk.Label(
                section, text="No timed parts: each click solves a steady state,\n"
                "so speed and step do not apply.",
                bg=SETTINGS_BACKGROUND, fg=DIM, font=SMALL, justify="left",
            ).grid(row=row, column=0, columnspan=3, sticky="w")  # fmt: skip
            row += 1
        paused = tk.Label(section, text="", bg=SETTINGS_BACKGROUND, fg=TEXT, font=FONT,
                          cursor="hand2", anchor="w")  # fmt: skip
        paused.grid(row=row, column=0, columnspan=3, sticky="w", pady=(6, 0))
        paused.bind("<Button-1>", lambda _: self._change_start_paused())
        self._values["start_paused"] = paused
        self._caption(section, row + 1, "Start waits for \u25b6, to set things up first")
        self._refresh_settings()

    def _setting_row(self, parent, row: int, text: str, key: str, step) -> int:
        """A labelled value between \u2212 and + buttons. Gives the next free row."""
        import tkinter as tk

        tk.Label(parent, text=text, bg=SETTINGS_BACKGROUND, fg=TEXT, font=FONT, anchor="w").grid(
            row=row, column=0, sticky="w", padx=(0, 10), pady=(4, 0)
        )
        box = tk.Frame(parent, bg=SETTINGS_BACKGROUND)
        box.grid(row=row, column=1, sticky="e", pady=(4, 0))
        _text_button(tk, box, "\u2212", lambda: step(-1)).pack(side="left")
        value = tk.Label(box, text="", bg=VALUE_BACKGROUND, fg=TEXT, font=BOLD, width=8)
        value.pack(side="left", padx=2)
        _text_button(tk, box, "+", lambda: step(1)).pack(side="left")
        for widget in (box, value):
            widget.bind("<Button-4>", lambda _: step(1))
            widget.bind("<Button-5>", lambda _: step(-1))
            widget.bind("<MouseWheel>", lambda e: step(1 if e.delta > 0 else -1))
        self._values[key] = value
        return row + 1

    def _caption(self, parent, row: int, text: str):
        import tkinter as tk

        label = tk.Label(parent, text=text, bg=SETTINGS_BACKGROUND, fg=DIM, font=SMALL,
                         anchor="w", justify="left")  # fmt: skip
        label.grid(row=row, column=0, columnspan=3, sticky="w")
        return label

    def _change_speed(self, by: int) -> None:
        speed = step_speed(self._settings.speed, by)
        if speed != self._settings.speed:
            self._settings.speed = speed
            self._on_settings("speed")
        self._refresh_settings()

    def _change_step(self, by: int) -> None:
        step = step_step(self._settings.step, by, self._current_step())
        if step != self._settings.step:
            self._settings.step = step
            self._on_settings("step")
        self._refresh_settings()

    def _change_start_paused(self) -> None:
        self._settings.start_paused = not self._settings.start_paused
        self._on_settings("start_paused")
        self._refresh_settings()

    def _refresh_settings(self) -> None:
        if self._section is None:
            return
        s, v = self._settings, self._values
        if self._timed:
            v["speed"].configure(text=speed_text(s.speed))
            v["step"].configure(text="Auto" if s.step == AUTO else si(s.step, "s"))
            now = si(self._current_step(), "s")
            note = (
                f"picked from the circuit and scopes: now {now}" if s.step == AUTO
                else f"now {now}; a change restarts from 0 s"
            )  # fmt: skip
            if v["step_note"].cget("text") != note:
                v["step_note"].configure(text=note)
        mark = "\u2611" if s.start_paused else "\u2610"
        v["start_paused"].configure(text=f"{mark}  Start paused")

    def _press(self, event) -> None:
        self._grab = (event.x_root - self._root.winfo_x(), event.y_root - self._root.winfo_y())

    def _release(self, event) -> None:
        save_position(self._root.winfo_x(), self._root.winfo_y())

    def _drag(self, event) -> None:
        self._root.geometry(f"+{event.x_root - self._grab[0]}+{event.y_root - self._grab[1]}")


def _text_button(tk, parent, text: str, command):
    button = tk.Label(parent, text=text, bg=BACKGROUND, fg=TEXT, font=BOLD, width=2,
                      cursor="hand2")  # fmt: skip
    button.bind("<Button-1>", lambda _: command())
    button.bind("<Enter>", lambda _: button.configure(bg=HOVER))
    button.bind("<Leave>", lambda _: button.configure(bg=BACKGROUND))
    return button


class _IconButton:
    """A flat button that shows an icon drawn with Tk's own shapes, so it needs no image files."""

    def __init__(self, tk, parent, icon: str, command):
        width, height = ICON_SIZE
        self._canvas = tk.Canvas(
            parent, width=width, height=height, bg=BACKGROUND, highlightthickness=0,
            cursor="hand2",
        )  # fmt: skip
        self._command = command
        self._active = False  # shown lit, such as the gear while the settings are open
        self._canvas.bind("<Enter>", lambda _: self._canvas.configure(bg=HOVER))
        self._canvas.bind(
            "<Leave>", lambda _: self._canvas.configure(bg=HOVER if self._active else BACKGROUND)
        )
        self._canvas.bind("<ButtonRelease-1>", self._click)
        self.icon = ""
        self.show(icon)

    def pack(self, **options) -> None:
        self._canvas.pack(**options)

    def set_active(self, active: bool) -> None:
        self._active = active
        self._canvas.configure(bg=HOVER if active else BACKGROUND)

    def show(self, icon: str) -> None:
        """Draw `icon`: pause, resume, restart, stop or settings."""
        if icon == self.icon:
            return
        self.icon = icon
        canvas, color = self._canvas, COLORS[icon]
        canvas.delete("all")
        cx, cy = ICON_SIZE[0] / 2, ICON_SIZE[1] / 2
        if icon == "pause":
            for x in (cx - 10, cx + 3):
                canvas.create_rectangle(x, cy - 13, x + 7, cy + 13, fill=color, outline="")
        elif icon == "resume":
            canvas.create_polygon(
                cx - 9, cy - 14, cx - 9, cy + 14, cx + 14, cy, fill=color, outline=""
            )
        elif icon == "restart":
            # A circle almost closed, clockwise, with the arrowhead at the top
            r = 11
            canvas.create_arc(
                cx - r, cy - r + 2, cx + r, cy + r + 2, start=80, extent=290,
                style="arc", outline=color, width=4,
            )  # fmt: skip
            canvas.create_polygon(
                cx, cy - r - 5, cx, cy - r + 9, cx + 9, cy - r + 2, fill=color, outline=""
            )
        elif icon == "settings":
            # A gear: a ring with eight square teeth
            canvas.create_oval(cx - 8, cy - 8, cx + 8, cy + 8, outline=color, width=4)
            for k in range(8):
                angle = math.pi * k / 4
                ux, uy = math.cos(angle), math.sin(angle)
                vx, vy = -uy * 2.8, ux * 2.8
                inner, outer = 8, 13
                canvas.create_polygon(
                    cx + ux * inner + vx, cy + uy * inner + vy,
                    cx + ux * outer + vx, cy + uy * outer + vy,
                    cx + ux * outer - vx, cy + uy * outer - vy,
                    cx + ux * inner - vx, cy + uy * inner - vy,
                    fill=color, outline="",
                )  # fmt: skip
        else:
            canvas.create_rectangle(cx - 11, cy - 11, cx + 11, cy + 11, fill=color, outline="")

    def _click(self, event) -> None:
        # Like a real button: only if released over it
        if 0 <= event.x < ICON_SIZE[0] and 0 <= event.y < ICON_SIZE[1]:
            self._command()
