"""The window a part's value is typed into, on a real Tk window when there is a display."""

import os

import pytest

from kisim.circuit.quantity import Quantity


@pytest.fixture
def root():
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        pytest.skip("no display")
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("Tk cannot open the display")
    root.withdraw()
    yield root
    root.destroy()


VOLTS = Quantity("voltage", "V", 9.0, 0.0, 50.0, 1.0, prefixed=True)


@pytest.fixture
def got():
    return []


@pytest.fixture
def entry(root, got):
    from kisim.ui.entry import ValueEntry

    return ValueEntry(root, "V1: voltage", VOLTS, 9.0, got.append, at=(100, 100))


def _type(entry, text):
    entry.entry.delete(0, "end")
    entry.entry.insert(0, text)


def test_the_field_holds_a_number_and_its_unit_and_limits_stand_beside_it(entry, got):
    assert entry.entry.get() == "9" and entry.entry.selection_present()
    assert entry.unit == "V" and entry.note == "From 0 to 50 V"
    _type(entry, "7.5")
    entry._enter()
    assert not entry.open and got == [7.5]
    entry.close()  # twice does no harm


def test_what_cannot_be_set_is_said_as_it_is_typed_and_can_be_corrected(entry, got):
    _type(entry, "60")
    assert entry.note == "It must be from 0 to 50 V."
    entry._enter()
    assert entry.open and got == []
    _type(entry, "lots")
    assert "Cannot read" in entry.note
    _type(entry, "-")  # nothing is wrong yet
    assert entry.note == "From 0 to 50 V"
    _type(entry, "")
    entry._enter()
    assert entry.open and got == []
    _type(entry, "500 mV")  # a unit is understood all the same
    entry._enter()
    assert not entry.open and got == [0.5]


def test_steps_keep_to_the_limits(entry, got):
    entry.step(1)
    assert entry.entry.get() == "10"
    _type(entry, "49.5")
    entry.step(1)
    assert entry.entry.get() == "50"
    entry.step(1)
    entry._enter()
    assert got == [50]


def test_a_small_current_is_typed_in_the_unit_it_is_shown_in(root, got):
    from kisim.ui.entry import ValueEntry

    amps = Quantity("current", "A", 1e-3, 0.0, 5e-3, 1e-4, prefixed=True)
    entry = ValueEntry(root, "I1: current", amps, 1e-3, got.append)
    assert entry.entry.get() == "1" and entry.unit == "mA" and entry.note == "From 0 to 5 mA"
    entry.step(1)
    assert entry.entry.get() == "1.1"
    _type(entry, "2")
    entry._enter()
    assert got == [pytest.approx(2e-3)]
