"""What sensors share: the quantities they sense, such as a temperature, set by hand in a run.

A sensor lists its Quantity objects. Sensor gives each a KiSim field for its value at Start, and
the − and + buttons and typed values during a run. A sensor of several quantities shows one at a
time; clicking its body moves on to the next.

Sensor is for any part that senses. AnalogOutput and Resistive are the two common ways an analog
one answers: with a voltage, or by changing its resistance.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from kisim.circuit.errors import ModelError
from kisim.circuit.units import read_value
from kisim.library.kind import Kind

LADDER = (1.0, 2.0, 5.0)


@dataclass(frozen=True)
class Quantity:
    name: str  # as code names it, such as "temperature"; its field is KiSim.Temperature
    unit: str
    default: float
    low: float
    high: float
    # What − and + change it by, or None to go 0, 1, 2, 5, 10, 20..., for one spanning decades
    step: float | None = 1.0

    @property
    def field(self) -> str:
        return f"KiSim.{self.name[:1].upper()}{self.name[1:]}"

    def text(self, value: float) -> str:
        return f"{value:.6g} {self.unit}"

    def read(self, text: str) -> float:
        """The value `text` gives, such as "21.5" or "21.5 °C". Raises ValueError saying what is
        wrong with it."""
        number = text.strip()
        if number.lower().endswith(self.unit.lower()):
            number = number[: len(number) - len(self.unit)]
        try:
            value = read_value(number, "")
        except ValueError:
            example = self.text(self.default)
            raise ValueError(f"Cannot read \u201c{text.strip()}\u201d. Try {example}.") from None
        if not self.low <= value <= self.high:  # also true of nan
            raise ValueError(f"It must be from {self.text(self.low)} to {self.text(self.high)}.")
        return value

    def moved(self, value: float, steps: int) -> float:
        """`value` after `steps` presses of + (or of −, below 0), kept in range."""
        if self.step is not None:
            value = float(f"{value + steps * self.step:.10g}")
        else:
            for _ in range(abs(steps)):
                value = _rung(value, up=steps > 0)
        return min(max(value, self.low), self.high)


def _rung(value: float, up: bool) -> float:
    """The next of 0, 1, 2, 5, 10, 20... above or below `value`."""
    if value < 1 or (value <= 1 and not up):
        return 1.0 if up else 0.0
    power = math.floor(math.log10(value))
    rungs = [float(f"{m}e{e}") for e in (power - 1, power, power + 1) for m in LADDER]
    if up:
        return min(r for r in rungs if r > value * (1 + 1e-9))
    return max(r for r in rungs if r < value * (1 - 1e-9))


class Sensor(Kind):
    """Its params() must include those of sensed(). Its input is which quantity its buttons
    change, and every quantity's value."""

    quantities: tuple[Quantity, ...] = ()
    adjustable = True

    @property
    def clickable(self) -> bool:
        return len(self.quantities) > 1

    def sensed(self, part, **ranges: tuple[float, float]) -> dict:
        """Params with the part's quantities and starting values, read from its fields. `ranges`
        narrows a quantity to what this part number can sense, as temperature=(-40, 125)."""
        quantities, start = [], []
        for quantity in self.quantities:
            if quantity.name in ranges:
                low, high = ranges[quantity.name]
                quantity = replace(quantity, low=low, high=high)
            text = part.fields.get(quantity.field, "").strip()
            try:
                start.append(quantity.read(text) if text else quantity.default)
            except ValueError as error:
                raise ModelError(f"{quantity.field}: {error}") from None
            quantities.append(quantity)
        return {"quantities": tuple(quantities), "start": tuple(start)}

    def values(self, state, params) -> dict[str, float]:
        """Every quantity's value, by name."""
        return {q.name: value for q, value in zip(params["quantities"], state[1])}

    def initial_input(self, params):
        return (0, params["start"])

    def click(self, state):
        chosen, values = state
        return ((chosen + 1) % len(values), values)

    def adjust(self, state, steps, params):
        chosen, values = state
        return self._with(state, params["quantities"][chosen].moved(values[chosen], steps))

    def typed(self, text, state, params):
        return self._with(state, params["quantities"][state[0]].read(text))

    def setting(self, state, params):
        chosen, values = state
        return params["quantities"][chosen].text(values[chosen])

    @staticmethod
    def _with(state, value: float):
        chosen, values = state
        return (chosen, (*values[:chosen], value, *values[chosen + 1 :]))


class AnalogOutput(Sensor):
    """A sensor with a supply, a ground and a voltage output. A subclass gives volts().

    Its params() must also include `supply`, the lowest and highest supply volts it works from,
    `headroom`, how near its output gets to the supply in volts, `amps`, its own supply current,
    and `ohms`, its output resistance.

    Below its lowest supply the output is 0 V. Its load's current is not drawn from the supply.
    """

    pins = (
        ("+Vs", "+V_{S}", "V_{DD}", "VDD", "VCC", "V+"),
        ("V_{OUT}", "VOUT", "OUT"),
        ("GND",),
    )

    def volts(self, values: dict[str, float], params: dict) -> float:
        """The output for these values, if the supply allows it."""
        raise NotImplementedError(self.role)

    def spice(self, name, nodes, params):
        supply, output, ground = nodes
        volts = self.volts(self.values(self.initial_input(params), params), params)
        across = f"v({supply},{ground})"
        # Just under, so that a supply of exactly the least is enough despite rounding
        on = f"({across} >= {params['supply'][0] * 0.999:.6g})"
        limit = f"max({across} - {params['headroom']:.6g}, 0)"
        return [
            f"vq{name} q{name} 0 {volts:.12g}",  # the wanted output, which apply_input() alters
            f"bo{name} o{name} {ground} v = {on} ? min(max(v(q{name}), 0), {limit}) : 0",
            f"ro{name} o{name} {output} {params['ohms']:.6g}",
            f"bi{name} {supply} {ground} i = {on} ? {params['amps']:.6g} : 0",
        ]

    def apply_input(self, name, state, params):
        return [f"alter vq{name} = {self.volts(self.values(state, params), params):.12g}"]

    def results(self, currents, voltages, params):
        """i is the supply current, and v the output voltage."""
        _, output, ground = voltages
        return {"i": currents[0], "v": output - ground}


class Resistive(Sensor):
    """A two-pin sensor whose resistance follows what it senses. A subclass gives ohms()."""

    pins = (("1",), ("2",))

    def ohms(self, values: dict[str, float], params: dict) -> float:
        raise NotImplementedError(self.role)

    def spice(self, name, nodes, params):
        ohms = self.ohms(self.values(self.initial_input(params), params), params)
        return [f"r{name} {nodes[0]} {nodes[1]} {ohms:.12g}"]

    def apply_input(self, name, state, params):
        return [f"alter r{name} = {self.ohms(self.values(state, params), params):.12g}"]
