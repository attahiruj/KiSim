import pytest

from kisim.circuit import units


@pytest.mark.parametrize(
    "text, ohms",
    [
        ("330", 330), ("330R", 330), ("330 ohm", 330), ("1k", 1e3), ("1K", 1e3), ("1 kohm", 1e3),
        ("4k7", 4700), ("4.7k", 4700), ("1M", 1e6), ("1meg", 1e6), ("10m", 0.01), ("2R2", 2.2),
        ("1kΩ", 1e3),
    ],
)  # fmt: skip
def test_parse_value(text, ohms):
    assert units.parse_value(text) == pytest.approx(ohms)


@pytest.mark.parametrize("text", ["", "R", "abc", "1.5k5", "10nF"])
def test_parse_value_rejects(text):
    with pytest.raises(ValueError):
        units.parse_value(text)


@pytest.mark.parametrize(
    "value, unit, text",
    [
        (9.03e-3, "A", "9.03 mA"), (4e-8, "A", "40.0 nA"), (2.0, "V", "2.00 V"),
        (-0.5, "V", "-500 mV"), (0.0, "V", "0 V"), (1e-14, "A", "0 A"), (12.345, "V", "12.3 V"),
        (999.6, "V", "1.00 kV"), (4.7e-6, "A", "4.70 µA"),
    ],
)  # fmt: skip
def test_si(value, unit, text):
    assert units.si(value, unit) == text


def test_reading_follows_the_order_asked_for():
    values = {"v": 2.98, "i": 9.03e-3}
    assert units.reading(values, "vi") == "2.98 V  9.03 mA"
    assert units.reading(values, "i") == "9.03 mA"
    assert units.reading({"v": 1.0}, "vi") == "1.00 V"  # a probe has no current


@pytest.mark.parametrize(
    "value, step", [(9, 1), (5, 0.5), (12, 1), (3.3, 0.5), (1.5, 0.2), (230, 20), (1e-3, 1e-4)]
)
def test_nice_step_is_a_round_tenth(value, step):
    from kisim.circuit.units import nice_step

    assert nice_step(value, 1.0) == pytest.approx(step)
    assert nice_step(-value, 1.0) == pytest.approx(step)
    assert nice_step(0, 0.5) == 0.5


@pytest.mark.parametrize(
    "value, unit, text",
    [(9, "V", "9 V"), (9.5, "V", "9.5 V"), (5e-4, "A", "500 µA"), (1.2e-3, "A", "1.2 mA"),
     (0, "V", "0 V"), (12.25, "V", "12.25 V")],
)  # fmt: skip
def test_setting_is_short(value, unit, text):
    from kisim.circuit.units import setting

    assert setting(value, unit) == text
