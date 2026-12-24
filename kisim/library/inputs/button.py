"""A push button. A click during a run presses it, and it comes back up by itself, unless its
KiSim.Mode is "latch": then it stays down until the next click."""

from __future__ import annotations

from kisim.circuit.errors import ModelError
from kisim.library.kind import Kind
from kisim.library.sketch import Circle, Line

PRESSED_OHMS = 0.01
RELEASED_OHMS = 100e6  # finite, so that no net is left floating


class Button(Kind):
    role = "button"
    pins = (("1",), ("2",))
    stock = frozenset({"Switch:SW_Push"})
    body_mm = 2.54  # the stock Switch:SW_Push contacts' outer edges

    def stock_fields(self, value, sim_params, symbol=""):
        return {"KiSim.Role": self.role}

    def params(self, part):
        mode = part.fields.get("KiSim.Mode", "").strip().lower()
        # KiSim up to 0.3.5 gave every button "toggle", so that says nothing about this one
        if mode not in ("", "momentary", "toggle", "latch"):
            raise ModelError("KiSim.Mode must be 'momentary' or 'latch'")
        return {"latches": mode == "latch"}

    def springs_back(self, params):
        return not params["latches"]

    def spice(self, name, nodes, params):
        plus, minus = nodes
        return [f"r{name} {plus} {minus} {RELEASED_OHMS}"]

    def initial_input(self, params):
        return False  # released

    def click(self, state):
        return not state

    def apply_input(self, name, state, params):
        return [f"alter r{name} = {PRESSED_OHMS if state else RELEASED_OHMS}"]

    def look(self, values, params):
        return bool(values.get("input"))

    def draw(self, values, params, facing):
        """Like the stock Switch:SW_Push: contacts at x = +-0.8, the bar above. Pressed, the bar
        touches the tops of the contacts."""
        bar = 0.2 if self.look(values, params) else 0.5
        return [
            Circle((-0.8, 0), 0.2, outline=True),
            Circle((0.8, 0), 0.2, outline=True),
            Line(((-1, bar), (1, bar))),
            Line(((0, bar), (0, bar + 0.7))),
            Line(((-0.3, bar + 0.7), (0.3, bar + 0.7))),
        ]


KIND = Button()
