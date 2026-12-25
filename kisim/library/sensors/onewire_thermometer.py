"""The DS18B20 and its relatives: thermometers on a 1-Wire bus, where any number share one line. The
line needs a pull-up resistor, such as 4k7.

KiSim.Temperature is what it senses at Start. Each part on the sheet has a number of its own, as
real ones do, so a program that searches the bus finds them all. A measurement takes its real time,
up to 750 ms, and until the first is done it reads 85 °C. It needs its supply pin connected:
taking its power from the data line is not simulated."""

from __future__ import annotations

import zlib

from kisim.library.chip import Chip
from kisim.library.sensor import Quantity, Sensor
from kisim.library.variant import Family, Variant
from kisim.logic.model import Model
from kisim.logic.protocols.onewire import OneWireTarget, crc8, rom

LIB = "Sensor_Temperature"
CONVERT, READ, WRITE, COPY, RECALL, READ_POWER = 0x44, 0xBE, 0x4E, 0x48, 0xB8, 0xB4
SLOWEST = 0.75  # seconds for 12 bits; each bit less halves it
COPYING = 0.01  # seconds


class Ds18b20Model(Model):
    def start(self):
        self.code = 85 * 16  # until it has measured
        self.saved = [75, 70, 0x7F]  # its EEPROM: high and low alarm, and 12 bits
        self.settings = list(self.saved)
        self.busy = None
        self.line = OneWireTarget(self, self.pin("DQ"), self.params["rom"], self)

    @property
    def bits(self):
        return 9 + (self.settings[2] >> 5 & 3)

    def command(self, byte):
        if byte == CONVERT:
            return self.work(SLOWEST / 2 ** (12 - self.bits), self.measured)
        if byte == READ:
            data = [*(self.code & 0xFFFF).to_bytes(2, "little"), *self.settings, 0xFF, 0x0C, 0x10]
            return [*data, crc8(data)]
        if byte == WRITE:
            return 3
        if byte == COPY:
            return self.work(COPYING, lambda: setattr(self, "saved", list(self.settings)))
        if byte == RECALL:
            self.settings = list(self.saved)
            return lambda: 1
        if byte == READ_POWER:
            return lambda: 1  # it has a supply of its own
        return None

    def work(self, seconds, then):
        """Do something that takes a while. Until it is done, bits read as 0."""
        if self.busy is not None:
            self.busy.cancel()

        def done():
            self.busy = None
            then()

        self.busy = self.after(seconds, done)
        return lambda: self.busy is None

    def measured(self):
        unused = 12 - self.bits
        self.code = round(self.quantities["temperature"] * 16) >> unused << unused

    def write(self, data):
        self.settings = [data[0], data[1], data[2] & 0x60 | 0x1F]

    def alarmed(self):
        high, low = (value - 256 if value > 127 else value for value in self.settings[:2])
        return self.code >> 4 >= high or self.code >> 4 <= low


class OneWireThermometer(Chip, Sensor, Family):
    role = "onewire"
    supply_pin = ("V_{DD}", "VDD")
    signals = (("DQ",),)
    quantities = (Quantity("temperature", "\u00b0C", 25.0, -55.0, 125.0),)
    # family: the first byte of its number, by which programs know what it is
    variants = (
        Variant(
            "DS18B20", {f"{LIB}:DS18B20{package}" for package in ("", "U", "Z")},
            family=0x28, least=3.0,
        ),
        Variant("DS1822", {f"{LIB}:DS1822", f"{LIB}:DS1822Z"}, family=0x22, least=3.0),
        Variant("MAX31820", {f"{LIB}:MAX31820"}, family=0x28, least=3.0),
    )  # fmt: skip

    def params(self, part):
        variant = self.variant(part)
        serial = zlib.crc32(part.uuid.encode())
        return {
            **self.wired(part), **self.sensed(part), **variant.data,
            "rom": rom(variant["family"], serial),
        }  # fmt: skip

    def least_supply(self, params):
        return params["least"]

    def model(self, params):
        return Ds18b20Model(params)


KIND = OneWireThermometer()
