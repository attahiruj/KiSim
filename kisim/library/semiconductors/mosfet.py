"""MOSFETs, N and P channel, enhancement mode. KiSim.Vth is the gate threshold, as a positive
number for both. Each reports its drain current as i, positive in normal use (into an N
channel's drain, out of a P channel's), and its drain to source voltage as v, also positive in
normal use. The body is tied to the source; there is no body diode."""

from __future__ import annotations

from kisim.circuit.errors import ModelError
from kisim.library.kind import number
from kisim.library.variant import Family, Variant

# A strong switch: about 0.7 ohm on with 3 V above threshold. Its width and length are
# ngspice's defaults, both 100 um.
MODEL = "{polarity}(LEVEL=1 VTO={vto:.6g} KP=0.5)"


def _part(name: str, vth: str) -> Variant:
    return Variant(name, {f"Transistor_FET:{name}"}, vth=vth)


class Mosfet(Family):
    """Each variant's vth is its gate threshold in volts, typical rather than worst case. That is
    all that sets the parts apart, so it is written out as KiSim.Vth, for the user to change."""

    pins = (("D",), ("G",), ("S",))

    def stock_fields(self, value, sim_params, symbol=""):
        variant = self.by_symbol(symbol) or self.variants[0]
        return {"KiSim.Role": self.role, "KiSim.Vth": variant["vth"]}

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
    variants = (
        Variant("NMOS", {"Device:Q_NMOS", "Simulation_SPICE:NMOS"}, vth="2"),
        _part("2N7000", "2.1"),
        _part("2N7002", "2.1"),
        _part("BS170", "2.1"),
        _part("BSS138", "1.3"),
        _part("AO3400A", "1.05"),
        _part("IRLZ44N", "1.5"),
        _part("IRF540N", "3"),
    )


class Pmos(Mosfet):
    role = "pmos"
    variants = (
        Variant("PMOS", {"Device:Q_PMOS", "Simulation_SPICE:PMOS"}, vth="2"),
        _part("BSS84", "1.7"),
        _part("AO3401A", "0.9"),
        _part("IRLML6402", "0.8"),
        _part("IRF9540N", "3"),
    )


KINDS = (Nmos(), Pmos())
