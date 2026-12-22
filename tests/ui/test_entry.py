"""The window a part's value is typed into, on a real Tk window when there is a display."""

import os

import pytest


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


def test_a_value_is_set_corrected_or_left(root):
    from kisim.ui.entry import ValueEntry

    got = []

    def enter(text):
        if text == "bad":
            raise ValueError("Cannot read it.")
        got.append(text)

    entry = ValueEntry(root, "V1: new value", "9 V", enter, at=(100, 100))
    assert entry._entry.get() == "9 V" and entry._entry.selection_present()
    entry._entry.delete(0, "end")
    entry._entry.insert(0, "bad")
    entry._enter()
    assert entry.open and got == [] and entry._note.cget("text") == "Cannot read it."
    entry._entry.delete(0, "end")
    entry._entry.insert(0, "7 V")
    entry._enter()
    assert not entry.open and got == ["7 V"]

    left = ValueEntry(root, "V1: new value", "9 V", enter)
    left.close()
    left.close()  # twice does no harm
    assert not left.open and got == ["7 V"]
