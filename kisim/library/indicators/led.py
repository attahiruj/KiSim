"""An LED. It glows in its colour, by current, and is drawn by KiSim during a run."""

from __future__ import annotations

import re

from kisim.circuit.errors import ModelError
from kisim.library.kind import Kind, field, number
from kisim.library.light import seen
from kisim.library.sketch import Circle, Line, arrow

FULL_GLOW_CURRENT = 0.010  # amps

# This diode model drops 2.0 V at normal currents. N scales with the wanted forward voltage.
MODEL = "D(IS=1e-18 N={n:.6g} RS=2 CJO=20p)"
N_PER_VOLT = 2.107 / 2.0

# Typical forward voltage by colour, in volts, and the colour it glows in
FORWARD_VOLTS = {
    "red": "2.0",
    "orange": "2.0",
    "yellow": "2.1",
    "green": "2.2",
    "blue": "3.0",
    "white": "3.0",
}
COLORS = {
    "red": (255, 45, 40),
    "green": (50, 255, 90),
    "blue": (70, 140, 255),
    "yellow": (255, 230, 30),
    "orange": (255, 150, 20),
    "white": (255, 255, 230),
}
DEFAULT_COLOR = "red"
HALO_RADIUS = 2.0  # body units
GLOW_RADIUS = 2.6  # of the faint light around a lit LED
CENTRE = 0.6  # how far towards white the middle of a lit LED goes


def glow(current: float) -> float:
    """Brightness from 0 to 1. Depends on current only, never on voltage."""
    return min(max(current / FULL_GLOW_CURRENT, 0.0), 1.0)


class Led(Kind):
    role = "led"
    glows = True
    pins = (("A",), ("K",))
    stock = frozenset(
        {"Device:LED", "Device:LED_Small", "Device:LED_Filled", "Device:LED_Small_Filled"}
    )
    body_mm = 1.27  # the stock Device:LED body is 2.54 mm long

    def stock_fields(self, value, sim_params, symbol=""):
        # A colour named in the Value, such as "LED green", or the default
        words = re.findall(r"[a-z]+", value.lower())
        color = next((word for word in words if word in FORWARD_VOLTS), DEFAULT_COLOR)
        return {"KiSim.Role": self.role, "KiSim.Vf": FORWARD_VOLTS[color], "KiSim.Color": color}

    def params(self, part):
        forward = number(part, "KiSim.Vf")
        if forward <= 0:
            raise ModelError("KiSim.Vf must be above zero")
        return {"vf": forward, "color": field(part, "KiSim.Color")}

    def spice(self, name, nodes, params):
        plus, minus = nodes
        model = MODEL.format(n=params["vf"] * N_PER_VOLT)
        return [f"d{name} {plus} {minus} led{name}", f".model led{name} {model}"]

    def results(self, currents, voltages, params):
        values = super().results(currents, voltages, params)
        return {**values, "glow": glow(values["i"])}

    def look(self, values, params):
        return seen(values.get("glow"))

    def draw(self, values, params, facing):
        """Anode at +x. Lit, the halo fills with its colour, the body is nearly white, and some
        light falls around it."""
        brightness = self.look(values, params)
        lit = COLORS.get(params["color"].lower(), COLORS[DEFAULT_COLOR]) if brightness else None
        centre = lit and tuple(round(c + (255 - c) * CENTRE) for c in lit)
        # Where fills overlap KiCad shows the one drawn first, so the innermost comes first.
        # The halo is always drawn, so at rest it is an outline rather than missing
        shapes = [
            Line(((1, -1), (1, 1), (-1, 0)), closed=True, fill=centre, alpha=brightness),
            Circle((0, 0), HALO_RADIUS, fill=lit, alpha=brightness),
            Line(((-1, -1), (-1, 1))),
            Line(((-1, 0), (1, 0))),
        ]
        if lit:
            shapes.append(Circle((0, 0), GLOW_RADIUS, fill=lit, alpha=brightness * 0.3))
        for x, y in ((0.5, 1.45), (1.25, 0.7)):
            shapes += arrow((x * facing, y), ((x + 0.8) * facing, y + 0.8))
        return shapes


KIND = Led()
