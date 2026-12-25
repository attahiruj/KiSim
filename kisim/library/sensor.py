"""What sensors share: the quantities they sense, such as a temperature, set by hand in a run.

A sensor lists its Quantity objects. Sensor gives each a KiSim field for its value at Start, and
the − and + buttons and typed values during a run. A sensor of several quantities shows one at a
time; clicking its body moves on to the next.

Sensor is for any part that senses. AnalogOutput and Resistive are the two common ways an analog
one answers: with a voltage, or by changing its resistance.
"""

from __future__ import annotations

from dataclasses import replace

from kisim.circuit.errors import ModelError
from kisim.circuit.quantity import Quantity
from kisim.library.kind import Kind


class Sensor(Kind):
    """Its params() must include those of sensed(). Its input is which quantity its buttons
    change, and every quantity's value."""

    quantities: tuple[Quantity, ...] = ()
    adjustable = True

    @property
    def clickable(self) -> bool:
        return len(self.quantities) > 1

    def sensed(self, part, **ranges: tuple[float, float] | None) -> dict:
        """Params with the part's quantities and starting values, read from its fields. `ranges`
        narrows a quantity to what this part number can sense, as temperature=(-40, 125), or
        leaves out one it does not sense, as humidity=None."""
        quantities, start = [], []
        for quantity in self.quantities:
            if quantity.name in ranges:
                if ranges[quantity.name] is None:
                    continue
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

    def quantity(self, state, params):
        return params["quantities"][state[0]]

    def value(self, state, params):
        return state[1][state[0]]

    def with_value(self, state, value, params):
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
