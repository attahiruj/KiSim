"""The DHT family of temperature and humidity sensors, which answer over one wire. The other end
holds the wire low to ask, and lets go; the sensor replies with 40 bits: humidity, temperature and
a checksum. The wire needs a pull-up resistor, such as 4k7.

KiSim.Temperature and KiSim.Humidity are what it senses at Start; click the sensor during a run to
choose which one its buttons change. Two things are simpler than life: it is ready as soon as it
has power, and it may be asked again at once."""

from __future__ import annotations

from kisim.library.chip import Chip
from kisim.library.sensor import Quantity, Sensor
from kisim.library.variant import Family, Variant
from kisim.logic.model import Model

# The reply's timing in seconds, the same throughout the family
WAIT = 30e-6  # from being let go to answering
READY = 80e-6  # low, then high as long, before the first bit
GAP = 50e-6  # low, before each bit and after the last
ZERO, ONE = 27e-6, 70e-6  # high


def whole(humidity: float, temperature: float) -> list[int]:
    """The DHT11's bytes: whole percent and degrees, their decimals always 0."""
    return [int(humidity), 0, int(temperature), 0]


def tenths(humidity: float, temperature: float) -> list[int]:
    """The DHT22's bytes: tenths as 16 bit numbers, the temperature's top bit set below zero."""
    wet, heat = round(humidity * 10), round(abs(temperature) * 10)
    if temperature < 0:
        heat |= 0x8000
    return [wet >> 8, wet & 0xFF, heat >> 8, heat & 0xFF]


class DhtModel(Model):
    def start(self):
        self.data = self.pin("DATA")
        self.asked = None  # when the wire went low
        self.replying = False
        self.data.watch(self.on_wire)

    def on_wire(self, high):
        if self.replying:
            return  # that is this sensor itself
        if not high:
            self.asked = self.now
        elif self.asked is not None and self.now - self.asked >= self.params["ask"]:
            self.reply()

    def reply(self):
        data = self.params["pack"](self.quantities["humidity"], self.quantities["temperature"])
        data.append(sum(data) & 0xFF)
        bits = [byte >> i & 1 for byte in data for i in range(7, -1, -1)]
        self.replying = True
        time = WAIT
        for low, high in [(READY, READY), *((GAP, ONE if bit else ZERO) for bit in bits)]:
            self.after(time, lambda: self.data.drive(False))
            self.after(time + low, self.data.release)
            time += low + high
        self.after(time, lambda: self.data.drive(False))
        self.after(time + GAP, self.finish)

    def finish(self):
        self.data.release()
        self.asked = None
        self.after(WAIT, self.listen)  # once the wire is high again

    def listen(self):
        self.replying = False


class Dht(Chip, Sensor, Family):
    role = "dht"
    signals = (("DATA", "SDA"),)
    quantities = (
        Quantity("temperature", "\u00b0C", 25.0, -40.0, 80.0),
        Quantity("humidity", "%", 50.0, 0.0, 100.0),
    )
    # sees, damp: the °C and % it can sense. ask: the least seconds the wire must be held low,
    # a little under the datasheet's, as real ones allow. pack: how it puts a reading in bytes.
    variants = (
        Variant(
            "DHT11", {"Sensor:DHT11"},
            sees=(0.0, 50.0), damp=(20.0, 90.0), ask=17e-3, pack=whole, least=3.0,
        ),
        Variant(
            "DHT22", {"Sensor:AM2302"},
            sees=(-40.0, 80.0), damp=(0.0, 100.0), ask=0.8e-3, pack=tenths, least=3.3,
        ),
    )  # fmt: skip

    def params(self, part):
        variant = self.variant(part)
        sensed = self.sensed(part, temperature=variant["sees"], humidity=variant["damp"])
        return {**self.wired(part), **sensed, **variant.data}

    def least_supply(self, params):
        return params["least"]

    def model(self, params):
        return DhtModel(params)


KIND = Dht()
