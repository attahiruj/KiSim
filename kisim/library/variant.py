"""Families: kinds that cover several part numbers, one row of data each.

A family's class says how its parts behave, once. What sets one part number apart from the next,
such as a scale or a range, is a Variant in the family's `variants`. So a part that differs only
in numbers from one KiSim has is a new row, not new code.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable, Mapping
from types import MappingProxyType
from typing import Any

from kisim.circuit.errors import ModelError
from kisim.library.kind import Kind

PART_FIELD = "KiSim.Part"


class Variant:
    """One part number of a family: its `name`, the KiCad symbols that are it, and its `data`,
    whatever the family reads, as in Variant("LM35", {"Sensor_Temperature:LM35-D"}, slope=0.01)."""

    def __init__(self, name: str, stock: Iterable[str] = (), **data: Any):
        self.name = name
        self.stock = frozenset(stock)
        self.data: Mapping[str, Any] = MappingProxyType(data)

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def __repr__(self) -> str:
        return f"Variant({self.name!r})"


class Family(Kind):
    variants: tuple[Variant, ...] = ()

    @property
    def stock(self) -> frozenset[str]:
        return frozenset(symbol for variant in self.variants for symbol in variant.stock)

    def with_variants(self, more: Iterable[Variant]) -> Family:
        """The same family with more parts, such as those in a user's own file."""
        extended = copy.copy(self)
        extended.variants = (*self.variants, *more)
        return extended

    def by_symbol(self, symbol: str) -> Variant | None:
        return next((v for v in self.variants if symbol in v.stock), None)

    def by_name(self, name: str) -> Variant | None:
        wanted = name.strip().lower()
        return next((v for v in self.variants if v.name.lower() == wanted), None)

    def stock_fields(self, value, sim_params, symbol=""):
        # The Value first, as one symbol may stand for several parts, such as any photoresistor
        variant = self.by_name(value) or self.by_symbol(symbol)
        if variant is None:
            return None
        return {"KiSim.Role": self.role, PART_FIELD: variant.name}

    def variant(self, part) -> Variant:
        """The row that KiSim.Part names."""
        name = part.fields.get(PART_FIELD, "")
        found = self.by_name(name)
        if found is None:
            known = ", ".join(v.name for v in self.variants)
            wrong = f"unknown {PART_FIELD} '{name}'" if name else f"missing field {PART_FIELD}"
            raise ModelError(f"{wrong} (a {self.role} can be: {known})")
        return found
