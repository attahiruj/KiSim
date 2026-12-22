"""A potentiometer. Its Value is the whole track's resistance. Each click during a run moves the
wiper (pin 2) a tenth of the way along the track, back and forth between pin 3 and pin 1.
KiSim.Position sets where it starts: 0 at pin 3, 1 at pin 1, 0.5 if not set. Its − and +
buttons move the wiper a tenth towards pin 3 or pin 1, stopping at the ends. Its i is the
current into pin 1, and its v is the wiper's voltage over pin 3's."""

from __future__ import annotations

from kisim.circuit import units
from kisim.circuit.errors import ModelError
from kisim.circuit.units import parse_value
from kisim.library.kind import Kind, number
from kisim.library.sketch import Line

STEP = 0.1
SMALLEST_OHMS = 1e-3  # a wiper at the end of the track; ngspice refuses 0 ohms

# The stock US symbol's zigzag, from pin 3 to pin 1
ZIGZAG = (
    (-1, 0), (-0.9, 0), (-0.75, -0.4), (-0.6, 0), (-0.45, 0.4), (-0.3, 0), (-0.15, -0.4), (0, 0),
    (0.15, 0.4), (0.3, 0), (0.45, -0.4), (0.6, 0), (0.75, 0.4), (0.9, 0), (1, 0),
)  # fmt: skip


class Potentiometer(Kind):
    role = "potentiometer"
    pins = (("1",), ("2",), ("3",))
    stock = frozenset(
        {f"Device:R_Potentiometer{style}" for style in ("", "_Small", "_US", "_Trim", "_Trim_US")}
        | {"Simulation_SPICE:Potentiometer"}
    )
    body_mm = 2.54  # half the stock track's length
    frame = (2, 0)  # from pin 3 to pin 1
    side = 1  # towards the wiper
    adjustable = True

    def params(self, part):
        try:
            ohms = parse_value(part.value)
        except ValueError:
            raise ModelError(f"cannot read '{part.value}' as a resistance") from None
        if ohms <= 0:
            raise ModelError("resistance must be above zero")
        position = number(part, "KiSim.Position") if "KiSim.Position" in part.fields else 0.5
        if not 0 <= position <= 1:
            raise ModelError("KiSim.Position must be from 0 to 1")
        from kisim import library  # here, as the library loads this module

        zigzag = library.stock_symbol(part.symbol).endswith("_US")
        return {"ohms": ohms, "position": position, "zigzag": zigzag}

    def spice(self, name, nodes, params):
        top, wiper, bottom = nodes
        upper, lower = self._split(params["ohms"], params["position"])
        return [f"ra{name} {top} {wiper} {upper:.12g}", f"rb{name} {wiper} {bottom} {lower:.12g}"]

    def initial_input(self, params):
        return (params["position"], STEP)  # where the wiper is, and which way it moves next

    def click(self, state):
        position, step = state
        if not 0 <= position + step <= 1 + 1e-9:
            step = -step
        return (round(min(max(position + step, 0.0), 1.0), 6), step)

    def adjust(self, state, steps, params):
        position, step = state
        return (round(min(max(position + steps * STEP, 0.0), 1.0), 6), step)

    def typed(self, text, state, params):
        try:
            percent = units.read_value(text, "")
        except ValueError:
            raise ValueError(f"Cannot read \u201c{text.strip()}\u201d. Try 25 %.") from None
        if not 0 <= percent <= 100:
            raise ValueError("It must be from 0 % to 100 %.")
        return (round(percent / 100, 6), state[1])

    def setting(self, state, params):
        return f"{state[0] * 100:.0f} %"

    def apply_input(self, name, state, params):
        upper, lower = self._split(params["ohms"], state[0])
        return [f"alter ra{name} = {upper:.12g}", f"alter rb{name} = {lower:.12g}"]

    def results(self, currents, voltages, params):
        _, wiper, bottom = voltages
        return {"i": currents[0], "v": wiper - bottom}

    def look(self, values, params):
        state = values.get("input")
        return round(state[0], 2) if isinstance(state, (tuple, list)) else params["position"]

    def draw(self, values, params, facing):
        """Like the stock Device:R_Potentiometer: the track along x from pin 3 to pin 1, and the
        wiper's arrow from y = 1, where its pin ends, to the track at its position."""
        x = 2 * self.look(values, params) - 1
        if params.get("zigzag"):
            track = [Line(ZIGZAG)]
        else:
            track = [Line(((-1, -0.4), (1, -0.4), (1, 0.4), (-1, 0.4)), closed=True)]
        return track + [
            Line(((0, 1.0), (x, 1.0), (x, 0.9))),
            Line(((x, 0.45), (x - 0.2, 0.9), (x + 0.2, 0.9)), closed=True),
        ]

    @staticmethod
    def _split(ohms: float, position: float) -> tuple[float, float]:
        """The resistance from pin 1 to the wiper, and from the wiper to pin 3."""
        return max(ohms * (1 - position), SMALLEST_OHMS), max(ohms * position, SMALLEST_OHMS)


KIND = Potentiometer()
