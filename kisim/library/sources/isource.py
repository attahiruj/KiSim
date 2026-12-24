"""An ideal DC current source. KiSim.I is the current, such as 10m or 10mA. It flows through the
source from pin 1 to pin 2, along the arrow of KiCad's symbol, and that is its i. Its v is the
voltage it drives: pin 2's over pin 1's.

During a run its − and + buttons step the current, and it can be typed: see DcSource."""

from __future__ import annotations

import re

from kisim.circuit.units import read_value
from kisim.library.sources.dc import DcSource


class CurrentSource(DcSource):
    role = "isource"
    pins = (("1",), ("2",))
    stock = frozenset({"Simulation_SPICE:IDC"})
    source_field = "KiSim.I"
    unit = "A"
    what = "current"
    example = "10m"
    from_zero = (0.1, 1e-3)

    def stock_fields(self, value, sim_params, symbol=""):
        # KiCad's own simulator keeps the current in Sim.Params as dc=10m; else try the Value
        dc = re.search(r"\bdc\s*=\s*(\S+)", sim_params, re.IGNORECASE)
        for text in ([dc.group(1)] if dc else []) + [value]:
            try:
                return {"KiSim.Role": self.role, "KiSim.I": f"{read_value(text, 'A'):g}"}
            except ValueError:
                continue
        return None  # no current to go on; let model.build() say what to fix

    def spice(self, name, nodes, params):
        plus, minus = nodes
        return [f"i{name} {plus} {minus} {params['start']:.12g}"]

    def results(self, currents, voltages, params):
        return {"i": currents[0], "v": voltages[1] - voltages[0]}

    def apply_input(self, name, state, params):
        return [f"alter i{name} = {state:.12g}"]


KIND = CurrentSource()
