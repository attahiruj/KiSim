"""Bipolar transistors, NPN and PNP. KiSim.Beta is the current gain. Each reports its collector
current as i, positive in normal use (into the collector of an NPN, out of a PNP's), and its
collector to emitter voltage as v, also positive in normal use."""

from __future__ import annotations

from kisim.circuit.errors import ModelError
from kisim.library.kind import Kind, number

DEFAULT_BETA = "100"
MODEL = "{polarity}(IS=1e-14 BF={beta:.6g} BR=1 VAF=100 CJE=8p CJC=4p TF=400p)"


class Bjt(Kind):
    pins = (("C",), ("B",), ("E",))

    def stock_fields(self, value, sim_params, symbol=""):
        return {"KiSim.Role": self.role, "KiSim.Beta": DEFAULT_BETA}

    def params(self, part):
        beta = number(part, "KiSim.Beta")
        if beta <= 0:
            raise ModelError("KiSim.Beta must be above zero")
        return {"beta": beta}

    def spice(self, name, nodes, params):
        collector, base, emitter = nodes
        model = MODEL.format(polarity=self.role, beta=params["beta"])
        return [f"q{name} {collector} {base} {emitter} qm{name}", f".model qm{name} {model}"]

    def results(self, currents, voltages, params):
        sign = 1 if self.role == "npn" else -1
        collector, _, emitter = voltages
        return {
            "i": sign * currents[0],
            "v": sign * (collector - emitter),
            "ib": sign * currents[1],
        }


class Npn(Bjt):
    role = "npn"
    stock = frozenset(
        {"Device:Q_NPN", "Simulation_SPICE:NPN"}
        | {
            f"Transistor_BJT:{name}"
            for name in ("BC546", "BC547", "BC548", "BC549", "BC337", "2N3904", "PN2222A")
        }
    )


class Pnp(Bjt):
    role = "pnp"
    stock = frozenset(
        {"Device:Q_PNP", "Simulation_SPICE:PNP"}
        | {
            f"Transistor_BJT:{name}"
            for name in ("BC556", "BC557", "BC558", "BC559", "BC327", "2N3906")
        }
    )


KINDS = (Npn(), Pnp())
