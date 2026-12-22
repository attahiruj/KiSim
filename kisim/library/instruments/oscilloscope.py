"""An oscilloscope with four inputs, A to D, each measured against ground. It takes no part in
the circuit. A circuit with one runs over time, and the scope opens its own window during a run;
click the symbol to open it again after closing it. Inputs may be left unconnected. With none
connected, it shows the probes on the schematic instead, one channel each (see kisim.scope).

KiSim's own symbol library has one: KiSim:Oscilloscope. Any symbol with pins named A to D and
KiSim.Role=scope works too.
"""

from __future__ import annotations

from kisim.library.kind import Kind

CHANNELS = ("A", "B", "C", "D")


class Oscilloscope(Kind):
    role = "scope"
    pins = tuple((name,) for name in CHANNELS)
    stock = frozenset({"KiSim:Oscilloscope"})
    in_circuit = False
    measures_current = False
    timed = True
    captures = True

    def nets(self, part):
        """The nets of the connected inputs, in the order of params()["channels"]. None
        connected means it shows the probes instead."""
        return tuple(net for _, net in self._connected(part))

    def params(self, part):
        return {"channels": tuple(name for name, _ in self._connected(part))}

    def results(self, currents, voltages, params):
        return {}

    @staticmethod
    def _connected(part) -> list[tuple[str, str]]:
        found = []
        for name in CHANNELS:
            pin = next((p for p in part.pins if p.name == name), None)
            if pin is not None and pin.net is not None:
                found.append((name, pin.net))
        return found


KIND = Oscilloscope()
