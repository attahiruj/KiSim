"""Bosch's BME280 (pressure, temperature and humidity) and BMP280 (without humidity), on I2C or SPI.
They work from 1.7 to 3.6 V: on an Arduino Uno, from its 3V3 pin.

CSB says which bus it is on: SPI from when it is first low, I2C while it is high or not connected. On
I2C, SDO low or not connected gives address 0x76, and high 0x77.

KiSim.Temperature, KiSim.Pressure and KiSim.Humidity are what it senses at Start; click it during a
run to choose which one its buttons change. A program reads raw numbers and works out the values
with the constants it finds in the chip. So this does that sum backwards, with the constants of the
datasheet's own example. The filter setting does nothing: a new value shows with the next
measurement."""

from __future__ import annotations

import struct

from kisim.library.chip import Chip
from kisim.library.sensor import Quantity, Sensor
from kisim.library.variant import Family, Variant
from kisim.logic.model import Model
from kisim.logic.protocols.i2c import I2cTarget
from kisim.logic.protocols.registers import Registers
from kisim.logic.protocols.spi import SpiTarget

# The constants: T1 to T3 and P1 to P9 from the BMP280 datasheet's example, and H1 to H6 as real
# chips have them
T = (27504, 26435, -1000)
P = (36477, -10685, 3024, 2855, 140, -7, 15500, -14600, 6000)
H = (75, 362, 0, 324, 50, 30)

# Registers
CONSTANTS, WET_CONSTANTS, WHO, RESET = 0x88, 0xE1, 0xD0, 0xE0
WET_SETTINGS, STATUS, MEASURE, SETTINGS, DATA = 0xF2, 0xF3, 0xF4, 0xF5, 0xF7
SKIPPED, WET_SKIPPED = 0x80000, 0x8000  # what a value that was not measured reads as
COUNTS = (0, 1, 2, 4, 8, 16, 16, 16)  # how often each value is measured, by its setting
NORMAL = 3  # the mode that measures over and over


def fine(raw: float) -> float:
    """The temperature in the units that the other two sums use."""
    a = (raw / 16384 - T[0] / 1024) * T[1]
    b = (raw / 131072 - T[0] / 8192) ** 2 * T[2]
    return a + b


def celsius(raw: float) -> float:
    return fine(raw) / 5120


def pascals(raw: float, fine: float) -> float:
    a = fine / 2 - 64000
    b = a * a * P[5] / 32768
    b = (b + a * P[4] * 2) / 4 + P[3] * 65536
    a = (P[2] * a * a / 524288 + P[1] * a) / 524288
    a = (1 + a / 32768) * P[0]
    p = (1048576 - raw - b / 4096) * 6250 / a
    return p + (P[8] * p * p / 2147483648 + p * P[7] / 32768 + P[6]) / 16


def percent(raw: float, fine: float) -> float:
    h = fine - 76800
    h = (raw - (H[3] * 64 + H[4] / 16384 * h)) * (
        H[1] / 65536 * (1 + H[5] / 67108864 * h * (1 + H[2] / 67108864 * h))
    )
    return h * (1 - H[0] * h / 524288)


def raw_for(value: float, compute, bits: int) -> int:
    """The raw number that `compute`, which rises or falls all the way, turns into `value`."""
    low, high = 0, (1 << bits) - 1
    rising = compute(high) > compute(low)
    while low < high:
        middle = (low + high) // 2
        if (compute(middle) < value) == rising:
            low = middle + 1
        else:
            high = middle
    return low if not low or abs(compute(low) - value) <= abs(compute(low - 1) - value) else low - 1


class _Map(Registers):
    pairs = True

    def __init__(self, model: BarometerModel):
        super().__init__()
        self._model = model
        self._data = bytes(8)

    def latch(self):
        self._data = self._model.data

    def read(self, register):
        if DATA <= register < DATA + len(self._data):
            return self._data[register - DATA]
        return self._model.registers.get(register, 0)

    def write(self, register, value):
        self._model.set_register(register, value)


def constants(wet: bool) -> dict[int, int]:
    """The registers that hold them."""
    dry = struct.pack("<Hhh", *T) + struct.pack("<H8h", *P)
    found = {CONSTANTS + i: byte for i, byte in enumerate(dry)}
    if wet:
        h1, h2, h3, h4, h5, h6 = H
        found[0xA1] = h1
        rest = struct.pack("<hB", h2, h3) + bytes(
            [h4 >> 4, h4 & 0x0F | (h5 & 0x0F) << 4, h5 >> 4, h6]
        )
        found.update((WET_CONSTANTS + i, byte) for i, byte in enumerate(rest))
    return found


