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


class I2cMaster:
    """The controller of an I2C bus, to try a device on a bench with.

    bus = I2cMaster(bench)
    bus.write(0x48, [0x00])     # True if it answered and took every byte
    bus.read(0x48, 2)           # its bytes, or None if it did not answer
    """

    def __init__(self, bench: Bench, data="SDA", clock="SCL", hertz=100e3):
        self._bench, self._data, self._clock = bench, data, clock
        self._quarter = 0.25 / hertz
        bench.pull_up(data)
        bench.pull_up(clock)

    def _set(self, pin: str, high: bool) -> None:
        self._bench.release(pin) if high else self._bench.drive(pin, False)
        self._bench.run(self._quarter)

    def start(self) -> None:
        for pin, high in ((self._data, 1), (self._clock, 1), (self._data, 0), (self._clock, 0)):
            self._set(pin, bool(high))

    def stop(self) -> None:
        for pin, high in ((self._data, 0), (self._clock, 1), (self._data, 1)):
            self._set(pin, bool(high))

    def bit(self, high: bool) -> bool:
        self._set(self._data, high)
        self._set(self._clock, True)
        seen = self._bench.high(self._data)
        self._bench.run(self._quarter)
        self._set(self._clock, False)
        return seen

    def put(self, byte: int) -> bool:
        """Send a byte. Whether it was acknowledged."""
        for i in range(7, -1, -1):
            self.bit(bool(byte >> i & 1))
        return not self.bit(True)

    def get(self, more: bool) -> int:
        byte = 0
        for _ in range(8):
            byte = byte << 1 | self.bit(True)
        self.bit(not more)
        return byte

    def write(self, address: int, data, stop=True) -> bool:
        self.start()
        taken = self.put(address << 1) and all(self.put(byte) for byte in data)
        if stop:
            self.stop()
        return taken

    def read(self, address: int, count: int) -> bytes | None:
        self.start()
        if not self.put(address << 1 | 1):
            self.stop()
            return None
        data = bytes(self.get(i < count - 1) for i in range(count))
        self.stop()
        return data

    def registers(self, address: int, first: int, count: int) -> bytes | None:
        """Read registers, as most programs do: name the first, start again and read."""
        return self.read(address, count) if self.write(address, [first], stop=False) else None


class SpiMaster:
    """The controller of an SPI bus."""

    def __init__(self, bench: Bench, select, clock, data_in, data_out, hertz=1e6, mode=0):
        """`data_in` and `data_out` are the device's."""
        self._bench, self._select, self._clock = bench, select, clock
        self._in, self._out = data_in, data_out
        self._half, self._rest = 0.5 / hertz, mode == 3
        bench.drive(select, True)
        bench.drive(clock, self._rest)

    def transfer(self, data) -> bytes:
        """Select the device, and swap these bytes for as many of its own."""
        bench, answer = self._bench, []
        bench.drive(self._select, False)
        bench.run(self._half)
        for byte in data:
            got = 0
            for i in range(7, -1, -1):
                if self._rest:
                    bench.drive(self._clock, False)
                bench.drive(self._in, bool(byte >> i & 1))
                bench.run(self._half)
                got = got << 1 | bench.high(self._out)
                bench.drive(self._clock, True)
                bench.run(self._half)
                if not self._rest:
                    bench.drive(self._clock, False)
            answer.append(got)
        bench.drive(self._select, True)
        bench.run(self._half)
        return bytes(answer)


class OneWireMaster:
    """The controller of a 1-Wire bus."""

    def __init__(self, bench: Bench, line="DQ"):
        self._bench, self._line = bench, line
        bench.pull_up(line)

    def _low(self, seconds: float) -> None:
        self._bench.drive(self._line, False)
        self._bench.run(seconds)
        self._bench.release(self._line)

    def reset(self) -> bool:
        """Whether any device answered."""
        self._low(480e-6)
        self._bench.run(70e-6)
        there = not self._bench.high(self._line)
        self._bench.run(410e-6)
        return there

    def put_bit(self, bit: int) -> None:
        self._low(6e-6 if bit else 60e-6)
        self._bench.run(64e-6 if bit else 10e-6)

    def get_bit(self) -> int:
        self._low(3e-6)
        self._bench.run(10e-6)
        bit = self._bench.high(self._line)
        self._bench.run(53e-6)
        return int(bit)

    def put(self, *data: int) -> None:
        for byte in data:
            for i in range(8):
                self.put_bit(byte >> i & 1)

    def get(self, count: int) -> bytes:
        return bytes(sum(self.get_bit() << i for i in range(8)) for _ in range(count))
