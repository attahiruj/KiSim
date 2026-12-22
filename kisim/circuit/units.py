"""Reading and writing values with units, such as 4k7 or 9.03 mA."""

from __future__ import annotations

import math
import re

# What KiSim.Probe may ask a part to show next to it: its voltage, its current, or both
READINGS = {"v": ("v", "V"), "i": ("i", "A")}


def reading(values: dict, probe: str) -> str:
    """The text a probe shows, such as "9.03 mA" or "2.98 V  9.03 mA"."""
    shown = []
    for letter in probe:
        key, unit = READINGS[letter]
        if key in values:
            shown.append(si(values[key], unit))
    return "  ".join(shown)


def si(value: float, unit: str) -> str:
    """A value with three significant figures and an SI prefix, such as 9.03 mA or 40.0 nA."""
    value = float(f"{value:.3g}")
    if abs(value) < 1e-12:
        return f"0 {unit}"
    prefixes = ((1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"), (1e-6, "µ"), (1e-9, "n"))
    scale, prefix = next(((s, p) for s, p in prefixes if abs(value) >= s), (1e-12, "p"))
    scaled = value / scale
    decimals = 2 if abs(scaled) < 10 else 1 if abs(scaled) < 100 else 0
    return f"{scaled:.{decimals}f} {prefix}{unit}"


def setting(value: float, unit: str) -> str:
    """A value set by hand, as short as it can be said: 9 V, 9.5 V, 2.2 kΩ, 500 µA."""
    value = float(f"{value:.4g}")
    if abs(value) < 1e-12:
        return f"0 {unit}"
    prefixes = ((1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"), (1e-6, "µ"), (1e-9, "n"))
    scale, prefix = next(((s, p) for s, p in prefixes if abs(value) >= s), (1e-12, "p"))
    return f"{value / scale:.4g} {prefix}{unit}"


def nice_step(value: float, fallback: float) -> float:
    """A round step for stepping `value` by hand: about a tenth of it, as 1, 2 or 5 times a
    power of ten, such as 1 for 9 or 0.5 for 5. `fallback` for 0."""
    if not value:
        return fallback
    tenth = abs(value) / 10
    power = 10 ** math.floor(math.log10(tenth))
    return min((m * power for m in (1, 2, 5, 10)), key=lambda s: abs(math.log(s / tenth)))


# Unit names a value may end with, by unit, and the letter that may stand for its decimal point
UNITS = {
    "ohm": (r"ohms?|[\u03a9\u2126]", "R"),  # 330R, 4R7
    "F": ("F", "F"),
    "H": ("H", "H"),
    "V": ("V", "V"),  # 5V1, a zener's voltage
    "A": ("A", "A"),
    "W": ("W", "W"),
    "Hz": ("Hz", "Hz"),
    "s": ("s", "s"),
}
PREFIXES = {
    "p": 1e-12, "n": 1e-9, "u": 1e-6, "\u00b5": 1e-6, "\u03bc": 1e-6, "m": 1e-3,
    "k": 1e3, "K": 1e3, "M": 1e6, "G": 1e9,
}  # fmt: skip


def parse_value(text: str, unit: str = "ohm") -> float:
    """Read a value such as 330, 1k, 4k7, 1.5 Mohm, 330R, 100nF, 2u2, 5V1 or 20 mA.

    `unit` is a key of UNITS. M is mega and m is milli; meg is mega in any case.
    """
    names, mark = UNITS[unit]
    prefixes = "".join(PREFIXES)
    match = re.fullmatch(
        rf"(\d+(?:\.\d+)?|\.\d+)\s*((?i:meg)|[{prefixes}{mark}])?(\d+)?\s*(?i:{names})?",
        text.strip(),
    )
    if not match:
        raise ValueError(text)
    number, prefix, decimals = match.groups()
    if decimals:  # 4k7 means 4.7k
        if "." in number:
            raise ValueError(text)
        number = f"{number}.{decimals}"
    if prefix and prefix.lower() == "meg":
        return float(number) * 1e6
    return float(number) * PREFIXES.get(prefix or "", 1.0)


def read_value(text: str, unit: str) -> float:
    """A value typed into a control, such as "-2.5", "1 ms", "500mV/div" or "50 %". `unit` is
    one of UNITS to allow SI prefixes and that unit, or "" for a plain number. Raises ValueError."""
    text = text.strip().replace("\u2212", "-").replace(",", ".")
    for tail in ("/div", "div", "%"):
        if text.endswith(tail):
            text = text[: -len(tail)].strip()
    sign = 1.0
    if text[:1] in ("+", "-"):
        sign = -1.0 if text[0] == "-" else 1.0
        text = text[1:].strip()
    if not text:
        raise ValueError("empty")
    if unit:
        return sign * parse_value(text, unit)
    return sign * float(text)
