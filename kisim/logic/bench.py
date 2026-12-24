"""Try a chip's model by itself, with neither KiCad nor ngspice: power it, move its pins as the
rest of a circuit would, and see what it does and when.

    bench = Bench(dht.KIND, {"KiSim.Part": "DHT11"})
    bench.pull_up("DATA")
    bench.run(1.0)
    bench.drive("DATA", False)
    bench.run(0.02)
    bench.release("DATA")
    bench.run(0.01)
    bench.edges("DATA")    # [(seconds, went high), ...]
"""

from __future__ import annotations

from kisim.circuit.schematic import Part
from kisim.circuit.schematic import Pin as PartPin
from kisim.logic.model import Model, Pin
from kisim.logic.system import DigitalNet, System


class Bench:
    def __init__(self, kind, fields: dict[str, str] | None = None, value="", supply: float = 5.0):
        pins_for = kind.pins_for((fields or {}).get("KiSim.Part", ""))
        names = [names[0] for names in pins_for]
        pins = [PartPin(str(i + 1), name, name) for i, name in enumerate(names)]
        fields = {"KiSim.Role": kind.role, **(fields or {})}
        part = Part("uuid-U1", "U1", value, fields, pins)
        self.kind, self.params, self.supply = kind, kind.params(part), supply
        self.system = System()
        self._outside: dict[str, Pin] = {}
        self._nets: dict[str, DigitalNet] = {}
        self._edges: dict[str, list[tuple[float, bool]]] = {}

        chip_pins = kind.model_pins(self.params)
        self.chip = self.system.add_chip(
            "U1", lambda: kind.model(self.params), chip_pins, kind.least_supply(self.params)
        )
        self.chip.quantities = kind.sensed_now(kind.initial_input(self.params), self.params)
        bench = self.system.add_chip("bench", lambda: Model({}), self._outside, 0.0)
        for name, pin in chip_pins.items():
            outside = self._outside[name] = Pin(name, ohms=1.0)
            net = self._nets[name] = DigitalNet(name, pins=[(self.chip, pin), (bench, outside)])
            self.system.add_net(net)
            edges = self._edges[name] = []
            outside.watch(lambda high, edges=edges: edges.append((self.time, high)))
        bench.power(supply)
        self.chip.power(supply)
        self.run(0.0)

    @property
    def time(self) -> float:
        return self.system.scheduler.now

    def run(self, seconds: float) -> None:
        self.system.scheduler.run(self.time + seconds)

    def drive(self, pin: str, high: bool) -> None:
        self._outside[pin].drive(high)
        self.run(0.0)

    def release(self, pin: str) -> None:
        self._outside[pin].release()
        self.run(0.0)

    def pull_up(self, pin: str, ohms: float = 4700.0) -> None:
        self._outside[pin].pull(up=ohms)
        self.run(0.0)

    def high(self, pin: str) -> bool:
        return self._outside[pin].high

    def edges(self, pin: str, since: float = 0.0) -> list[tuple[float, bool]]:
        """When the pin's net turned high (True) or low, from `since` on."""
        return [edge for edge in self._edges[pin] if edge[0] >= since]

    def power(self, volts: float) -> None:
        self.chip.power(volts)
        self.run(0.0)

    def sense(self, **values: float) -> None:
        """Change what a sensor senses, as temperature=30."""
        self.chip.set_quantities({**self.chip.quantities, **values})
        self.run(0.0)
