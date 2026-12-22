"""Counting rapid taps from readings of the mouse."""

from kisim.ui.taps import NEAR, QUIET, Counter, Taps

UP, DOWN = (100, 100, False), (100, 100, True)


def _run(counter, readings, every=0.02, start=0.0):
    now = start
    for reading in readings:
        now += every
        counter.see(reading, now)
    return now


def test_each_press_counts_once_however_long_it_lasts():
    counter = Counter(UP, 0.0)
    _run(counter, [DOWN, DOWN, UP, DOWN, UP, UP, DOWN, DOWN, DOWN, UP])
    assert counter.count == 3 and not counter.over


def test_a_button_already_down_at_the_start_is_a_second_tap():
    counter = Counter(DOWN, 0.0)
    _run(counter, [DOWN, UP])
    assert counter.count == 1


def test_the_taps_are_over_once_quiet_but_not_while_held():
    counter = Counter(UP, 0.0)
    now = _run(counter, [DOWN] * 50)  # held for a second
    assert not counter.over
    now = _run(counter, [UP], start=now)
    assert not counter.over
    counter.see(UP, now + QUIET + 0.01)
    assert counter.over and counter.count == 1


def test_leaving_the_spot_ends_the_taps_without_counting():
    counter = Counter(UP, 0.0)
    counter.see((100 + NEAR + 1, 100, True), 0.02)
    assert counter.over and counter.count == 0


def test_a_mouse_that_cannot_be_read_still_ends():
    counter = Counter(None, 0.0)
    counter.see(None, 0.1)
    assert not counter.over
    counter.see(None, QUIET + 0.1)
    assert counter.over and counter.count == 0


def test_taps_are_taken_once_each_and_none_is_missed():
    readings = iter([UP, DOWN, UP, DOWN, UP])

    class Mouse:
        closed = False

        def read(self):
            return next(readings, (500, 500, False))  # then the pointer leaves

        def close(self):
            Mouse.closed = True

    taps = Taps(Mouse)
    taps._thread.join(2)
    assert taps.over and Mouse.closed
    assert taps.take() == 2 and taps.take() == 0
