"""Check that a kind keeps to the contract in library/kind.py. KiSim's tests run this on every
kind it has, and `kisim check-model` and Start on those in the user's own files.

Needs neither KiCad nor ngspice, so it cannot tell whether the netlist is right.
"""

from __future__ import annotations

import re
import sys

from kisim.circuit.errors import ModelError
from kisim.circuit.schematic import Part, Pin
from kisim.library.kind import Kind
from kisim.library.variant import PART_FIELD, Family, Variant

# What a symbol may say about itself, tried in turn until the kind can use one
VALUES = ("", "10k", "9V", "10mA", "100nF", "1mH", "100mA")
SIM_PARAMS = ("", "dc=5", "dc=0 ampl=1 f=1k", "y1=0 y2=5 tw=0.5m per=1m")


def problems(kind: Kind) -> list[str]:
    """What is wrong with `kind`, in words for whoever wrote it. Empty if nothing."""
    if not isinstance(kind, Kind):
        return [f"{kind!r} is not an instance of a Kind subclass"]
    found = []
    if not re.fullmatch(r"[a-z]+", kind.role):
        found.append(f"role must be lower case letters only, not '{kind.role}'")
    if not (sys.modules[type(kind).__module__].__doc__ or "").strip():
        found.append("its module needs a docstring saying what the part is")
    if kind.in_circuit and type(kind).spice is Kind.spice:
        found.append("it takes part in the circuit but has no spice()")
    if not kind.in_circuit and kind.measures_current:
        found.append("a part that is not in the circuit cannot have measures_current")
    if kind.adjustable and type(kind).quantity is Kind.quantity:
        found.append("an adjustable part needs quantity(), value() and with_value()")
    found += [
        f"stock symbols are written Library:Symbol, not '{symbol}'"
        for symbol in sorted(kind.stock)
        if not re.fullmatch(r"[\w.-]+:[\w.-]+", symbol)
    ]
    if found:
        return found
    if isinstance(kind, Family):  # rows without a symbol are only reached by KiSim.Part
        for variant in kind.variants:
            if not variant.stock:
                found += variant_problems(kind, variant)
    for symbol in sorted(kind.stock) or ([] if isinstance(kind, Family) else [""]):
        try:
            _exercise(kind, *example(kind, symbol))
        except Exception as error:  # noqa: BLE001 - whatever a model raises is its problem
            found.append(f"{symbol or kind.role}: {type(error).__name__}: {error}")
    return found


def variant_problems(family: Family, variant: Variant) -> list[str]:
    """What is wrong with a part number that no symbol stands for."""
    fields = {"KiSim.Role": family.role, PART_FIELD: variant.name}
    try:
        part = Part("uuid-X1", "X1", "", fields, _pins(family, variant.name))
        _exercise(family, part, family.params(part))
    except Exception as error:  # noqa: BLE001 - whatever a model raises is its problem
        return [f"{variant.name}: {type(error).__name__}: {error}"]
    return []


def example(kind: Kind, symbol: str) -> tuple[Part, dict]:
    """A part drawn with one of the kind's stock symbols, wired up, and its params."""
    pins = _pins(kind, symbol)
    problem: ModelError | None = None
    for sim_params in SIM_PARAMS:
        for value in VALUES:
            fields = kind.stock_fields(value, sim_params, symbol)
            if fields is None:
                continue
            part = Part("uuid-X1", "X1", value, fields, pins, symbol=symbol, sim_params=sim_params)
            try:
                return part, kind.params(part)
            except ModelError as error:
                problem = error
    raise problem or ModelError("stock_fields() never has fields for it")


def _pins(kind: Kind, name: str) -> list[Pin]:
    """Pins for a stock symbol or part number, each on a net of its own."""
    return [
        Pin(str(i + 1), names[0] if names else "", f"net{i}")
        for i, names in enumerate(kind.pins_for(name))
    ]


def _exercise(kind: Kind, part: Part, params: dict) -> None:
    """Use a part as a run does, raising ValueError for what is not as it should be."""
    if part.fields.get("KiSim.Role") != kind.role:
        raise ValueError("stock_fields() must set KiSim.Role to the kind's role")
    nets = kind.nets(part)
    if kind.in_circuit:
        lines = kind.spice("0", tuple(f"m0_{i}" for i in range(len(nets))), params)
        if not lines or not all(isinstance(line, str) for line in lines):
            raise ValueError("spice() must return netlist lines")
    values = kind.results((0.0,) * len(nets), (0.0,) * len(nets), params)
    state = kind.initial_input(params)
    if state is None:
        return
    if not (kind.clickable or kind.adjustable):
        raise ValueError("it has an input that nothing can change")
    if kind.clickable:
        kind.apply_input("0", kind.click(state), params)
        kind.springs_back(params)
    if kind.adjustable:
        for row in kind.rows(state, params):
            _exercise_row(kind, row, params)
    kind.settle(state, values, params)


def _exercise_row(kind: Kind, state, params: dict) -> None:
    """The same for one of its settings, as `state` from rows() has it."""
    quantity = kind.quantity(state, params)
    if not quantity.low <= kind.value(state, params) <= quantity.high:
        raise ValueError("an adjustable part must start within its limits")
    if not kind.setting(state, params):
        raise ValueError("setting() must say what an adjustable part is set to")
    for steps in (-1, 1):
        kind.apply_input("0", kind.adjust(state, steps, params), params)
    typed = kind.typed(kind.setting(state, params), state, params)
    if kind.setting(typed, params) != kind.setting(state, params):
        raise ValueError("typed() must read back what setting() shows")
