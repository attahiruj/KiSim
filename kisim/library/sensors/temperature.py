"""Temperature sensors with a voltage output, such as the LM35: so many volts at 0 °C, plus so
many per degree. KiSim.Temperature is the temperature at Start.

The supply is a single one, so none reads below 0 V: an LM35 stops at 0 °C. Shutdown pins are
ignored. Figures are the datasheets' typical ones, but the TMP36's supply current is the most it
takes: its datasheet gives no typical one."""

from __future__ import annotations

from kisim.library.sensor import AnalogOutput, Quantity
from kisim.library.variant import Family, Variant

LIB = "Sensor_Temperature"


class TemperatureSensor(AnalogOutput, Family):
    role = "tempsensor"
    quantities = (Quantity("temperature", "\u00b0C", 25.0, -55.0, 150.0),)
    # zero: volts at 0 °C. slope: volts per °C. sees: the °C it is made for, on one supply.
    # supply, headroom, amps, ohms: see AnalogOutput
    variants = (
        Variant(
            "LM35", {f"{LIB}:LM35-D", f"{LIB}:LM35-LP", f"{LIB}:LM35-NEB"},
            zero=0.0, slope=0.010, sees=(0.0, 150.0),
            supply=(4.0, 30.0), headroom=1.5, amps=56e-6, ohms=0.1,
        ),
        Variant(
            "TMP36", {f"{LIB}:TMP36xS"},
            zero=0.5, slope=0.010, sees=(-40.0, 125.0),
            supply=(2.7, 5.5), headroom=0.1, amps=50e-6, ohms=1.0,
        ),
        Variant(
            "MCP9700",
            {f"{LIB}:MCP9700{a}x-{p}" for a in ("", "A") for p in ("ELT", "ETT", "HLT", "HTT")},
            zero=0.5, slope=0.010, sees=(-40.0, 150.0),
            supply=(2.3, 5.5), headroom=0.1, amps=6e-6, ohms=20.0,
        ),
    )  # fmt: skip

    def params(self, part):
        variant = self.variant(part)
        return {**self.sensed(part, temperature=variant["sees"]), **variant.data}

    def volts(self, values, params):
        return params["zero"] + params["slope"] * values["temperature"]


KIND = TemperatureSensor()
