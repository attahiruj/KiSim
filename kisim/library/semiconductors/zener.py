"""A Zener diode. KiSim.Vz is its breakdown voltage, read from a Value such as 5V1, 3.3V or
BZX84C5V1. Its current is positive from cathode to anode, the way it flows while it regulates,
and its voltage is the cathode's over the anode's."""

from __future__ import annotations

import re

from kisim.circuit.errors import ModelError
from kisim.library.kind import Kind, number
from kisim.library.semiconductors.diode import SILICON_VF, model

ZENER_CURRENT = "1m"  # amps at which it drops exactly KiSim.Vz


def breakdown(value: str) -> str | None:
    """The voltage in a Value such as 5V1, 3.3V, 12 V or BZX84C5V1, as text, or None."""
    split = re.search(r"(\d+)V(\d+)", value)
    if split:
        return f"{split.group(1)}.{split.group(2)}"
    plain = re.search(r"(\d+(?:\.\d+)?)\s*V(?![a-z])", value)
    return plain.group(1) if plain else None


class Zener(Kind):
    role = "zener"
    pins = (("K",), ("A",))
    stock = frozenset(
        {f"Device:D_Zener{style}" for style in ("", "_Small", "_Filled", "_Small_Filled")}
    )

    def stock_fields(self, value, sim_params, symbol=""):
        # Without a voltage in the Value, model.build() asks for KiSim.Vz
        volts = breakdown(value)
        return {"KiSim.Role": self.role, **({"KiSim.Vz": volts} if volts else {})}

    def params(self, part):
        volts = number(part, "KiSim.Vz")
        if volts <= 0:
            raise ModelError("KiSim.Vz must be above zero")
        return {"vz": volts}

    def spice(self, name, nodes, params):
        cathode, anode = nodes
        extra = f" BV={params['vz']:.6g} IBV={ZENER_CURRENT}"
        return [
            f"d{name} {anode} {cathode} dz{name}",
            f".model dz{name} {model(float(SILICON_VF), extra)}",
        ]


KIND = Zener()