class BarometerModel(Model):
    def start(self):
        self.wet = "humidity" in self.quantities
        self.next = None  # the measurement to come
        self.select = self.pin("CSB")
        self.on_spi = False  # for good, once it was selected
        self.reset()
        self.i2c = I2cTarget(self, self.pin("SDI"), self.pin("SCK"), self.address, _Map(self))
        self.select.watch(self.selected)
        self.spi = SpiTarget(
            self.select, self.pin("SCK"), self.pin("SDI"), self.pin("SDO"), _Map(self)
        )

    def selected(self, high):
        self.on_spi = self.on_spi or not high

    def address(self):
        if self.select.connected and (self.on_spi or not self.select.high):
            return -1  # none: what looks like I2C is SPI
        return 0x76 + self.pin("SDO").high

    def reset(self):
        self.registers = {**constants(self.wet), WHO: self.params["who"], STATUS: 0}
        self.registers.update({WET_SETTINGS: 0, MEASURE: 0, SETTINGS: 0})
        self.cancel()
        self.data = self.pack(SKIPPED, SKIPPED, WET_SKIPPED)

    def pack(self, pressure, temperature, humidity):
        data = (pressure << 4).to_bytes(3, "big") + (temperature << 4).to_bytes(3, "big")
        return data + humidity.to_bytes(2, "big") if self.wet else data

    def set_register(self, register, value):
        if register == RESET and value == 0xB6:
            self.reset()
        elif register == MEASURE or register == SETTINGS or (register == WET_SETTINGS and self.wet):
            self.registers[register] = value
            if register == MEASURE:
                self.begin()

    def cancel(self):
        if self.next is not None:
            self.next.cancel()
            self.next = None

    def begin(self):
        """Start measuring as the settings now say."""
        self.cancel()
        self.registers[STATUS] = 0
        settings = self.registers[MEASURE]
        if not settings & 3:
            return
        self.times = {
            "temperature": COUNTS[settings >> 5],
            "pressure": COUNTS[settings >> 2 & 7],
            "humidity": COUNTS[self.registers[WET_SETTINGS] & 7] if self.wet else 0,
        }
        self.registers[STATUS] = 0x08  # measuring
        longer = 0.5 * bool(self.times["pressure"]) + 0.5 * bool(self.times["humidity"])
        self.next = self.after((1 + 2 * sum(self.times.values()) + longer) / 1000, self.measured)

    def measured(self):
        self.next = None
        self.registers[STATUS] = 0
        now = self.quantities
        heat = raw_for(now["temperature"], celsius, 20)
        warm = fine(heat)
        pressure, humidity = SKIPPED, WET_SKIPPED
        if self.times["pressure"]:
            pressure = raw_for(now["pressure"] * 100, lambda raw: pascals(raw, warm), 20)
        if self.times["humidity"]:
            humidity = raw_for(now["humidity"], lambda raw: percent(raw, warm), 16)
        self.data = self.pack(pressure, heat if self.times["temperature"] else SKIPPED, humidity)
        if self.registers[MEASURE] & 3 == NORMAL:
            wait = self.params["standby"][self.registers[SETTINGS] >> 5]
            self.next = self.after(wait, self.begin)
        else:
            self.registers[MEASURE] &= ~3  # asleep again


_STANDBY = (0.5e-3, 62.5e-3, 0.125, 0.25, 0.5, 1.0)  # seconds between measurements


class Barometer(Chip, Sensor, Family):
    role = "barometer"
    supply_pin = ("VDD", "VDDIO")
    signals = (("SDI",), ("SCK",), ("SDO",), ("CSB",))
    quantities = (
        Quantity("temperature", "\u00b0C", 25.0, -40.0, 85.0),
        Quantity("pressure", "hPa", 1013.0, 300.0, 1100.0),
        Quantity("humidity", "%", 50.0, 0.0, 100.0),
    )
    # who: the number by which programs tell which it is. damp: the % it can sense, if any
    variants = (
        Variant(
            "BME280",
            {"Sensor:BME280"},
            who=0x60,
            damp=(0.0, 100.0),
            standby=(*_STANDBY, 0.01, 0.02),
        ),
        Variant(
            "BMP280", {"Sensor_Pressure:BMP280"}, who=0x58, damp=None, standby=(*_STANDBY, 2.0, 4.0)
        ),
    )

    def params(self, part):
        variant = self.variant(part)
        return {
            **self.wired(part), **self.sensed(part, humidity=variant["damp"]), **variant.data,
        }  # fmt: skip

    def least_supply(self, params):
        return 1.71

    def supply_amps(self, params):
        return 0.35e-3

    def model(self, params):
        return BarometerModel(params)


KIND = Barometer()
