"""A diode: silicon, such as the 1N4148, or Schottky. KiSim.Vf is its forward voltage at
10 mA."""

from __future__ import annotations

import math

from kisim.circuit.errors import ModelError
from kisim.library.kind import Kind, number

THERMAL_VOLTAGE = 0.02585  # at room temperature
VF_CURRENT = 0.010  # amps at which the diode drops KiSim.Vf
SILICON_VF = "0.7"
SCHOTTKY_VF = "0.3"

_STYLES = ("", "_Small", "_Filled", "_Small_Filled")
SCHOTTKY = frozenset(
    {f"Device:D_Schottky{style}" for style in _STYLES} | {f"Diode:1N58{n}" for n in (17, 18, 19)}
)
SILICON = frozenset(
    {f"Device:D{style}" for style in _STYLES}
    | {"Simulation_SPICE:D", "Diode:1N4148", "Diode:1N914"}
    | {f"Diode:1N400{n}" for n in range(1, 8)}
)


def model(forward: float, extra: str = "") -> str:
    """A diode model that drops `forward` volts at VF_CURRENT."""
    saturation = VF_CURRENT / math.exp(forward / THERMAL_VOLTAGE)
    return f"D(IS={saturation:.6g} N=1 RS=0.1 CJO=10p{extra})"


class Diode(Kind):
    role = "diode"
    pins = (("A",), ("K",))
    stock = SILICON | SCHOTTKY

    def stock_fields(self, value, sim_params, symbol=""):
        forward = SCHOTTKY_VF if symbol in SCHOTTKY else SILICON_VF
        return {"KiSim.Role": self.role, "KiSim.Vf": forward}

    def params(self, part):
        forward = number(part, "KiSim.Vf")
        if forward <= 0:
            raise ModelError("KiSim.Vf must be above zero")
        return {"vf": forward}

    def spice(self, name, nodes, params):
        anode, cathode = nodes
        return [f"d{name} {anode} {cathode} dm{name}", f".model dm{name} {model(params['vf'])}"]


KIND = Diode()
