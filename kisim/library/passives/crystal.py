"""A crystal or resonator beside a microcontroller. It does nothing: KiSim's microcontrollers
keep their own time, set by KiSim.Clock. It is here so that a schematic with one can run."""

from __future__ import annotations

from kisim.library.kind import Kind

LEAK_OHMS = 100e6


class Crystal(Kind):
    role = "crystal"
    pins = (("1",), ("2",))
    stock = frozenset({"Device:Crystal", "Device:Crystal_Small"})

    def spice(self, name, nodes, params):
        return [f"r{name} {nodes[0]} {nodes[1]} {LEAK_OHMS:g}"]


KIND = Crystal()
