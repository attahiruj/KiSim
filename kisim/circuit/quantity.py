"""A value set by hand, such as a source's volts: its unit, its limits and how it steps.

Everything the user can type or step is a Quantity: the settings of parts, what sensors sense and
the oscilloscope's knobs. So all of them read numbers the same way, show the unit beside the
field rather than in it, and keep to limits that they can say.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from kisim.circuit import units

LADDER = (1.0, 2.0, 5.0)


@dataclass(frozen=True)
class Quantity:
    name: str  # as code names it, such as "temperature"
    unit: str
    default: float
    low: float
    high: float
    step: float = 1.0  # what − and + change it by
    prefixed: bool = False  # whether it is shown with SI prefixes, such as 2 mA for 0.002 A

    @property
    def field(self) -> str:
        """The KiSim field for a sensor's value at Start, such as KiSim.Temperature."""
        return f"KiSim.{self.name[:1].upper()}{self.name[1:]}"

    def shown(self, value: float) -> tuple[str, str]:
        """The number and the unit to show for `value`, such as ("2.2", "mA")."""
        if not self.prefixed:
            return f"{value:.6g}", self.unit
        if value:
            number, unit = units.setting(value, self.unit).split(" ")
            return number, unit
        return "0", units.setting(self.default or self.high, self.unit).split(" ")[1]

    def text(self, value: float) -> str:
        return " ".join(self.shown(value)).strip()

    def number(self, value: float, unit: str) -> str:
        """`value` as a number of `unit`, one of those shown() gives."""
        return f"{value / self._scale(unit):.6g}"

    def limits(self, unit: str | None = None) -> str:
        """The limits in words, such as "0 to 20 V", in `unit` or else in what suits them.
        Each gets its own if they are too far apart for one, such as "100 ns to 1 s"."""
        if unit is None:
            unit = self.shown(self.high or self.low)[1]
        sizes = [abs(end) / self._scale(unit) for end in (self.low, self.high)]
        if self.prefixed and any(size and not 0.001 <= size < 10_000 for size in sizes):
            return f"{self.text(self.low)} to {self.text(self.high)}"
        return f"{self.number(self.low, unit)} to {self.number(self.high, unit)} {unit}".strip()

    def read(self, text: str, unit: str | None = None) -> float:
        """The value of a typed `text`. A bare number is in `unit`, or else in the quantity's own.
        A unit typed after it is understood too. Raises ValueError saying what is wrong."""
        unit = unit or self.unit
        try:
            value = self._parse(text, unit)
        except ValueError:
            example = self.number(self.default, unit)
            raise ValueError(
                f"Cannot read \u201c{text.strip()}\u201d. Type a number, such as {example}."
            ) from None
        slack = 1e-9 * max(abs(self.low), abs(self.high))  # 0.1 * 1000 may not be quite 100
        if not self.low - slack <= value <= self.high + slack:  # also true of nan
            raise ValueError(f"It must be from {self.limits(unit)}.")
        return min(max(value, self.low), self.high)

    def _parse(self, text: str, unit: str) -> float:
        text = text.strip().replace("\u2212", "-")
        if re.fullmatch(r"[-+]?[1-9]\d{0,2}(,\d{3})+(\.\d+)?", text):
            raise ValueError("1,000 is a thousand to some, and one to others")
        try:
            return float(text.replace(",", ".")) * self._scale(unit)
        except ValueError:
            pass
        if self.prefixed:
            return units.read_value(text, self.unit)
        if not self.unit or not text.lower().endswith(self.unit.lower()):
            raise ValueError(text)
        return units.read_value(text[: len(text) - len(self.unit)], "")

    def one(self) -> float:
        """1 of the unit `default` is shown in, such as 1 mA for 5 mA, but at most 1 of its own."""
        return min(self._scale(self.shown(self.default)[1]), 1.0)

    def _scale(self, unit: str) -> float:
        return units.PREFIXES[unit[0]] if self.prefixed and unit != self.unit else 1.0

    def moved(self, value: float, steps: int) -> float:
        """`value` after `steps` presses of + (or of −, below 0), kept in range."""
        value = float(f"{value + steps * self.step:.10g}")
        return min(max(value, self.low), self.high)

    def ends(self, value: float) -> tuple[bool, bool]:
        """Whether `value` can go no lower, and no higher."""
        return value <= self.low, value >= self.high


def round_above(value: float) -> float:
    """The first of ..., 1, 2, 5, 10, 20, ... at least `value`, which is above 0."""
    power = math.floor(math.log10(value))
    return next(
        r for e in (power, power + 1) for m in LADDER
        if (r := float(f"{m}e{e}")) >= value * (1 - 1e-9)
    )  # fmt: skip
