"""Settings typed by hand, by double-clicking an adjustable part's value during a run."""

import math

import pytest

from kisim import library
from kisim.circuit.errors import ModelError
from kisim.circuit.quantity import Quantity, round_above
from kisim.circuit.schematic import Part
from kisim.library import checks
from kisim.library.inputs import potentiometer
from kisim.library.sources import isource, vsource


def _source(kind, start, **limits):
    fields = {kind.source_field: start, **{f"KiSim.{k}": v for k, v in limits.items()}}
    return kind.params(Part(uuid="u", reference="V1", value="", fields=fields, pins=[]))


@pytest.mark.parametrize(
    ("kind", "params", "state", "text", "expected"),
    [
        (vsource.KIND, _source(vsource.KIND, "9"), 9.0, "7.5", 7.5),
        (vsource.KIND, _source(vsource.KIND, "9"), 9.0, "12 V", 12.0),
        (vsource.KIND, _source(vsource.KIND, "9"), 9.0, " 500mV ", 0.5),
        (vsource.KIND, _source(vsource.KIND, "9"), 9.0, "7,5", 7.5),
        (vsource.KIND, _source(vsource.KIND, "-5"), -5.0, "\u22123.3", -3.3),
        (isource.KIND, _source(isource.KIND, "1m"), 1e-3, "2 mA", 2e-3),
        (isource.KIND, _source(isource.KIND, "1m"), 1e-3, "0", 0.0),
        (potentiometer.KIND, {}, (0.5, 0.1), "25 %", (0.25, 0.1)),
        (potentiometer.KIND, {}, (0.5, 0.1), "33", (0.33, 0.1)),
    ],
)
def test_a_typed_setting_is_read(kind, params, state, text, expected):
    assert kind.typed(text, state, params) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("kind", "params", "text", "message"),
    [
        (vsource.KIND, _source(vsource.KIND, "9"), "lots", "Cannot read .* such as 9"),
        (vsource.KIND, _source(vsource.KIND, "9"), "", "Cannot read"),
        (vsource.KIND, _source(vsource.KIND, "9"), "1,000", "Cannot read"),
        (vsource.KIND, _source(vsource.KIND, "9"), "-1", "from 0 to 50 V"),
        (vsource.KIND, _source(vsource.KIND, "9"), "51", "from 0 to 50 V"),
        (isource.KIND, _source(isource.KIND, "1m"), "5 V", "Cannot read"),
        (isource.KIND, _source(isource.KIND, "1m"), "1", "from 0 to 0.005 A"),
        (potentiometer.KIND, {}, "101", "from 0 to 100 %"),
        (potentiometer.KIND, {}, "nan", "from 0 to 100 %"),
    ],
)
def test_what_is_wrong_with_a_typed_setting_is_said(kind, params, text, message):
    with pytest.raises(ValueError, match=message):
        kind.typed(text, (0.5, 0.1), params)


@pytest.mark.parametrize(
    ("start", "limits", "low", "high"),
    [
        ("5", {}, 0, 20),
        ("3.3", {}, 0, 10),
        ("-5", {}, -20, 0),
        ("0", {}, -10, 10),
        ("230", {}, 0, 1000),
        ("5", {"Max": "12"}, 0, 12),
        ("5", {"Min": "-12 V", "Max": "12 V"}, -12, 12),
    ],
)
def test_a_source_has_limits(start, limits, low, high):
    quantity = _source(vsource.KIND, start, **limits)["quantity"]
    assert (quantity.low, quantity.high) == (low, high)


def test_a_source_set_outside_its_own_limits_says_so():
    with pytest.raises(ModelError, match="KiSim.V is 9 V, outside its limits, 0 to 5 V"):
        _source(vsource.KIND, "9", Max="5")
    with pytest.raises(ModelError, match="KiSim.Max must be"):
        _source(vsource.KIND, "9", Max="lots")


def test_every_adjustable_part_keeps_within_its_limits():
    adjustable = [k for k in library.KINDS.values() if k.adjustable]
    assert adjustable
    for kind in adjustable:
        params = checks.example(kind, min(kind.stock))[1]
        state = kind.initial_input(params)
        quantity = kind.quantity(state, params)
        assert math.isfinite(quantity.low) and math.isfinite(quantity.high), kind.role
        for steps, end in ((-1_000_000, quantity.low), (1_000_000, quantity.high)):
            assert kind.value(kind.adjust(state, steps, params), params) == end, kind.role


def test_buttons_step_by_one():
    for kind in (k for k in library.KINDS.values() if k.adjustable):
        params = checks.example(kind, min(kind.stock))[1]
        quantity = kind.quantity(kind.initial_input(params), params)
        middle = (quantity.low + quantity.high) / 2
        unit = quantity.shown(quantity.default)[1]
        moved = float(quantity.number(quantity.moved(middle, 1) - middle, unit))
        assert moved == pytest.approx(0.001 if unit.startswith("k") else 1), kind.role


def test_numbers_are_shown_and_read_in_the_same_unit():
    amps = Quantity("current", "A", 1e-3, 0.0, 5e-3, prefixed=True)
    assert amps.shown(2.2e-3) == ("2.2", "mA") and amps.shown(0) == ("0", "mA")
    assert amps.read("2.2", "mA") == pytest.approx(2.2e-3)
    assert amps.read("2 mA", "A") == pytest.approx(2e-3)
    assert amps.limits("mA") == "0 to 5 mA"
    assert amps.ends(0.0) == (True, False) and amps.ends(5e-3) == (False, True)


def test_a_limit_is_a_round_number():
    assert [round_above(v) for v in (15, 27, 5, 0.003, 690)] == [20, 50, 5, 0.005, 1000]


def test_limits_far_apart_each_get_their_own_unit():
    from kisim.ui.scope import DELAY, TIME

    assert TIME.limits("ms") == "100 ns to 1 s"
    assert "ms" in DELAY.limits("ms")
