"""A resistor. The resistance is the symbol's Value, such as 330, 4k7 or 1 Mohm."""

from __future__ import annotations

from kisim.circuit.errors import ModelError
from kisim.circuit.units import parse_value
from kisim.library.kind import Kind


class Resistor(Kind):
    role = "resistor"
    pins = (("1",), ("2",))
    stock = frozenset(
        {"Device:R", "Device:R_Small", "Device:R_US", "Device:R_Small_US", "Device:R_45deg"}
    )

    def params(self, part):
        try:
            ohms = parse_value(part.value)
        except ValueError:
            raise ModelError(f"cannot read '{part.value}' as a resistance") from None
        if ohms <= 0:
            raise ModelError("resistance must be above zero")
        return {"ohms": ohms}

    def spice(self, name, nodes, params):
        plus, minus = nodes
        return [f"r{name} {plus} {minus} {params['ohms']:.12g}"]

    def fixed_ohms(self, params):
        return params["ohms"]


KIND = Resistor()
