"""An ideal DC voltage source, or a battery. KiSim.V is the voltage.

During a run its − and + buttons step the voltage, and it can be typed: see DcSource."""

from __future__ import annotations

import re

from kisim.circuit.units import read_value
from kisim.library.sources.dc import DcSource

NUMBER = r"(?<![\w.])[-+]?(?:\d+(?:\.\d+)?|\.\d+)"
IN_VOLTS = re.compile(rf"{NUMBER}\s*[pnu\u00b5\u03bcmkM]?V\d*(?!\w)")  # 9V, 500 mV, 3V3
PLAIN = re.compile(rf"{NUMBER}(?![\w.])")  # 9


def volts_in(text: str) -> str | None:
    """The volts a Value such as "9V", "Li-ion 3.7 V" or "5" gives, as a plain number, or None."""
    try:
        return f"{read_value(text, 'V'):.12g}"  # nothing but the voltage
    except ValueError:
        pass
    found = IN_VOLTS.search(text) or PLAIN.search(text)
    return f"{read_value(found.group(), 'V'):.12g}" if found else None


class VoltageSource(DcSource):
    role = "vsource"
    pins = (("+", "1"), ("-", "2"))
    stock = frozenset({"Simulation_SPICE:VDC", "Device:Battery", "Device:Battery_Cell"})
    source_field = "KiSim.V"
    unit = "V"
    what = "voltage"
    example = "5"
    from_zero = (10.0, 0.5)

    def stock_fields(self, value, sim_params, symbol=""):
        # KiCad's own simulator keeps the voltage in Sim.Params as dc=5; else try the Value
        dc = re.search(r"\bdc\s*=\s*(\S+)", sim_params, re.IGNORECASE)
        volts = (dc and volts_in(dc.group(1))) or volts_in(value)
        if not volts:
            return None  # no voltage to go on; let model.build() say what to fix
        return {"KiSim.Role": self.role, "KiSim.V": volts}

    def spice(self, name, nodes, params):
        plus, minus = nodes
        return [f"v{name} {plus} {minus} {params['start']:.12g}"]

    def results(self, currents, voltages, params):
        # The current into the plus pin; a source's is more useful going out of it
        return {"i": -currents[0], "v": voltages[0] - voltages[1]}

    def apply_input(self, name, state, params):
        return [f"alter v{name} = {state:.12g}"]


KIND = VoltageSource()
