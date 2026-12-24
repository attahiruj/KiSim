"""A filament lamp. KiSim.V and KiSim.I are its rating, read from a Value such as 12V 100mA or
6V 3W, else 5 V and 100 mA. It is a fixed resistance, V over I, and glows by current, fully at
its rated current. KiSim draws it during a run."""

from __future__ import annotations

from kisim.library.kind import Kind
from kisim.library.light import seen
from kisim.library.ratings import rated_fields, rated_params
from kisim.library.sketch import Circle, Line

COLOR = (255, 210, 110)  # warm white
HALO_RADIUS = 1.6  # body units


class Lamp(Kind):
    role = "lamp"
    glows = True
    pins = (("+", "1"), ("-", "2"))
    stock = frozenset({"Device:Lamp"})
    body_mm = 2.54  # the stock Device:Lamp's radius

    def stock_fields(self, value, sim_params, symbol=""):
        return {"KiSim.Role": self.role, **rated_fields(value, "5", "0.1")}

    def params(self, part):
        return rated_params(part)

    def spice(self, name, nodes, params):
        plus, minus = nodes
        return [f"r{name} {plus} {minus} {params['ohms']:.12g}"]

    def results(self, currents, voltages, params):
        values = super().results(currents, voltages, params)
        return {**values, "glow": min(abs(values["i"]) / params["amps"], 1.0)}

    def look(self, values, params):
        return seen(values.get("glow"))

    def draw(self, values, params, facing):
        """Like the stock Device:Lamp: a circle with a cross. Lit, it fills and gains a halo."""
        brightness = self.look(values, params)
        lit = COLOR if brightness else None
        # Where fills overlap KiCad shows the one drawn first, so the halo comes last
        halo = [Circle((0, 0), HALO_RADIUS, fill=lit, alpha=brightness / 2)] if lit else []
        return [
            Circle((0, 0), 1.0, fill=lit, alpha=brightness),
            Line(((-0.7, -0.7), (0.7, 0.7))),
            Line(((-0.7, 0.7), (0.7, -0.7))),
        ] + halo


KIND = Lamp()
