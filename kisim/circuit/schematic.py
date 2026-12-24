"""The parts of a schematic, as plain data. kicad.link reads them; the rest of KiSim uses them
without needing KiCad."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Pin:
    number: str
    name: str
    net: str | None

    @property
    def wired(self) -> bool:
        """Whether anything is connected to it. KiCad gives a bare pin a net of its own."""
        return self.net is not None and not self.net.startswith("unconnected-(")


@dataclass(frozen=True)
class Part:
    uuid: str
    reference: str
    value: str
    fields: dict[str, str]  # KiSim.* fields only
    pins: list[Pin]
    excluded: bool = False  # KiCad's "Exclude from simulation"
    symbol: str = ""  # the library symbol, such as "Device:LED"
    sim_params: str = ""  # KiCad's own Sim.Params field, such as "dc=5"
