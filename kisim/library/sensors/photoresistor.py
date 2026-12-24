"""Photoresistors (LDRs). Resistance falls as light rises, by the usual power law: so many ohms at
10 lux, less by a factor of 10^gamma for ten times the light, and never above the dark resistance.
KiSim.Light is the light at Start, in lux: 1 is a dim room, 300 an office, 10000 daylight.

Device:R_Photo stands for any of them. It is a GL5528 unless its Value names another."""

from __future__ import annotations

from kisim.library.sensor import Quantity, Resistive
from kisim.library.variant import Family, Variant


class Photoresistor(Resistive, Family):
    role = "photoresistor"
    quantities = (Quantity("light", "lx", 100.0, 0.0, 100e3, step=None),)
    # Senba GL55 datasheet: the middle of the range at 10 lux, gamma from 10 to 100 lux, and dark
    # resistance
    variants = (
        Variant("GL5528", {"Device:R_Photo"}, ohms=15e3, gamma=0.6, dark=1e6),
        Variant("GL5516", ohms=7.5e3, gamma=0.5, dark=500e3),
    )

    def params(self, part):
        return {**self.sensed(part), **self.variant(part).data}

    def ohms(self, values, params):
        light = values["light"]
        if light <= 0:
            return params["dark"]
        return min(params["ohms"] * (light / 10.0) ** -params["gamma"], params["dark"])


KIND = Photoresistor()
