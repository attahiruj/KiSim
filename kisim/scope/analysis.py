"""Triggering, measuring, scaling and thinning recorded signals. Plain functions on sequences of
times and values, which need not be evenly spaced: ngspice's steps are not."""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Sequence

# Settings a knob steps through, in the usual 1-2-5 sequence
VOLTS_PER_DIV = tuple(m * 10.0**e for e in range(-3, 2) for m in (1, 2, 5))[:-1]  # 1 mV..20 V
TIME_PER_DIV = tuple(m * 10.0**e for e in range(-7, 1) for m in (1, 2, 5))[:-2]  # 100 ns..1 s
DIVISIONS_X = 10
DIVISIONS_Y = 8


def step_up(steps: Sequence[float], value: float) -> float:
    """The smallest step at least `value`, or the largest step."""
    return next((s for s in steps if s >= value * (1 - 1e-9)), steps[-1])


def nudge(steps: Sequence[float], value: float, by: int) -> float:
    """The step `by` places from the one nearest `value`."""
    nearest = min(range(len(steps)), key=lambda i: abs(math.log(steps[i] / value)))
    return steps[min(max(nearest + by, 0), len(steps) - 1)]


def find_trigger(
    times: Sequence[float],
    values: Sequence[float],
    level: float,
    rising: bool,
    earliest: float,
    latest: float,
    first: bool = False,
) -> float | None:
    """The time of the latest crossing of `level` in the given direction that lies between
    `earliest` and `latest`, or with `first` the first one, interpolated between samples, or
    None."""
    if len(times) < 2 or latest < earliest:
        return None
    low = max(bisect_left(times, earliest), 1)
    high = min(bisect_right(times, latest), len(times) - 1)
    for i in range(low, high + 1) if first else range(high, low - 1, -1):
        before, after = values[i - 1], values[i]
        crossed = before < level <= after if rising else before > level >= after
        if crossed:
            t0, t1 = times[i - 1], times[i]
            fraction = (level - before) / (after - before)
            return t0 + (t1 - t0) * fraction
    return None


def sample_at(times: Sequence[float], values: Sequence[float], t: float) -> float | None:
    """The value at time `t`, interpolated, or None outside the samples."""
    if not times or t < times[0] or t > times[-1]:
        return None
    i = bisect_left(times, t)
    if i == 0 or times[i] == t:
        return values[i]
    t0, t1 = times[i - 1], times[i]
    return values[i - 1] + (values[i] - values[i - 1]) * (t - t0) / (t1 - t0)


def window(
    times: Sequence[float], values: Sequence[float], start: float, end: float
) -> tuple[list[float], list[float]]:
    """The samples from `start` to `end`, with one more on each side so lines reach the edges."""
    first = max(bisect_left(times, start) - 1, 0)
    last = min(bisect_right(times, end) + 1, len(times))
    return list(times[first:last]), list(values[first:last])


def measure(times: Sequence[float], values: Sequence[float]) -> dict[str, float]:
    """max, min, pp, mean and rms, weighted by time, and freq, period and duty if the signal
    repeats. Empty without at least two samples."""
    if len(times) < 2 or times[-1] <= times[0]:
        return {}
    high, low = max(values), min(values)
    area = square = 0.0
    for i in range(1, len(times)):
        dt = times[i] - times[i - 1]
        a, b = values[i - 1], values[i]
        area += (a + b) / 2 * dt
        square += (a * a + a * b + b * b) / 3 * dt
    span = times[-1] - times[0]
    result = {
        "max": high, "min": low, "pp": high - low,
        "mean": area / span, "rms": math.sqrt(max(square / span, 0.0)),
    }  # fmt: skip
    result.update(_repetition(times, values, high, low))
    return result


def _repetition(times, values, high, low) -> dict[str, float]:
    """freq, period and duty, from crossings of the middle level with 10% hysteresis."""
    if high - low <= 1e-12 * max(abs(high), abs(low), 1.0):
        return {}
    middle = (high + low) / 2
    band = (high - low) * 0.1
    rises, falls = [], []
    state = values[0] > middle
    for i in range(1, len(times)):
        v = values[i]
        if not state and v >= middle + band:
            state = True
            rises.append(_crossing(times, values, i, middle))
        elif state and v <= middle - band:
            state = False
            falls.append(_crossing(times, values, i, middle))
    if len(rises) < 2:
        return {}
    period = (rises[-1] - rises[0]) / (len(rises) - 1)
    if period <= 0:
        return {}
    result = {"period": period, "freq": 1 / period}
    after = [f for f in falls if f > rises[0]]
    if after:
        result["duty"] = min(max((after[0] - rises[0]) / period, 0.0), 1.0)
    return result


def _crossing(times, values, i, level) -> float:
    """Where the line through samples i-1 and i, or the earlier samples, crosses `level`."""
    j = i
    while j > 1 and (values[j - 1] - level) * (values[i] - level) > 0:
        j -= 1
    a, b = values[j - 1], values[j]
    if a == b:
        return times[j]
    return times[j - 1] + (times[j] - times[j - 1]) * (level - a) / (b - a)


def thin(
    times: Sequence[float], values: Sequence[float], start: float, end: float, columns: int
) -> list[tuple[float, float]]:
    """At most about two points per screen column, keeping each column's lowest and highest
    value in the order they came, so fast signals still fill the band they cover."""
    if columns <= 0 or end <= start:
        return []
    if len(times) <= 2 * columns:
        return list(zip(times, values))
    points: list[tuple[float, float]] = []
    width = (end - start) / columns
    column = None
    low = high = None
    for t, v in zip(times, values):
        index = int((t - start) // width)
        if index != column:
            if column is not None:
                points.extend(sorted((low, high), key=lambda p: p[0]))
            column, low, high = index, (t, v), (t, v)
        else:
            if v < low[1]:
                low = (t, v)
            if v > high[1]:
                high = (t, v)
    if column is not None:
        points.extend(sorted((low, high), key=lambda p: p[0]))
    return points


def autoset(
    measurement: dict[str, float], band: float = DIVISIONS_Y, centre: float = 0.0
) -> tuple[float, float, float | None]:
    """V/div and position (in divisions) that fit a signal to three quarters of a band of
    `band` divisions whose middle is `centre` divisions above the screen's, and a time/div that
    shows about three periods, or None if it does not repeat."""
    pp = measurement.get("pp", 0.0)
    middle = (measurement.get("max", 0.0) + measurement.get("min", 0.0)) / 2
    fit = band * 0.75
    volts = step_up(VOLTS_PER_DIV, pp / fit) if pp > 0 else step_up(VOLTS_PER_DIV, abs(middle))
    position = centre - middle / volts
    position = min(max(position, -DIVISIONS_Y / 2), DIVISIONS_Y / 2)
    period = measurement.get("period")
    seconds = step_up(TIME_PER_DIV, 3 * period / DIVISIONS_X) if period else None
    return volts, position, seconds
