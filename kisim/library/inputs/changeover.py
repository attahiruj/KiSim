"""A changeover switch (single pole, double throw). Each click during a run moves its common pin,
B, from A to C or back. It starts on A, as KiCad draws it. Its i is the current into B, and its
v is B's voltage to ground."""

from __future__ import annotations

from kisim.library.kind import Kind
from kisim.library.sketch import Circle, Line

ON_OHMS = 0.01
OFF_OHMS = 100e6  # finite, so that no net is left floating


class Changeover(Kind):
    role = "changeover"
    pins = (("B",), ("A",), ("C",))
    stock = frozenset({"Switch:SW_SPDT", "Switch:SW_Push_SPDT"})
    body_mm = 2.54  # half the distance between A and C
    frame = (2, 1)  # from C to A
    side = 0  # towards B

    def spice(self, name, nodes, params):
        common, a, c = nodes
        return [f"ra{name} {common} {a} {OFF_OHMS}", f"rc{name} {common} {c} {OFF_OHMS}"]

    def initial_input(self, params):
        return "A"

    def click(self, state):
        return "C" if state == "A" else "A"

    def apply_input(self, name, state, params):
        on_a = state != "C"
        return [
            f"alter ra{name} = {ON_OHMS if on_a else OFF_OHMS}",
            f"alter rc{name} = {OFF_OHMS if on_a else ON_OHMS}",
        ]

    def results(self, currents, voltages, params):
        return {"i": currents[0], "v": voltages[0]}

    def look(self, values, params):
        return "C" if values.get("input") == "C" else "A"

    def draw(self, values, params, facing):
        """Like the stock Switch:SW_SPDT: x runs from C's contact to A's, and B's contact sits
        at y = 1.8. The lever reaches from B to the contact in use."""
        end = 1.0 if self.look(values, params) == "A" else -1.0
        return [
            Circle((0, 1.8), 0.18, outline=True),
            Circle((1.0, 0.2), 0.18, outline=True),
            Circle((-1.0, 0.2), 0.18, outline=True),
            Line(((0, 1.62), (end, 0.38))),
        ]


KIND = Changeover()
