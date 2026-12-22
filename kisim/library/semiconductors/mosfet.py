"""MOSFETs, N and P channel, enhancement mode. KiSim.Vth is the gate threshold, as a positive
number for both. Each reports its drain current as i, positive in normal use (into an N
channel's drain, out of a P channel's), and its drain to source voltage as v, also positive in
normal use. The body is tied to the source; there is no body diode."""

from __future__ import annotations

from kisim.circuit.errors import ModelError
from kisim.library.kind import Kind, number

DEFAULT_VTH = "2"
# Gate thresholds of stock parts, in volts, typical rather than worst case
THRESHOLDS = {
    "Transistor_FET:2N7000": "2.1",
    "Transistor_FET:2N7002": "2.1",
    "Transistor_FET:BS170": "2.1",
    "Transistor_FET:BSS138": "1.3",
    "Transistor_FET:AO3400A": "1.05",
    "Transistor_FET:IRLZ44N": "1.5",
    "Transistor_FET:IRF540N": "3",
    "Transistor_FET:BSS84": "1.7",
    "Transistor_FET:AO3401A": "0.9",
    "Transistor_FET:IRLML6402": "0.8",
    "Transistor_FET:IRF9540N": "3",
}
# A strong switch: about 0.7 ohm on with 3 V above threshold. Its width and length are
# ngspice's defaults, both 100 um.
MODEL = "{polarity}(LEVEL=1 VTO={vto:.6g} KP=0.5)"


class Mosfet(Kind):
    pins = (("D",), ("G",), ("S",))

    def stock_fields(self, value, sim_params, symbol=""):
        return {"KiSim.Role": self.role, "KiSim.Vth": THRESHOLDS.get(symbol, DEFAULT_VTH)}

    def params(self, part):
        threshold = number(part, "KiSim.Vth")
        if threshold <= 0:
            raise ModelError("KiSim.Vth must be above zero (a P channel's too)")
        return {"vth": threshold}

    def spice(self, name, nodes, params):
        drain, gate, source = nodes
        sign = 1 if self.role == "nmos" else -1
        model = MODEL.format(polarity=self.role, vto=sign * params["vth"])
        return [
            f"m{name} {drain} {gate} {source} {source} mm{name}",
            f".model mm{name} {model}",
        ]

    def results(self, currents, voltages, params):
        sign = 1 if self.role == "nmos" else -1
        drain, _, source = voltages
        return {"i": sign * currents[0], "v": sign * (drain - source)}


class Nmos(Mosfet):
    role = "nmos"
    stock = frozenset(
        {"Device:Q_NMOS", "Simulation_SPICE:NMOS"}
        | {
            f"Transistor_FET:{name}"
            for name in ("2N7000", "2N7002", "BS170", "BSS138", "AO3400A", "IRLZ44N", "IRF540N")
        }
    )


class Pmos(Mosfet):
    role = "pmos"
    stock = frozenset(
        {"Device:Q_PMOS", "Simulation_SPICE:PMOS"}
        | {f"Transistor_FET:{name}" for name in ("BSS84", "AO3401A", "IRLML6402", "IRF9540N")}
    )


KINDS = (Nmos(), Pmos())
