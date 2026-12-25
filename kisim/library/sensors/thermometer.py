"""Thermometers on an I2C bus: the TMP102, the LM75 and those like them. Their temperature is one
register, a 16-bit number with 1/256 °C steps of which each part fills in as many bits as it has.
The bus needs a pull-up resistor on each line, such as 4k7.

KiSim.Temperature is what it senses at Start. Two things are simpler than life: a new temperature
can be read at once, and the alert output only does its comparator mode: it is low from the high
limit up until the low limit."""

from __future__ import annotations

from kisim.library.chip import Chip
from kisim.library.sensor import Quantity, Sensor
from kisim.library.variant import Family, Variant
from kisim.logic.model import Model
from kisim.logic.protocols.i2c import I2cTarget
from kisim.logic.protocols.registers import Registers

LIB = "Sensor_Temperature"
TEMPERATURE, SETTINGS, LOW_LIMIT, HIGH_LIMIT = range(4)  # the registers
BASE = 0x48  # the lowest address


class _Map(Registers):
    counts = False

    def __init__(self, model: ThermometerModel):
        super().__init__()
        self._model = model
        self._wide = model.params["settings"] > 0xFF  # the TMP parts' settings have two bytes

    def size(self, register):
        return 2 if self._wide or register & 3 != SETTINGS else 1

    def read(self, register):
        return self._model.registers[register & 3]

    def write(self, register, value):
        if register & 3 != TEMPERATURE:
            self._model.set_register(register & 3, value)


class ThermometerModel(Model):
    def start(self):
        # Limits of 75 and 80 °C, as every one of these has at power-up
        self.registers = [0, self.params["settings"], 75 << 8, 80 << 8]
        self.alert = False
        self.bus = I2cTarget(self, self.pin("SDA"), self.pin("SCL"), self.address, _Map(self))
        self.measure()

    def address(self):
        if self.params["tied"] is not None:
            return BASE + self.params["tied"]
        pins = self.params["address"]
        return BASE + sum(self.pin(name).high << i for i, name in enumerate(pins))

    def sensed(self):
        # While shut down it keeps its last temperature
        if not self.registers[SETTINGS] & self.params["shutdown"]:
            self.measure()

    def measure(self):
        bits = self.params["bits"]
        if self.registers[SETTINGS] & self.params["extended"]:
            bits += 1  # one more at the top, for up to 256 °C
            code = round(self.quantities["temperature"] * 16)
            self.registers[TEMPERATURE] = (code << 3 & 0xFFF8) | 1
        else:
            step = 2 ** (8 - bits)  # °C
            code = min(round(self.quantities["temperature"] / step), 2 ** (bits - 1) - 1)
            self.registers[TEMPERATURE] = code << (16 - bits) & 0xFFFF
        self.compare()

    def set_register(self, register, value):
        if register == SETTINGS:
            fixed = self.params["fixed"]
            value = value & ~fixed | self.params["settings"] & fixed
            once = value & self.params["once"]
            value &= ~self.params["once"]
            self.registers[SETTINGS] = value
            if once or not value & self.params["shutdown"]:
                self.measure()
                return
        else:
            self.registers[register] = value
        self.compare()

    def compare(self):
        def celsius(code):
            return (code - 0x10000 if code & 0x8000 else code) / 256

        now = self.quantities["temperature"]
        if now >= celsius(self.registers[HIGH_LIMIT]):
            self.alert = True
        elif now < celsius(self.registers[LOW_LIMIT]):
            self.alert = False
        active_high = bool(self.registers[SETTINGS] & self.params["polarity"])
        pin = self.pin(self.params["alert"])
        if self.alert == active_high:
            pin.release()  # which leaves it to its pull-up
        else:
            pin.drive(False)


# What the two makes differ in. settings: that register at power-up, and in it the bits that are
# fixed, that shut it down, that turn the alert around, that measure once, and that add a bit
_TMP = {
    "pins": (("SDA",), ("SCL",), ("ALERT",), ("ADD0",)), "address": ("ADD0",), "alert": "ALERT",
    "settings": 0x60A0, "fixed": 0x6020, "shutdown": 0x0100, "polarity": 0x0400, "once": 0x8000,
    "extended": 0x0010, "bits": 12, "sees": (-40.0, 125.0), "least": 1.4, "amps": 10e-6,
}  # fmt: skip
_LM75 = {
    "pins": (("SDA",), ("SCL",), ("O.S.",), ("A0",), ("A1",), ("A2",)),
    "address": ("A0", "A1", "A2"), "alert": "O.S.",
    "settings": 0x00, "fixed": 0xE0, "shutdown": 0x01, "polarity": 0x04, "once": 0, "extended": 0,
    "sees": (-55.0, 125.0), "least": 2.8,
}  # fmt: skip


class Thermometer(Chip, Sensor, Family):
    role = "thermometer"
    supply_pin = ("V+", "+Vs")
    quantities = (Quantity("temperature", "\u00b0C", 25.0, -55.0, 125.0),)
    variants = (
        Variant("TMP102", {f"{LIB}:TMP102xxDRL"}, **_TMP),
        Variant("TMP112", {f"{LIB}:TMP112xxDRL"}, **_TMP),
        Variant("LM75B", {f"{LIB}:LM75B"}, bits=11, amps=100e-6, **_LM75),
        Variant("LM75C", {f"{LIB}:LM75C"}, bits=9, amps=250e-6, **_LM75),
    )

    def pins_for(self, name=""):
        variant = self.by_symbol(name) or self.by_name(name) or self.variants[0]
        return (self.supply_pin, self.ground_pin, *variant["pins"])

    def signals_of(self, part):
        return self.variant(part)["pins"]

    @property
    def pins(self):
        return self.pins_for()

    def params(self, part):
        variant = self.variant(part)
        return {
            **self.wired(part), **self.sensed(part, temperature=variant["sees"]),
            **variant.data, "tied": self._tied(part),
        }  # fmt: skip

    def _tied(self, part) -> int | None:
        """A single address pin may also be tied to SDA (2) or SCL (3), which no level tells."""
        nets = {pin.name: pin.net for pin in part.pins if pin.wired}
        net = nets.get("ADD0")
        return next(
            (n for n, bus in ((2, "SDA"), (3, "SCL")) if net and nets.get(bus) == net), None
        )

    def least_supply(self, params):
        return params["least"]

    def supply_amps(self, params):
        return params["amps"]

    def model(self, params):
        return ThermometerModel(params)


KIND = Thermometer()
