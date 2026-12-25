"""The scope window's mouse handling, on a real Tk window when there is a display."""

import math
import os
from array import array

import pytest

from kisim.scope.capture import Record
from kisim.scope.settings import Settings


def _record(seconds=0.05, steps=50_000, frequency=1000.0):
    times = array("d", (seconds * i / steps for i in range(steps + 1)))
    values = array("d", (math.sin(2 * math.pi * frequency * t) for t in times))
    return Record(times, {"IN": values, "OUT": array("d", (v / 2 for v in values))})


@pytest.fixture
def scope():
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        pytest.skip("no display")
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tk cannot open the display")
    root.withdraw()
    from kisim.ui.scope import ScopeWindow

    whole = _record()
    changes = []

    def record(since):
        first = next(i for i, t in enumerate(whole.times) if t >= since)
        return Record(whole.times[first:], {k: v[first:] for k, v in whole.values.items()})

    window = ScopeWindow(
        root, "test", {"A": "IN", "B": "OUT"}, Settings(geometry="1000x700+0+0"),
        record=record, clock=lambda: whole.end, status=lambda: "", on_change=changes.append,
    )  # fmt: skip
    window.changes = changes
    root.update()
    window._size = (1000, 400)
    window.update(1000.0)
    yield window
    window.close()
    root.destroy()


def _texts(scope, tag):
    canvas = scope._canvas
    return [
        canvas.itemcget(i, "text") for i in canvas.find_withtag(tag) if canvas.type(i) == "text"
    ]


class Event:
    def __init__(self, x=0, y=0, state=0):
        self.x, self.y, self.state = x, y, state


def test_the_wheel_zooms_around_the_pointer_without_saving_until_it_settles(scope):
    frame = scope.display.frame
    assert frame.status == "Trig'd"
    at = frame.start + 0.75 * frame.span  # the time under three quarters across
    scope._wheel(Event(x=750), -1)  # zoom in
    assert scope.settings.time_per_div == pytest.approx(0.5e-3)
    zoomed = scope.display.frame
    assert zoomed.start + 0.75 * zoomed.span == pytest.approx(at)
    assert scope.changes == []  # saving waits for the wheel to stop
    scope._flush()
    assert len(scope.changes) == 1


def test_dragging_pans_time_and_the_selected_channel(scope):
    start = scope.display.frame.start
    scope._press(Event(500, 200))
    scope._drag(Event(400, 150))  # a tenth of the screen left, half a division up
    scope._release(None)
    assert scope.settings.delay == pytest.approx(scope.settings.time_per_div)
    assert scope.display.frame.start == pytest.approx(start + scope.settings.time_per_div)
    assert scope.settings.channels["A"].position == pytest.approx(1.0)
    scope._recentre()
    assert scope.settings.delay == 0
    assert scope.display.frame.start == pytest.approx(start)


def test_control_wheel_zooms_volts_and_the_screen_is_labelled(scope):
    scope._wheel(Event(500, 200, state=0x4), -1)
    assert scope.settings.channels["A"].volts_per_div == pytest.approx(0.5)
    texts = _texts(scope, "scale")
    assert "A 500 mV/div" in texts
    assert any(t.endswith("ms") for t in texts)  # times along the bottom
    scope._hover(Event(500, 200))
    pointer = _texts(scope, "pointer")
    assert pointer and pointer[0].startswith("t ") and "A " in pointer[0]


def test_a_held_screen_pans_back_through_a_longer_recording(scope):
    scope._toggle_run()
    assert not scope.settings.running
    first = scope.display.frame.start
    scope._pan(-0.03)  # three screens back: older than one update fetches
    frame = scope.display.frame
    assert frame.start == pytest.approx(first - 0.03)
    assert frame.times[0] <= frame.start + 1e-9
    assert frame.times[-1] >= frame.start + frame.span - 1e-9


def test_dragging_the_trigger_level_marker_sets_the_level(scope):
    width, height = scope._size
    y = scope._level_y("A")
    scope._press(Event(width - 4, y))
    assert scope._dragging == ("level", "A")
    scope._drag(Event(width - 4, height / 2 - height / 8))  # a division above 0 V at 1 V/div
    scope._release(None)
    assert scope.settings.trigger_level == pytest.approx(1.0)
    assert scope.settings.delay == 0  # it did not pan


def test_dragging_the_trigger_marker_moves_the_trigger_across(scope):
    scope._press(Event(500, 4))
    assert scope._dragging == ("trigger", None)
    scope._drag(Event(250, 4))
    scope._release(None)
    assert scope.settings.trigger_at == pytest.approx(0.25)


def test_dragging_a_channel_marker_selects_and_moves_that_channel(scope):
    scope.settings.channels["B"].position = 2.0
    scope._redraw()
    scope._press(Event(6, scope._ground_y("B")))
    assert scope._dragging == ("ground", "B")
    assert scope._selected == "B"
    scope._drag(Event(6, scope._size[1] / 2))
    scope._release(None)
    assert scope.settings.channels["B"].position == pytest.approx(0.0)
    assert scope.settings.channels["A"].position == 0.0


def test_a_channel_is_selected_and_hidden_by_separate_controls(scope):
    scope._select_channel("B")
    assert scope._selected == "B" and scope.settings.channels["B"].shown
    scope._select_channel("B")  # selecting again does not hide it
    assert scope.settings.channels["B"].shown
    scope._toggle_shown("B")
    assert not scope.settings.channels["B"].shown
    scope._select_channel("B")  # selecting a hidden channel shows it
    assert scope.settings.channels["B"].shown


