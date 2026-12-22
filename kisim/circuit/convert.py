"""Give stock KiCad parts the KiSim fields they need, so an existing circuit simulates as drawn.

On Start, a part that is simulated (not excluded, not a power symbol) but has no KiSim.Role is
looked up by its library symbol in kisim.library. If a kind adopts it, it gets that kind's
fields, with values taken from the symbol's Value where it says something useful. Fields the
user already set are kept. Anything no kind adopts is left alone, and model.build() reports it.

Knows nothing about KiCad's API.
"""

from __future__ import annotations

from kisim import library
from kisim.circuit.model import FORMAT_VERSION


def missing_fields(parts) -> dict[str, dict[str, str]]:
    """For each part read by link.read() that KiSim can fill in, the fields to add, by UUID."""
    parts = [part for part in parts if not part.reference.startswith("#") and not part.excluded]
    additions: dict[str, dict[str, str]] = {}
    for part in parts:
        symbol = library.stock_symbol(part.symbol)
        kind = library.by_symbol(symbol)
        if "KiSim.Role" in part.fields or kind is None:
            continue
        fields = kind.stock_fields(part.value, part.sim_params, symbol)
        if fields:
            additions[part.uuid] = {k: v for k, v in fields.items() if k not in part.fields}

    has_version = any("KiSim.Version" in part.fields for part in parts)
    if additions and not has_version:
        first = next(iter(additions))
        additions[first]["KiSim.Version"] = FORMAT_VERSION
    return additions
