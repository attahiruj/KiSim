"""Example temperature sensor on I2C. KiSim.Temperature is the temperature at Start.

Copy this file, and change what the comments point at. Say here what the part is, which figures of
its datasheet it uses, and what it leaves out. See models.md for simpler parts and for other buses.
"""

from __future__ import annotations

from kisim.library.chip import Chip
from kisim.library.sensor import Quantity, Sensor
from kisim.library.variant import Family, Variant
from kisim.logic.model import Model
from kisim.logic.protocols.i2c import I2cTarget
from kisim.logic.protocols.registers import Registers

TEMPERATURE, SETTINGS, WHO = 0x00, 0x01, 0x0F  # the datasheet's register map


class Map(Registers):
    """What each register reads as, and what writing it does."""

    def __init__(self, model):
        super().__init__()
        self.model = model

    def read(self, register):
        if register == TEMPERATURE:
            steps = round(self.model.quantities["temperature"] / self.model.params["step"])
            return steps & 0xFF  # two's complement
        return {SETTINGS: self.model.settings, WHO: self.model.params["who"]}.get(register, 0)

    def write(self, register, value):
        if register == SETTINGS:
            self.model.settings = value


class ExampleModel(Model):
    """What the part does. A new one starts each time the part gets power."""

    def start(self):
        self.settings = 0
        I2cTarget(self, self.pin("SDA"), self.pin("SCL"), self.address, Map(self))

    def address(self):
        return 0x40 + self.pin("A0").high


class Example(Chip, Sensor, Family):
    role = "exampletempsensor"  # KiSim.Role: lower case letters, and no other part's
    # Each signal pin, with every name symbols give it. The model knows it by the first
    signals = (("SDA",), ("SCL",), ("A0", "AD0"))
    # Name, unit, and the default, lowest and highest value
    quantities = (Quantity("temperature", "°C", 25.0, -40.0, 125.0),)
    # Each part number: its name, its KiCad symbols such as {"Sensor_Temperature:LM35-D"}, its data
    variants = (
        Variant("EXAMPLE1", sees=(-40.0, 125.0), step=1.0, who=0x51),
        Variant("EXAMPLE2", sees=(-10.0, 60.0), step=0.5, who=0x52),
    )

    def params(self, part):
        variant = self.variant(part)
        sensed = self.sensed(part, temperature=variant["sees"])
        return {**self.wired(part), **sensed, **variant.data}

    def least_supply(self, params):
        return 1.8  # volts

    def supply_amps(self, params):
        return 50e-6

    def model(self, params):
        return ExampleModel(params)


KIND = Example()
