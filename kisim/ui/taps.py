"""Count rapid taps on one spot of the screen, by watching the mouse itself.

KiCad turns two quick clicks into a double click, which it does not tell plugins about: it opens
an editor instead. So once a part or a button KiSim drew has been clicked, KiSim makes it
unclickable for KiCad (see View.lock and View.shield) and counts further presses here, until they
stop or the pointer leaves.

Only the pointer's place and its buttons are read, and only on X11, which KiCad uses on Linux
under Wayland too. Elsewhere the mouse cannot be read: taps while the button is shielded are then
lost, but still open nothing.
"""

from __future__ import annotations

import contextlib
import ctypes
import threading
import time
from collections.abc import Callable

QUIET = 0.5  # seconds without a press that end the taps; longer than a desktop's double click
NEAR = 10  # pixels the pointer may stray between taps; farther apart is no double click
POLL = 0.004  # seconds between looks at the mouse
LEFT, RIGHT = 0x100, 0x400  # X11's Button1Mask and Button3Mask

State = tuple[int, int, bool]  # the pointer's x and y, and whether the left button is down


class Mouse:
    """The pointer and its left button. Use one from a single thread."""

    def __init__(self):
        self._display = None
        self.right = False  # whether the right button was down at the last read()
        with contextlib.suppress(Exception):  # no X11: read() gives None
            x11 = ctypes.CDLL("libX11.so.6")
            x11.XOpenDisplay.restype = ctypes.c_void_p
            x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            x11.XDefaultRootWindow.restype = ctypes.c_ulong
            x11.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_void_p] * 7
            x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
            self._x11, self._display = x11, x11.XOpenDisplay(None)

    def read(self) -> State | None:
        if not self._display:
            return None
        root, child = ctypes.c_ulong(), ctypes.c_ulong()
        x, y, inner_x, inner_y = (ctypes.c_int() for _ in range(4))
        mask = ctypes.c_uint()
        places = (root, child, x, y, inner_x, inner_y, mask)
        window = self._x11.XDefaultRootWindow(self._display)
        if not self._x11.XQueryPointer(self._display, window, *map(ctypes.byref, places)):
            return None
        self.right = bool(mask.value & RIGHT)
        return x.value, y.value, bool(mask.value & LEFT)

    def close(self) -> None:
        if self._display:
            self._x11.XCloseDisplay(self._display)
        self._display = None


class Counter:
    """Presses near where the pointer was at first, given one mouse reading after another."""

    def __init__(self, first: State | None, now: float):
        self._at = first[:2] if first else None
        self.sees = first is not None
        # KiCad reports a click once the button is up, so a button that is down is a new press
        self._down = False
        self._last = now
        self.count = 0
        self.over = False
        if first:
            self.see(first, now)

    @property
    def held(self) -> bool:
        return self._down and not self.over

    def see(self, state: State | None, now: float) -> None:
        if state is not None and self._at is not None:
            x, y, down = state
            if max(abs(x - self._at[0]), abs(y - self._at[1])) > NEAR:
                self.over = True
                return
            if down and not self._down:
                self.count += 1
                self._at = (x, y)
            if down:
                self._last = now
            self._down = down
        if now - self._last > QUIET:
            self.over = True


class Taps:
    """Counts taps in a thread of its own, as a tap is shorter than a redraw can take."""

    def __init__(self, mouse: Callable[[], Mouse] = Mouse):
        self._lock = threading.Lock()
        self._taken = 0
        self._counter: Counter | None = None
        self._stop = False
        self._began = time.monotonic()
        self._thread = threading.Thread(target=self._watch, args=(mouse,), daemon=True)
        self._thread.start()

    def _watch(self, open_mouse) -> None:
        mouse = open_mouse()
        try:
            counter = Counter(mouse.read(), self._began)
            with self._lock:
                self._counter = counter
            while not (counter.over or self._stop):
                time.sleep(POLL)
                state = mouse.read()
                with self._lock:
                    counter.see(state, time.monotonic())
        finally:
            mouse.close()

    def take(self) -> int:
        """How many taps there were since the last call."""
        with self._lock:
            count = self._counter.count if self._counter else 0
            new, self._taken = count - self._taken, count
            return new

    @property
    def held(self) -> bool:
        """Whether the mouse button is down on what is being tapped, since a further tap."""
        with self._lock:
            return self._counter is not None and self._counter.held

    @property
    def sees(self) -> bool:
        """Whether the mouse can be read, so that taps are counted here at all."""
        with self._lock:
            return self._counter is not None and self._counter.sees

    @property
    def over(self) -> bool:
        return not self._thread.is_alive()

    def close(self) -> None:
        self._stop = True
