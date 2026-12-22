"""A fuse. Its Value is the current it blows at, such as 500mA or 1A. Once blown it stays open
until clicked, and clicking an intact fuse blows it, to try a fault."""

from __future__ import annotations

from kisim.circuit.errors import ModelError
from kisim.circuit.units import parse_value
from kisim.library.kind import Kind
from kisim.library.sketch import Line

INTACT_OHMS = 0.01
BLOWN_OHMS = 100e6  # finite, so that no net is left floating
BLOWN_COLOR = (220, 40, 40)


class Fuse(Kind):
    role = "fuse"
    pins = (("1",), ("2",))
    stock = frozenset({"Device:Fuse", "Device:Fuse_Small"})
    body_mm = 2.54  # the stock Device:Fuse body is 5.08 mm long

    def params(self, part):
        try:
            amps = parse_value(part.value, "A")
        except ValueError:
            raise ModelError(
                f"cannot read '{part.value}' as the current it blows at, such as 500mA"
            ) from None
        if amps <= 0:
            raise ModelError("the current it blows at must be above zero")
        return {"amps": amps}

    def spice(self, name, nodes, params):
        plus, minus = nodes
        return [f"r{name} {plus} {minus} {INTACT_OHMS}"]

    def initial_input(self, params):
        return False  # intact

    def click(self, state):
        return not state

    def apply_input(self, name, state, params):
        return [f"alter r{name} = {BLOWN_OHMS if state else INTACT_OHMS}"]

    def settle(self, state, values, params):
        return state or abs(values.get("i", 0.0)) > params["amps"]

    def look(self, values, params):
        return bool(values.get("input"))

    def draw(self, values, params, facing):
        """Like the stock Device:Fuse: a box with the element through it. Blown, the element
        breaks in the middle."""
        shapes = [Line(((-1, -0.3), (1, -0.3), (1, 0.3), (-1, 0.3)), closed=True)]
        if self.look(values, params):
            shapes += [
                Line(((-1, 0), (-0.25, 0.2)), color=BLOWN_COLOR),
                Line(((0.25, -0.2), (1, 0)), color=BLOWN_COLOR),
            ]
        else:
            shapes.append(Line(((-1, 0), (1, 0))))
        return shapes


KIND = Fuse()
