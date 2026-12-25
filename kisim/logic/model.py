"""What a chip's behaviour is written with: a Model, and its Pins.

    class Blinker(Model):
        def start(self):
            self.toggle(True)

        def toggle(self, on):
            self.pin("OUT").drive(on)
            self.after(0.5, lambda: self.toggle(not on))

A model never waits or polls: it asks to be called, by after() or a pin's watch(). It is made
afresh whenever its chip gets power, and start() is called then. Without power, its pins let go
and nothing it asked for happens.
"""

from __future__ import annotations

from collections.abc import Callable

from kisim.logic.scheduler import Event

LOW, HIGH = 0.3, 0.7  # of the supply: below reads low, above reads high, between keeps the last


class Pin:
    """One pin. `up` and `down` are how strongly it pulls to its supply and to ground, in
    siemens: a driven pin has one of them, a pull-up a small `up`, and a pin let go neither."""

    def __init__(
        self,
        name: str,
        connected: bool = True,
        ohms: float = 25.0,
        thresholds: tuple[float, float] = (LOW, HIGH),
    ):
        self.name = name
        self.connected = connected
        self.volts = 0.0  # to the chip's ground
        self.high = False
        self.up = self.down = 0.0
        self.changed: Callable[[Pin], None] | None = None  # for whoever runs the model
        # The other pins on its net, if only chips' pins are on that, and what reads this one as
        # part of a bus. By these a processor may hand over whole bytes: see whole_bytes.py
        self.peers: list[Pin] | None = None if connected else []
        self.device = None
        self._ohms = ohms
        self._low, self._high = thresholds
        self._driven: bool | None = None
        self._pull = (0.0, 0.0)
        self._watchers: list[Callable[[bool], None]] = []

    def drive(self, high: bool) -> None:
        """Hold the pin high or low."""
        self._driven = bool(high)
        self._update()

    def release(self) -> None:
        """Let go, leaving the pin to its pull, if any, and to the rest of the circuit."""
        self._driven = None
        self._update()

    def pull(self, up: float | None = None, down: float | None = None) -> None:
        """Pull through this many ohms while the pin is not driven. No arguments: do not."""
        self._pull = (1 / up if up else 0.0, 1 / down if down else 0.0)
        self._update()

    def watch(self, action: Callable[[bool], None]) -> None:
        """Call `action` with True or False each time the pin turns high or low."""
        self._watchers.append(action)

    def sense(self, volts: float, supply: float) -> None:
        """The pin's voltage, for whoever runs the model."""
        self.volts = volts
        high = volts > (self._low if self.high else self._high) * supply
        if high != self.high:
            self.high = high
            for action in list(self._watchers):
                action(high)

    def _update(self) -> None:
        if self._driven is None:
            up, down = self._pull
        else:
            up, down = (1 / self._ohms, 0.0) if self._driven else (0.0, 1 / self._ohms)
        if (up, down) != (self.up, self.down):
            self.up, self.down = up, down
            if self.changed is not None:
                self.changed(self)


class Model:
    """A chip's behaviour. Subclasses override start(), and get `params`, the part's."""

    def __init__(self, params: dict):
        self.params = params
        self.pins: dict[str, Pin] = {}
        self.quantities: dict[str, float] = {}  # what a sensor senses now, by name
        self.supply = 0.0  # volts
        self._scheduler = None
        self._guard = None
        self._events: list[Event] = []
        self._runners: list[_Guarded] = []

    def start(self) -> None:
        """The chip has just got power."""

    def stop(self) -> None:
        """The chip has lost its power."""

    def sensed(self) -> None:
        """What it senses was changed by hand. Most sensors just read quantities when asked."""

    # --- For start() and what it sets going

    @property
    def now(self) -> float:
        """Simulated seconds since the run began."""
        return self._scheduler.now

    def pin(self, name: str) -> Pin:
        """A pin by the name its kind gives it. One left unconnected works, but does nothing."""
        return self.pins[name]

    def after(self, seconds: float, action: Callable[[], None]) -> Event:
        """Call `action` in this many simulated seconds, unless the event is cancelled first."""
        event = self._scheduler.at(self.now + seconds, lambda: self._guard(action))
        self._events = [e for e in self._events if e.action is not None]
        self._events.append(event)
        return event

    def run_beside(self, runner) -> None:
        """Run a processor along with the events (see kisim.logic.scheduler.Runner)."""
        beside = _Guarded(runner, self._guard)
        self._runners.append(beside)
        self._scheduler.runners.append(beside)

    # --- For whoever runs the model

    def attach(self, scheduler, guard: Callable[[Callable[[], None]], None]) -> None:
        """`guard` runs an action of the model's, and says whose it is if it fails."""
        self._scheduler, self._guard = scheduler, guard

    def detach(self) -> None:
        """Forget all it asked for, and let go of its pins."""
        self.stop()
        for runner in self._runners:
            self._scheduler.runners.remove(runner)
        self._runners = []
        for event in self._events:
            event.cancel()
        self._events = []
        for pin in self.pins.values():
            pin.pull()
            pin.release()
            pin.changed = None


class _Guarded:
    """A model's runner, whose failures are put down to the model's part."""

    def __init__(self, runner, guard):
        self._runner, self._guard = runner, guard

    @property
    def time(self) -> float:
        return self._runner.time

    def run(self, until: float) -> None:
        self._guard(lambda: self._runner.run(until))
