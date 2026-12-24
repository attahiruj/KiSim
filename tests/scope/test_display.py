"""What the screen shows for each trigger mode, coupling and math setting."""

import math
from array import array

import pytest

from kisim.scope import display
from kisim.scope.capture import Record
from kisim.scope.settings import Settings


def record(seconds=0.02, steps=20_000, frequency=1000.0, offset=0.0):
    times = array("d", (seconds * i / steps for i in range(steps + 1)))
    a = array("d", (offset + math.sin(2 * math.pi * frequency * t) for t in times))
    b = array("d", (2 * math.cos(2 * math.pi * frequency * t) for t in times))
    return Record(times, {"IN": a, "OUT": b})


def settings(**values):
    result = Settings(time_per_div=1e-3)
    for key, value in values.items():
        setattr(result, key, value)
    return result


def test_triggers_with_the_trigger_at_the_chosen_place():
    screen = display.Display({"A": "IN", "B": "OUT"})
    s = settings(trigger_level=0.0, trigger_at=0.5)
    frame = screen.update(record(), s)
    assert frame.status == display.TRIGGERED
    assert frame.trigger - frame.start == pytest.approx(0.005)
    # A rising zero crossing of sin(2 pi 1000 t) is at a whole millisecond
    assert frame.trigger * 1000 == pytest.approx(round(frame.trigger * 1000), abs=1e-3)
    assert frame.times[0] <= frame.start + 1e-12
    assert frame.times[-1] >= frame.start + frame.span - 1e-12


def test_auto_runs_free_and_normal_waits_without_a_trigger():
    screen = display.Display({"A": "IN"})
    free = screen.update(record(), settings(trigger_level=5.0, trigger_mode="auto"))
    assert free.status == display.AUTO
    assert free.start == pytest.approx(0.02 - 0.01)
    held = screen.update(record(), settings(trigger_level=5.0, trigger_mode="normal"))
    assert held is free and held.status == display.WAITING
    assert (
        display.Display({"A": "IN"}).update(
            record(), settings(trigger_level=5.0, trigger_mode="normal")
        )
        is None
    )


def test_single_stops_after_one_trigger_and_stop_holds():
    screen = display.Display({"A": "IN"})
    s = settings(trigger_mode="single")
    assert screen.update(record(), s) is None and s.running  # nothing before it was asked for
    first = screen.update(record(seconds=0.04, steps=40_000), s)
    assert first.status == display.TRIGGERED and s.running is False
    assert first.trigger == pytest.approx(0.02, abs=1e-6)  # the first since, not the latest
    again = screen.update(record(seconds=0.06, steps=60_000), s)
    assert again is first and again.status == display.STOPPED


def burst(seconds, at=0.1, step=1e-5):
    """Five 0.1 ms pulses from `at`, 0.2 ms apart, in an otherwise quiet recording."""
    times = array("d", (i * step for i in range(round(seconds / step) + 1)))
    pulses = [(at + n * 2e-4, at + n * 2e-4 + 1e-4) for n in range(5)]
    high = array("d", (5.0 * any(a <= t < b for a, b in pulses) for t in times))
    return Record(times, {"IN": high})


@pytest.mark.parametrize("mode", ["single", "normal"])
def test_a_burst_between_two_updates_is_not_missed(mode):
    """At 0.1 ms a division the screen is 1 ms, and updates come 100 ms of simulation apart."""
    screen = display.Display({"A": "IN"})
    s = settings(time_per_div=1e-4, trigger_level=2.5, trigger_mode=mode)
    assert screen.update(burst(0.05), s) is None
    later = burst(0.15)
    assert screen.since(s, later.end) < 0.05  # it asks for all it has not seen
    frame = screen.update(later, s)
    assert frame.status == display.TRIGGERED
    first, latest = 0.1, 0.1 + 4 * 2e-4
    assert frame.trigger == pytest.approx(first if mode == "single" else latest, abs=1e-5)


def test_a_single_shot_waits_on_through_a_restart():
    screen = display.Display({"A": "IN"})
    s = settings(time_per_div=1e-4, trigger_level=2.5, trigger_mode="single")
    screen.update(burst(0.09), s)
    screen.update(burst(0.02, at=0.03), s)  # time starts again from 0
    assert s.running
    assert screen.update(burst(0.05, at=0.03), s).trigger == pytest.approx(0.03, abs=1e-5)


def test_slow_time_bases_roll_in_auto():
    screen = display.Display({"A": "IN"})
    frame = screen.update(record(seconds=2.0, steps=20_000), settings(time_per_div=0.1))
    assert frame.status == display.ROLL and frame.start == pytest.approx(1.0)