def test_a_typed_scale_goes_to_the_nearest_step():
    from kisim.scope.analysis import TIME_PER_DIV, VOLTS_PER_DIV
    from kisim.ui.scope import nearest

    assert nearest(TIME_PER_DIV, 1.7e-3) == pytest.approx(2e-3)
    assert nearest(VOLTS_PER_DIV, 0.3) == pytest.approx(0.2)


def _field(scope, key):
    """The field open over a stepper's number."""
    import tkinter

    found = [w for w in scope._widgets[key].master.winfo_children() if type(w) is tkinter.Entry]
    return found[0] if found else None


def _type(scope, key, text, press="<Return>"):
    """Type `text` as a stepper's value and press Enter. Gives the field if it is still open."""
    scope._edit(key)
    entry = _field(scope, key)
    entry.delete(0, "end")
    entry.insert(0, text)
    scope._window.update()
    entry.focus_force()
    scope._window.update()
    entry.event_generate(press)
    scope._window.update()
    return _field(scope, key)


def test_fields_hold_a_number_with_its_unit_beside_them(scope):
    scope.settings.time_per_div = 2e-3
    scope._refresh_controls()
    assert (scope._widgets["time"].cget("text"), scope._widgets["time_unit"].cget("text")) == (
        "2", "ms",
    )  # fmt: skip
    scope._edit("time")
    assert _field(scope, "time").get() == "2"
    assert scope._widgets["time_unit"].cget("text") == "ms"
    assert "from 100 ns to 1 s" in scope._hint.cget("text")
    scope._end_edit()
    assert _field(scope, "time") is None and scope.settings.time_per_div == 2e-3
    assert _type(scope, "time", "5") is None
    assert scope.settings.time_per_div == pytest.approx(5e-3)
    assert _type(scope, "time", "200 us") is None  # a unit is understood all the same
    assert scope.settings.time_per_div == pytest.approx(200e-6)
    assert _type(scope, "time", "3", press="<Escape>") is None
    assert scope.settings.time_per_div == pytest.approx(200e-6)


def test_a_number_beyond_the_limits_is_refused_and_can_be_corrected(scope):
    before = scope.settings.channels["A"].position
    entry = _type(scope, "position", "9")
    assert entry is not None and scope.settings.channels["A"].position == before
    assert "from -4 to 4 div" in scope._hint.cget("text")
    entry.delete(0, "end")
    entry.insert(0, "-2")
    entry.event_generate("<Return>")
    assert scope.settings.channels["A"].position == -2
    entry = _type(scope, "level", "high")
    assert entry is not None and "Cannot read" in scope._hint.cget("text")


def test_a_button_ends_the_typing_first(scope):
    scope._edit("trigger_at")
    entry = _field(scope, "trigger_at")
    entry.delete(0, "end")
    entry.insert(0, "30")
    scope._widgets["edge_falling"].event_generate("<Button-1>")
    scope._window.update()
    assert _field(scope, "trigger_at") is None
    assert scope.settings.trigger_at == pytest.approx(0.3) and not scope.settings.trigger_rising


def test_typed_values_and_keys_change_the_settings(scope):
    scope._enter_time(200e-6)
    assert scope.settings.time_per_div == pytest.approx(200e-6)
    scope._enter_level(-1.5)
    assert scope.settings.trigger_level == pytest.approx(-1.5)

    class Key:
        def __init__(self, keysym):
            self.keysym, self.widget = keysym, scope._canvas

    scope._key(Key("c"))
    assert scope.settings.cursors
    scope._key(Key("2"))
    assert scope._selected == "B"
    scope._key(Key("h"))
    assert not scope.settings.channels["B"].shown
    scope._key(Key("space"))
    assert not scope.settings.running


def test_a_channel_nobody_has_set_grows_its_scale_until_the_trace_fits(scope):
    def show(volts):
        record = Record(
            array("d", (i * 1e-6 for i in range(50_001))),
            {n: array("d", [volts] * 50_001) for n in ("IN", "OUT")},
        )
        scope._record, scope._drawn_at = lambda _since: record, None
        scope._last_draw = 0.0
        scope.update(2000.0)
        return scope.settings.channels["A"].volts_per_div

    assert show(3.0) == 1.0
    assert show(5.0) == 2.0
    assert show(-12.0) == 5.0
    assert show(1.0) == 5.0  # never smaller by itself, so that a varying trace stays put
    scope._step_volts("A", -1)
    assert show(12.0) == 2.0  # set by hand: left alone
    assert scope.settings.channels["B"].volts_per_div == 5.0


def test_a_saved_scale_is_left_alone(scope):
    from kisim.scope.settings import Channel
    from kisim.ui.scope import ScopeWindow

    settings = Settings()
    settings.channels["A"] = Channel(volts_per_div=1.0)
    other = ScopeWindow(
        None, "test", {"A": "IN", "B": "OUT"}, settings, record=None, clock=None, status=None,
        on_change=lambda _s: None,
    )  # fmt: skip
    assert list(other._new) == ["B"]


def test_drawing_does_not_load_a_font_each_time(scope, monkeypatch):
    # Loading one takes ten times as long as the rest of a redraw: the scope lagged for it
    import tkinter.font

    made = []
    monkeypatch.setattr(tkinter.font.Font, "__init__", lambda *a, **k: made.append(a))
    monkeypatch.setattr(tkinter.font.Font, "__del__", lambda self: None)
    scope._draw(scope.display.frame, 0.01)
    assert not made and _texts(scope, "scale")
