"""An ideal DC current source. KiSim.I is the current, such as 10m or 10mA. It flows through the
source from pin 1 to pin 2, along the arrow of KiCad's symbol, and that is its i. Its v is the
voltage it drives: pin 2's over pin 1's.

During a run its − and + buttons step the current, by KiSim.Step if set (such as 100u) or else by
about a tenth of KiSim.I, never past 0."""

from __future__ import annotations

import re

from kisim.circuit import units
from kisim.circuit.errors import ModelError
from kisim.circuit.units import parse_value
from kisim.library.kind import Kind, field
from kisim.library.sources.vsource import step_field, stepped, typed


class CurrentSource(Kind):
    role = "isource"
    pins = (("1",), ("2",))
    stock = frozenset({"Simulation_SPICE:IDC"})
    clickable = False
    adjustable = True

    def stock_fields(self, value, sim_params, symbol=""):
        # KiCad's own simulator keeps the current in Sim.Params as dc=10m; else try the Value
        dc = re.search(r"\bdc\s*=\s*(\S+)", sim_params, re.IGNORECASE)
        for text in ([dc.group(1)] if dc else []) + [value]:
            try:
                return {"KiSim.Role": self.role, "KiSim.I": f"{parse_value(text, 'A'):g}"}
            except ValueError:
                continue
        return None  # no current to go on; let model.build() say what to fix

    def params(self, part):
        text = field(part, "KiSim.I")
        try:
            amps = parse_value(text, "A")
        except ValueError:
            raise ModelError(f"KiSim.I must be a current such as 10m, not '{text}'") from None
        return {"amps": amps, "step": step_field(part, "A") or units.nice_step(amps, 1e-3)}

    def spice(self, name, nodes, params):
        plus, minus = nodes
        return [f"i{name} {plus} {minus} {params['amps']:.12g}"]

    def results(self, currents, voltages, params):
        return {"i": currents[0], "v": voltages[1] - voltages[0]}

    def initial_input(self, params):
        return params["amps"]

    def adjust(self, state, steps, params):
        return stepped(state, steps, params["step"], params["amps"])

    def typed(self, text, state, params):
        return typed(text, "A", params["amps"])

    def apply_input(self, name, state, params):
        return [f"alter i{name} = {state:.12g}"]

    def setting(self, state, params):
        return units.setting(state, "A")


KIND = CurrentSource()
