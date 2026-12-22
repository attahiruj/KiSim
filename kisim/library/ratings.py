"""Rated voltage and current, for loads such as lamps and buzzers that are sold by them.

Not a kind: helpers that kind modules share.
"""

from __future__ import annotations

import re

from kisim.circuit.errors import ModelError
from kisim.circuit.units import parse_value
from kisim.library.kind import field

_NUMBER = r"\d+(?:\.\d+)?"


def rated_fields(value: str, volts: str, amps: str) -> dict[str, str]:
    """KiSim.V and KiSim.I from a Value such as "12V 100mA" or "6V 3W", else the defaults."""
    words = value.replace(",", " ").split()
    found: dict[str, float] = {}
    for word in words:
        for unit in ("V", "A", "W"):
            if re.fullmatch(rf"{_NUMBER}\s*[mkµu]?{unit}", word):
                try:
                    found[unit] = parse_value(word, unit)
                except ValueError:
                    pass
    v = found.get("V")
    i = found.get("A") or (found["W"] / v if v and "W" in found else None)
    return {"KiSim.V": f"{v:g}" if v else volts, "KiSim.I": f"{i:g}" if i else amps}


def rated_params(part) -> dict[str, float]:
    """The rated volts and amps from KiSim.V and KiSim.I, and the resistance they make."""
    rating = {}
    for name, unit in (("KiSim.V", "V"), ("KiSim.I", "A")):
        text = field(part, name)
        try:
            rating[unit] = parse_value(text, unit)
        except ValueError:
            raise ModelError(f"cannot read {name}='{text}'") from None
        if rating[unit] <= 0:
            raise ModelError(f"{name} must be above zero")
    return {"volts": rating["V"], "amps": rating["A"], "ohms": rating["V"] / rating["A"]}
