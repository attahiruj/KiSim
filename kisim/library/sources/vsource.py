"""An ideal DC voltage source, or a battery. KiSim.V is the voltage.

During a run its − and + buttons step the voltage, by KiSim.Step if set (such as 0.5) or else by
about a tenth of KiSim.V, never past 0: a 9 V battery steps by 1 V, from 0 V up."""

from __future__ import annotations

import re

from kisim.circuit import units
from kisim.circuit.errors import ModelError
from kisim.library.kind import Kind, number


class VoltageSource(Kind):
    role = "vsource"
    pins = (("+", "1"), ("-", "2"))
    stock = frozenset({"Simulation_SPICE:VDC", "Device:Battery", "Device:Battery_Cell"})
    clickable = False
    adjustable = True

    def stock_fields(self, value, sim_params, symbol=""):
        # KiCad's own simulator keeps the voltage in Sim.Params as dc=5; else try the Value
        dc = re.search(r"\bdc\s*=\s*(\d+(?:\.\d+)?|\.\d+)", sim_params, re.IGNORECASE)
        volts = dc or re.search(r"(\d+(?:\.\d+)?|\.\d+)", value)
        if not volts:
            return None  # no voltage to go on; let model.build() say what to fix
        return {"KiSim.Role": self.role, "KiSim.V": volts.group(1)}

    def params(self, part):
        volts = number(part, "KiSim.V")
        step = step_field(part, "V") or units.nice_step(volts, 0.5)
        return {"volts": volts, "step": step}

    def spice(self, name, nodes, params):
        plus, minus = nodes
        return [f"v{name} {plus} {minus} {params['volts']:.12g}"]

    def results(self, currents, voltages, params):
        # The current into the plus pin; a source's is more useful going out of it
        return {"i": -currents[0], "v": voltages[0] - voltages[1]}

    def initial_input(self, params):
        return params["volts"]

    def adjust(self, state, steps, params):
        return stepped(state, steps, params["step"], params["volts"])

    def typed(self, text, state, params):
        return typed(text, "V", params["volts"])

    def apply_input(self, name, state, params):
        return [f"alter v{name} = {state:.12g}"]

    def setting(self, state, params):
        return units.setting(state, "V")


def step_field(part, unit: str) -> float | None:
    """KiSim.Step, the step of an adjustable source's buttons, if set."""
    text = part.fields.get("KiSim.Step", "").strip()
    if not text:
        return None
    try:
        step = abs(units.parse_value(text, unit))
    except ValueError:
        raise ModelError(f"KiSim.Step must be a number such as 0.5, not '{text}'") from None
    if not step:
        raise ModelError("KiSim.Step must be above zero")
    return step


def typed(text: str, unit: str, start: float) -> float:
    """A source's value typed by hand, on the side of 0 that `start` is on, as for its buttons."""
    try:
        value = units.read_value(text, unit)
    except ValueError:
        example = "7.5 V" if unit == "V" else "2 mA"
        raise ValueError(f"Cannot read \u201c{text.strip()}\u201d. Try {example}.") from None
    if value * start < 0:
        raise ValueError(f"It must be 0 or {'above' if start > 0 else 'below'}.")
    return value


def stepped(value: float, steps: int, step: float, start: float) -> float:
    """`value` moved by `steps` steps, kept on the side of 0 that `start` is on."""
    value = float(f"{value + steps * step:.10g}")
    if start > 0:
        return max(value, 0.0)
    if start < 0:
        return min(value, 0.0)
    return value


KIND = VoltageSource()
