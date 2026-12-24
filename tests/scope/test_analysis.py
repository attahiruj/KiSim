"""Triggering, measuring and thinning, on hand-made signals."""

import math

import pytest

from kisim.scope import analysis


def sine(frequency=1000.0, amplitude=1.0, offset=0.0, seconds=0.01, steps=5000, phase=0.0):
    times = [seconds * i / steps for i in range(steps + 1)]
    values = [offset + amplitude * math.sin(2 * math.pi * frequency * t + phase) for t in times]
    return times, values


def square(frequency=1000.0, duty=0.25, low=0.0, high=5.0, seconds=0.01, steps=10000):
    times = [seconds * i / steps for i in range(steps + 1)]
    values = [high if (t * frequency) % 1 < duty else low for t in times]
    return times, values


def test_measures_a_sine():
    times, values = sine(amplitude=2.0, offset=1.0)
    m = analysis.measure(times, values)
    assert m["max"] == pytest.approx(3.0, abs=1e-3)
    assert m["min"] == pytest.approx(-1.0, abs=1e-3)
    assert m["pp"] == pytest.approx(4.0, abs=1e-3)
    assert m["mean"] == pytest.approx(1.0, abs=1e-3)
    assert m["rms"] == pytest.approx(math.sqrt(1 + 2.0**2 / 2), rel=1e-3)
    assert m["freq"] == pytest.approx(1000, rel=1e-3)
    assert m["period"] == pytest.approx(1e-3, rel=1e-3)


def test_measures_a_square_wave_duty():
    times, values = square(duty=0.25)
    m = analysis.measure(times, values)
    assert m["freq"] == pytest.approx(1000, rel=1e-2)
    assert m["duty"] == pytest.approx(0.25, abs=0.01)
    assert m["mean"] == pytest.approx(1.25, rel=1e-2)


def test_a_flat_line_has_no_frequency():
    m = analysis.measure([0.0, 1.0, 2.0], [3.0, 3.0, 3.0])
    assert m["pp"] == 0 and "freq" not in m
    assert analysis.measure([0.0], [1.0]) == {}


def test_measures_weigh_by_time_not_by_samples():
    # Many samples at 0 V over a short time, few at 1 V over a long time
    times = [i * 1e-6 for i in range(100)] + [100e-6, 2.0]
    values = [0.0] * 100 + [1.0, 1.0]
    assert sum(values) / len(values) < 0.02
    assert analysis.measure(times, values)["mean"] == pytest.approx(1.0, abs=1e-4)


@pytest.mark.parametrize("rising", [True, False])
def test_finds_the_latest_crossing_in_its_direction(rising):
    times, values = sine(frequency=1000.0)
    t = analysis.find_trigger(times, values, 0.5, rising, 0.0, 0.0095)
    assert t is not None and t <= 0.0095
    assert analysis.sample_at(times, values, t) == pytest.approx(0.5, abs=1e-3)
    slope = analysis.sample_at(times, values, t + 1e-6) - 0.5
    assert (slope > 0) == rising
    # Asin(0.5) is at 1/12 of a period, the falling crossing at 5/12
    expected = (9 + (1 / 12 if rising else 5 / 12)) * 1e-3
    assert t == pytest.approx(expected, abs=2e-6)


def test_finds_the_first_crossing_when_asked():
    times, values = sine(frequency=1000.0)
    t = analysis.find_trigger(times, values, 0.5, True, 0.0021, 0.0095, first=True)
    assert t == pytest.approx((3 + 1 / 12) * 1e-3, abs=2e-6)


def test_no_trigger_outside_the_signal_or_the_range():
    times, values = sine()
    assert analysis.find_trigger(times, values, 2.0, True, 0.0, 0.01) is None
    assert analysis.find_trigger(times, values, 0.5, True, 0.0045, 0.0046) is None


def test_thinning_keeps_peaks_and_order():
    times, values = sine(frequency=10_000, steps=100_000)
    points = analysis.thin(times, values, 0.0, 0.01, 50)
    assert len(points) <= 2 * 51
    assert max(v for _, v in points) == pytest.approx(1.0, abs=1e-3)
    assert min(v for _, v in points) == pytest.approx(-1.0, abs=1e-3)
    assert [t for t, _ in points] == sorted(t for t, _ in points)


def test_steps_and_autoset():
    assert analysis.step_up(analysis.VOLTS_PER_DIV, 0.3) == pytest.approx(0.5)
    assert analysis.nudge(analysis.TIME_PER_DIV, 1e-3, 1) == pytest.approx(2e-3)
    assert analysis.nudge(analysis.TIME_PER_DIV, 1.0, 1) == pytest.approx(1.0)  # the last
    volts, position, seconds = analysis.autoset(
        {"pp": 4.0, "max": 3.0, "min": -1.0, "period": 1e-3}
    )
    assert volts == pytest.approx(1.0)  # 4 V over about six divisions
    assert position == pytest.approx(-1.0)  # centred: the middle, 1 V, goes to the centre line
    assert seconds == pytest.approx(5e-4)  # about three periods across ten divisions
    # In the top half of the screen: 4 V over three of its four divisions, middle 2 up
    volts, position, _ = analysis.autoset({"pp": 4.0, "max": 3.0, "min": -1.0}, band=4, centre=2)
    assert volts == pytest.approx(2.0) and position == pytest.approx(1.5)
    assert analysis.autoset({"pp": 0.0, "max": 3.0, "min": 3.0})[0] == pytest.approx(5.0)
