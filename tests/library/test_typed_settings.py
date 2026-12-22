"""Settings typed by hand, by double-clicking an adjustable part's value during a run."""

import pytest

from kisim import library
from kisim.library.inputs import potentiometer
from kisim.library.kind import Kind
from kisim.library.sources import isource, vsource


@pytest.mark.parametrize(
    ("kind", "params", "state", "text", "expected"),
    [
        (vsource.KIND, {"volts": 9.0}, 9.0, "7.5 V", 7.5),
        (vsource.KIND, {"volts": 9.0}, 9.0, "12", 12.0),
        (vsource.KIND, {"volts": 9.0}, 9.0, " 500mV ", 0.5),
        (vsource.KIND, {"volts": -5.0}, -5.0, "-3.3", -3.3),
        (isource.KIND, {"amps": 1e-3}, 1e-3, "2 mA", 2e-3),
        (isource.KIND, {"amps": 1e-3}, 1e-3, "0", 0.0),
        (potentiometer.KIND, {}, (0.5, 0.1), "25 %", (0.25, 0.1)),
        (potentiometer.KIND, {}, (0.5, 0.1), "33", (0.33, 0.1)),
    ],
)
def test_a_typed_setting_is_read(kind, params, state, text, expected):
    assert kind.typed(text, state, params) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("kind", "params", "text", "message"),
    [
        (vsource.KIND, {"volts": 9.0}, "lots", "Cannot read"),
        (vsource.KIND, {"volts": 9.0}, "", "Cannot read"),
        (vsource.KIND, {"volts": 9.0}, "-1", "0 or above"),
        (isource.KIND, {"amps": 1e-3}, "5 V", "Cannot read"),
        (potentiometer.KIND, {}, "101", "from 0 % to 100 %"),
        (potentiometer.KIND, {}, "nan", "from 0 % to 100 %"),
    ],
)
def test_what_is_wrong_with_a_typed_setting_is_said(kind, params, text, message):
    with pytest.raises(ValueError, match=message):
        kind.typed(text, (0.5, 0.1), params)


def test_every_adjustable_kind_can_be_typed():
    adjustable = [k for k in library.KINDS.values() if k.adjustable]
    assert adjustable
    for kind in adjustable:
        assert type(kind).typed is not Kind.typed, kind.role
