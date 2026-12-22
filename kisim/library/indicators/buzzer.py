"""A buzzer. KiSim.V and KiSim.I are its rating, read from a Value such as 5V 30mA, else 5 V and
30 mA. It is a fixed resistance, V over I. It reports `on` as 1 while at least half its rated
current flows from + to -, and keeps KiCad's drawing: add KiSim.Probe=i to see its current."""

from __future__ import annotations

from kisim.library.kind import Kind
from kisim.library.ratings import rated_fields, rated_params

SOUNDS_FROM = 0.5  # of the rated current


class Buzzer(Kind):
    role = "buzzer"
    pins = (("+", "1"), ("-", "2"))
    stock = frozenset({"Device:Buzzer"})

    def stock_fields(self, value, sim_params, symbol=""):
        return {"KiSim.Role": self.role, **rated_fields(value, "5", "0.03")}

    def params(self, part):
        return rated_params(part)

    def spice(self, name, nodes, params):
        plus, minus = nodes
        return [f"r{name} {plus} {minus} {params['ohms']:.12g}"]

    def results(self, currents, voltages, params):
        values = super().results(currents, voltages, params)
        return {**values, "on": float(values["i"] >= SOUNDS_FROM * params["amps"])}


KIND = Buzzer()
