"""What the DC sources share: a value read from a field, which can be changed during a run.

Its − and + buttons step it by KiSim.Step, or else by 1 of the unit it is shown in. It stays
between KiSim.Min and KiSim.Max, or else between 0 and a round number at least three times the
value set, such as 20 V for 5 V, so that a slip of the hand does not put 500 V on a 5 V circuit. A
source set to 0 can go both ways."""

from __future__ import annotations

import math
from dataclasses import replace

from kisim.circuit.errors import ModelError
from kisim.circuit.quantity import Quantity, round_above
from kisim.circuit.units import read_value
from kisim.library.kind import Kind, field

ROOM = 3  # how many times the value set the limit is, at least


class DcSource(Kind):
    clickable = False
    adjustable = True

    source_field = ""  # the field with the value at Start, such as "KiSim.V"
    unit = ""
    what = ""  # "voltage" or "current"
    example = ""  # of what the fields may say
    from_zero = 1.0  # the limit of one set to 0

    def params(self, part):
        start = self._read(part, self.source_field)
        limit = round_above(ROOM * abs(start)) if start else self.from_zero
        low, high = (0.0 if start > 0 else -limit), (0.0 if start < 0 else limit)
        step = None
        if self._given(part, "KiSim.Step"):
            step = abs(self._read(part, "KiSim.Step"))
            if not step:
                raise ModelError("KiSim.Step must be above zero")
        if self._given(part, "KiSim.Min"):
            low = self._read(part, "KiSim.Min")
        if self._given(part, "KiSim.Max"):
            high = self._read(part, "KiSim.Max")
        quantity = Quantity(self.what, self.unit, start, low, high, prefixed=True)
        quantity = replace(quantity, step=step or quantity.one())
        if not low <= start <= high:
            raise ModelError(
                f"{self.source_field} is {quantity.text(start)}, outside its limits,"
                f" {quantity.limits()} (KiSim.Min and KiSim.Max)"
            )
        return {"start": start, "quantity": quantity}

    @staticmethod
    def _given(part, name: str) -> bool:
        return bool(part.fields.get(name, "").strip())

    def _read(self, part, name: str) -> float:
        text = field(part, name)
        try:
            value = read_value(text, self.unit)
        except ValueError:
            try:
                value = float(text)
            except ValueError:
                value = math.nan
        if not math.isfinite(value):
            raise ModelError(f"{name} must be a {self.what} such as {self.example}, not '{text}'")
        return value

    def initial_input(self, params):
        return params["start"]

    def quantity(self, state, params):
        return params["quantity"]

    def value(self, state, params):
        return state

    def with_value(self, state, value, params):
        return value
