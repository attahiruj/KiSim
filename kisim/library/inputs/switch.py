"""A single-throw switch, such as a toggle or DIP switch. Each click during a run closes or
opens it. It starts open."""

from __future__ import annotations

from kisim.library.inputs.button import Button
from kisim.library.sketch import Circle, Line


class Switch(Button):
    role = "switch"
    pins = (("1", "A"), ("2", "B"))
    stock = frozenset({"Switch:SW_SPST", "Switch:SW_DIP_x01"})
    body_mm = 2.54  # the stock contacts' outer edges

    def stock_fields(self, value, sim_params, symbol=""):
        return {"KiSim.Role": self.role}

    def springs_back(self, params):
        return False

    def params(self, part):
        return {}

    def draw(self, values, params, facing):
        """Like the stock Switch:SW_SPST: contacts at x = +-0.8, and a lever hinged by pin 1's
        contact. Closed, the lever lies on the other contact."""
        tip = (-1.0, 0.2) if self.look(values, params) else (-0.6, 0.7)
        return [
            Circle((-0.8, 0), 0.2, outline=True),
            Circle((0.8, 0), 0.2, outline=True),
            Line(((0.6, 0.1), tip)),
        ]


KIND = Switch()