def test_coupling_inversion_and_math():
    screen = display.Display({"A": "IN", "B": "OUT"})
    s = settings()
    s.channels["A"].coupling = "AC"
    s.channels["B"].inverted = True
    s.channels["C"].shown = True  # not connected, so not shown
    s.math = "A+B"
    frame = screen.update(record(offset=3.0), s)
    a = frame.shown["A"]
    assert sum(a) / len(a) == pytest.approx(0.0, abs=0.05)  # the 3 V offset is gone
    assert frame.shown["B"] == [-v for v in frame.values["B"]]
    assert frame.shown[display.MATH] == [
        x + y for x, y in zip(frame.values["A"], frame.values["B"])
    ]
    assert "C" not in frame.shown
    s.channels["A"].coupling = "GND"
    screen.shape(s)
    assert set(frame.shown["A"]) == {0.0}


def test_a_channel_between_two_nets_shows_their_difference_and_triggers_on_it():
    screen = display.Display({"TP1": ("IN", "OUT"), "TP2": "OUT"})
    s = settings(trigger_level=0.0)
    frame = screen.update(record(), s)
    assert frame.status == display.TRIGGERED
    i = len(frame.times) // 3
    t = frame.times[i]
    expected = math.sin(2 * math.pi * 1000 * t) - 2 * math.cos(2 * math.pi * 1000 * t)
    assert frame.values["TP1"][i] == pytest.approx(expected, abs=1e-3)
    # The trigger, on the first channel as none was chosen, sits mid-screen at a rising zero
    assert frame.trigger == pytest.approx(frame.start + frame.span / 2)


def test_math_and_the_trigger_use_channels_by_their_order():
    screen = display.Display({"TP3": "IN", "TP7": "OUT"})
    s = settings(math="A-B", trigger_source="TP7")
    frame = screen.update(record(), s)
    assert screen.source(s) == "TP7"
    m = frame.shown[display.MATH]
    assert m[5] == pytest.approx(frame.values["TP3"][5] - frame.values["TP7"][5])
    assert display.math_label("A-B", screen.names) == "TP3\u2212TP7"
    s.trigger_source = "gone"
    assert screen.source(s) == "TP3"


def test_the_delay_pans_a_triggered_screen_and_keeps_the_trigger_in_view_of_it():
    screen = display.Display({"A": "IN"})
    frame = screen.update(record(), settings(trigger_at=0.5))
    trigger = frame.trigger
    later = screen.update(record(), settings(trigger_at=0.5, delay=0.002))
    assert later.status == display.TRIGGERED
    assert later.start - later.trigger == pytest.approx(-0.005 + 0.002)
    earlier = screen.update(record(), settings(trigger_at=0.5, delay=-0.004))
    assert earlier.start - earlier.trigger == pytest.approx(-0.009)
    assert earlier.times[0] <= earlier.start + 1e-12
    assert trigger is not None


def test_an_untriggered_screen_pans_only_back_from_the_latest_samples():
    screen = display.Display({"A": "IN"})
    s = settings(time_per_div=0.1, delay=0.001)  # rolls
    frame = screen.update(record(seconds=2, steps=20_000), s)
    assert frame.status == display.ROLL
    assert frame.start + frame.span == pytest.approx(2.0)
    s.delay = -0.5
    frame = screen.update(record(seconds=2, steps=20_000), s)
    assert frame.start + frame.span == pytest.approx(1.5)


def test_rewindow_zooms_and_pans_a_held_frame_from_its_recording():
    screen = display.Display({"A": "IN"})
    s = settings(trigger_at=0.5)
    frame = screen.update(record(), s)
    trigger = frame.trigger
    s.running = False
    s.time_per_div = 0.2e-3
    zoomed = screen.rewindow(s)
    assert zoomed.trigger == trigger
    assert zoomed.span == pytest.approx(0.002)
    assert zoomed.start == pytest.approx(trigger - 0.001)
    assert zoomed.times[0] <= zoomed.start + 1e-12
    assert zoomed.times[-1] >= zoomed.start + zoomed.span - 1e-12
    s.delay = -0.003
    panned = screen.rewindow(s)
    assert panned.start == pytest.approx(trigger - 0.004)
    assert len(panned.times) > 100


def test_hold_keeps_a_longer_recording_to_pan_back_through():
    screen = display.Display({"A": "IN"})
    s = settings(trigger_at=0.5)
    whole = record(seconds=0.02)
    recent = Record(whole.times[10_000:], {k: v[10_000:] for k, v in whole.values.items()})
    frame = screen.update(recent, s)
    s.running = False
    s.delay = -(frame.trigger - 0.001)  # back to near the start of the whole recording
    assert screen.rewindow(s).times[0] >= 0.0099  # only the recent half to show
    screen.hold(whole)
    assert screen.rewindow(s).times[0] < 0.0011


def test_kept_and_fetched_history_cover_the_delay():
    screen = display.Display({"A": "IN"})
    s = settings(time_per_div=1e-3)
    assert screen.since(s, 1.0) == pytest.approx(1 - 0.03)
    assert screen.kept(s) == pytest.approx(0.1)
    s.delay = -0.05
    assert screen.since(s, 1.0) == pytest.approx(1 - 0.08)
    assert screen.most_delay(s) == pytest.approx(0.09)
