"""What every kind of part in KiSim's library provides.

A kind is one type of part, such as a resistor or an LED. Its module subclasses Kind, overrides
what it needs, and is listed in kisim.library. Nothing else in KiSim knows about specific kinds.
"""

from __future__ import annotations

from typing import Any

from kisim.circuit.errors import ModelError
from kisim.circuit.quantity import Quantity
from kisim.circuit.schematic import Part
from kisim.library.picture import Picture
from kisim.library.sketch import Shape


class Kind:
    # --- What it is
    role = ""  # the KiSim.Role field value, such as "resistor"
    # Names or numbers each pin may have, in the order spice() and results() take them. A two-pin
    # part lists its plus pin, then its minus pin: current is positive from plus to minus through
    # the part.
    pins: tuple[tuple[str, ...], ...] = ((), ())
    stock: frozenset[str] = frozenset()  # KiCad library symbols it adopts, as "Device:R"

    # --- How it simulates
    in_circuit = True  # False for instruments that only measure
    measures_current = True  # whether KiSim.Probe=i makes sense on it
    default_probe = ""  # what it shows beside itself without a KiSim.Probe field
    # True for parts that only make sense over time, such as a scope or a sine source. A
    # circuit with one runs a real-time transient simulation instead of DC steady states.
    timed = False
    captures = False  # True for instruments whose nets are recorded over time, such as a scope
    # True for probes, which a scope with no inputs wired shows instead, one channel each
    traceable = False

    # True for a light. Its results() give "glow", which over time follows its mean current since
    # it was last drawn, as an eye does, so that a flickering one is dimmer
    glows = False
    # True for a part with a program and a serial port, which gets a window for them, opened by
    # clicking it. Its params have "program", a kisim.mcu.program.Program
    programmable = False

    # --- How it looks during a run. Only parts that are clicked or that change look need this.
    body_mm = 0.0  # half the body length of KiSim's own drawing; 0 keeps the user's drawing
    # The drawing runs along x from the first of these pins to the second (see library.sketch)
    frame = (1, 0)
    # A pin y points towards, for parts whose pins are not all on one line; None uses the
    # screen-based rule in library.sketch
    side: int | None = None

    # True for a part with a picture of itself beside its symbol during a run, such as a display
    pictured = False

    # --- Clicks during a run
    # Whether clicking the part's body changes its input, such as a switch. Parts whose input
    # is a setting, such as a source's voltage, set this False and only take their buttons.
    clickable = True
    # Whether the part shows − and + buttons beside itself during a run, which step its
    # setting down and up, such as a source's voltage or a potentiometer's wiper
    adjustable = False

    def stock_fields(self, value: str, sim_params: str, symbol: str = "") -> dict[str, str] | None:
        """The KiSim fields for a stock `symbol`, such as "Device:R", with this Value and
        Sim.Params, or None if they say too little to go on. Includes KiSim.Role."""
        return {"KiSim.Role": self.role}

    def pins_for(self, name: str = "") -> tuple[tuple[str, ...], ...]:
        """`pins`, for one of the kind's stock symbols or part numbers, where those differ."""
        return self.pins

    def nets(self, part: Part) -> tuple[str, ...]:
        """The net of each pin, in the order of `pins`. "" means ground, filled in once it is
        known."""
        return tuple(net(part, names) for names in self.pins)

    def params(self, part: Part) -> dict[str, Any]:
        """Read and check the part's fields. Raise ModelError to say what to fix."""
        return {}

    def spice(self, name: str, nodes: tuple[str, ...], params: dict) -> list[str]:
        """Netlist lines between `nodes`, one per pin in the order of `pins`. Prefix element
        names with `name`, the part's index, such as f"r{name}", so they stay unique."""
        raise NotImplementedError(self.role)

    def fixed_ohms(self, params: dict) -> float | None:
        """The resistance of a part that is only ever a plain resistor, or None. Nets with just
        chips and such resistors on them can do without ngspice (see kisim.engine.cosim)."""
        return None

    def period(self, params: dict) -> float | None:
        """The shortest time over which the part changes by itself, such as a sine's period,
        so that a transient simulation can take steps small enough. None if it does not."""
        return None

    def timed_problem(self, params: dict) -> str | None:
        """What to fix before the part can run over time, such as a capacitor whose Value
        could not be read but did not matter at DC. None if nothing."""
        return None

    def results(
        self, currents: tuple[float, ...], voltages: tuple[float, ...], params: dict
    ) -> dict[str, float]:
        """What the part reports after a solve: at least i (amps) and v (volts). `currents` flow
        into each pin and `voltages` are each pin's to ground, in the order of `pins`. By default
        i flows into the first pin and v is the first pin's voltage over the second's."""
        return {"i": currents[0], "v": voltages[0] - voltages[1]}

    # --- Clicks during a run. A kind with an input is clickable.

    def initial_input(self, params: dict) -> Any:
        """The input's state at Start, or None if the part takes no input."""
        return None

    def click(self, state: Any) -> Any:
        """The next state after a click."""
        return state

    def springs_back(self, params: dict) -> bool:
        """Whether the part goes back to its initial input by itself soon after a click, such as
        a push button."""
        return False

    def apply_input(self, name: str, state: Any, params: dict) -> list[str]:
        """ngspice commands that put `state` into the circuit."""
        return []

    # --- An adjustable part gives the next three, and gets the rest from them

    def rows(self, state: Any, params: dict) -> tuple[Any, ...]:
        """One state for each row of − and + buttons, for the methods below to be given: they
        are about that row's setting. Whatever they return is a state of the whole part. Most
        parts have one setting, so one row."""
        return (state,)

    def quantity(self, state: Any, params: dict) -> Quantity:
        """What an adjustable part's buttons change, with its unit and limits."""
        raise NotImplementedError(self.role)

    def value(self, state: Any, params: dict) -> float:
        """What that is set to."""
        raise NotImplementedError(self.role)

    def with_value(self, state: Any, value: float, params: dict) -> Any:
        """The state with it set to `value`, which is within its limits."""
        raise NotImplementedError(self.role)

    def adjust(self, state: Any, steps: int, params: dict) -> Any:
        """The next state after pressing − (steps = -1) or + (steps = 1), for adjustable parts."""
        moved = self.quantity(state, params).moved(self.value(state, params), steps)
        return self.with_value(state, moved, params)

    def setting(self, state: Any, params: dict) -> str:
        """The setting shown between an adjustable part's buttons, such as "9 V"."""
        return self.quantity(state, params).text(self.value(state, params))

    def typed(self, text: str, state: Any, params: dict) -> Any:
        """The state for a setting typed by hand, such as "7.5", for adjustable parts. Raises
        ValueError saying what is wrong with it."""
        return self.with_value(state, self.quantity(state, params).read(text), params)

    def settle(self, state: Any, values: dict, params: dict) -> Any:
        """The state the part moves to by itself after a solve with `values`, such as a fuse
        that blows. KiSim solves again until no part changes."""
        return state

    # --- Drawing. Only used when body_mm is above 0.

    def look(self, values: dict, params: dict) -> Any:
        """A summary of how the part looks with `values`. It is redrawn only when this changes."""
        return None

    def draw(self, values: dict, params: dict, facing: int) -> list[Shape]:
        """The part's drawing, in body units (see library.sketch). `facing` is +1 or -1: the
        direction along x that goes right, or up, on screen."""
        return []

    def picture(self, params: dict) -> Picture:
        """What a `pictured` part looks like now. It is redrawn only when look() changes, and must
        always be as big."""
        raise NotImplementedError(self.role)


def net(part: Part, names: tuple[str, ...]) -> str:
    """The net of the pin with one of these names or, failing that, numbers. Names come first,
    because some symbols number a pin as another one is named, such as Device:Lamp's pin 1, -."""
    found = [pin for pin in part.pins if pin.name in names] or [
        pin for pin in part.pins if pin.number in names
    ]
    for pin in found:
        if pin.net is None:
            raise ModelError(f"pin {pin.number} is not connected")
        return pin.net
    raise ModelError(f"has no pin called {' or '.join(names)}")


def field(part: Part, name: str) -> str:
    """A field that must be set."""
    if not part.fields.get(name):
        raise ModelError(f"missing field {name}")
    return part.fields[name]


def number(part: Part, name: str) -> float:
    """A field that must be a number."""
    text = field(part, name)
    try:
        return float(text)
    except ValueError:
        raise ModelError(f"{name} must be a number, not '{text}'") from None
