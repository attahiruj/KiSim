"""NTC thermistors. The Value is the resistance at 25 °C, such as 10k, and KiSim.Beta the B value
in kelvin, which says how fast it falls with heat. KiSim.Temperature is the temperature at Start.
It does not warm up from its own current."""

from __future__ import annotations

import math

from kisim.circuit.errors import ModelError
from kisim.circuit.units import parse_value
from kisim.library.kind import number
from kisim.library.sensor import Quantity, Resistive

DEFAULT_BETA = "3950"
KELVIN = 273.15  # 0 °C


class Thermistor(Resistive):
    role = "thermistor"
    stock = frozenset({"Device:Thermistor_NTC", "Device:Thermistor_NTC_US"})
    quantities = (Quantity("temperature", "\u00b0C", 25.0, -55.0, 150.0),)

    def stock_fields(self, value, sim_params, symbol=""):
        return {"KiSim.Role": self.role, "KiSim.Beta": DEFAULT_BETA}

    def params(self, part):
        try:
            ohms = parse_value(part.value)
        except ValueError:
            raise ModelError(
                f"cannot read '{part.value}' as a resistance at 25 \u00b0C, such as 10k"
            ) from None
        if ohms <= 0:
            raise ModelError("resistance must be above zero")
        beta = number(part, "KiSim.Beta")
        if not 0 < beta < math.inf:
            raise ModelError("KiSim.Beta must be above zero")
        return {**self.sensed(part), "ohms": ohms, "beta": beta}

    def ohms(self, values, params):
        kelvin = values["temperature"] + KELVIN
        return params["ohms"] * math.exp(params["beta"] * (1 / kelvin - 1 / (25 + KELVIN)))


KIND = Thermistor()
