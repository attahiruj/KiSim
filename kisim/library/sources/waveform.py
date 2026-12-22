"""Voltage sources that change over time: a sine wave and a pulse train (square wave). A circuit
with one runs over time. Their current is positive out of the + pin, as for a DC source.

The fields are read from KiCad's own Sim.Params when a stock symbol is adopted:

- Sine (Simulation_SPICE:VSIN): KiSim.Offset, KiSim.Amplitude and KiSim.Frequency, from
  dc, ampl and f.
- Pulse (Simulation_SPICE:VPULSE): KiSim.Low, KiSim.High, KiSim.Frequency and KiSim.Duty (0 to
  1), from y1, y2, per and tw. Its edges take a thousandth of a period.

Values may carry SI prefixes, such as 1k for a frequency or 500m for a voltage.
"""

from __future__ import annotations

import re

from kisim.circuit.errors import ModelError
from kisim.circuit.units import parse_value
from kisim.library.sources.vsource import VoltageSource

EDGE = 1e-3  # of a period
SHORTEST_EDGE = 1e-9  # seconds


def sim_params(text: str) -> dict[str, str]:
    """KiCad's Sim.Params, such as "dc=0 ampl=1 f=1k", as a dict."""
    return {k.lower(): v for k, v in re.findall(r"(\w+)\s*=\s*(\S+)", text)}


def _number(part, name: str, unit: str, default: str | None = None) -> float:
    text = part.fields.get(name) or default
    if text is None:
        raise ModelError(f"missing field {name}")
    try:
        return parse_value(text, unit)
    except ValueError:
        try:
            return float(text)
        except ValueError:
            raise ModelError(f"{name} must be a number, not '{text}'") from None


def _plain(text: str, unit: str) -> str | None:
    """`text` as a plain number, such as 1000 for 1k, or None if unreadable."""
    try:
        return f"{parse_value(text, unit):.6g}"
    except ValueError:
        try:
            return f"{float(text):.6g}"
        except ValueError:
            return None


class _Waveform(VoltageSource):
    """A source whose voltage follows a waveform: no setting to step, so no buttons."""

    clickable = True
    adjustable = False

    def initial_input(self, params):
        return None


class SineSource(_Waveform):
    role = "vsine"
    stock = frozenset({"Simulation_SPICE:VSIN"})
    timed = True

    def stock_fields(self, value, sim_params_text, symbol=""):
        given = sim_params(sim_params_text)
        fields = {"KiSim.Role": self.role}
        for name, key, default, unit in (
            ("KiSim.Offset", "dc", "0", "V"),
            ("KiSim.Amplitude", "ampl", "1", "V"),
            ("KiSim.Frequency", "f", "1000", "Hz"),
        ):
            text = _plain(given.get(key, default), unit)
            if text is None:
                return None
            fields[name] = text
        return fields

    def params(self, part):
        frequency = _number(part, "KiSim.Frequency", "Hz")
        if frequency <= 0:
            raise ModelError("KiSim.Frequency must be above zero")
        return {
            "offset": _number(part, "KiSim.Offset", "V", "0"),
            "amplitude": _number(part, "KiSim.Amplitude", "V"),
            "frequency": frequency,
        }

    def spice(self, name, nodes, params):
        plus, minus = nodes
        p = params
        sine = f"SIN({p['offset']:.12g} {p['amplitude']:.12g} {p['frequency']:.12g})"
        return [f"v{name} {plus} {minus} DC {p['offset']:.12g} {sine}"]

    def period(self, params):
        return 1 / params["frequency"]


class PulseSource(_Waveform):
    role = "vpulse"
    stock = frozenset({"Simulation_SPICE:VPULSE"})
    timed = True

    def stock_fields(self, value, sim_params_text, symbol=""):
        given = sim_params(sim_params_text)
        low = _plain(given.get("y1", "0"), "V")
        high = _plain(given.get("y2", "1"), "V")
        period = _plain(given.get("per", "1m"), "s")
        width = _plain(given.get("tw", ""), "s")
        if None in (low, high, period) or float(period) <= 0:
            return None
        duty = min(max(float(width) / float(period), 0.0), 1.0) if width else 0.5
        return {
            "KiSim.Role": self.role,
            "KiSim.Low": low,
            "KiSim.High": high,
            "KiSim.Frequency": f"{1 / float(period):.6g}",
            "KiSim.Duty": f"{duty:.6g}",
        }

    def params(self, part):
        frequency = _number(part, "KiSim.Frequency", "Hz")
        if frequency <= 0:
            raise ModelError("KiSim.Frequency must be above zero")
        duty = _number(part, "KiSim.Duty", "V", "0.5")
        if not 0 <= duty <= 1:
            raise ModelError("KiSim.Duty must be from 0 to 1")
        return {
            "low": _number(part, "KiSim.Low", "V", "0"),
            "high": _number(part, "KiSim.High", "V"),
            "frequency": frequency,
            "duty": duty,
        }

    def spice(self, name, nodes, params):
        plus, minus = nodes
        period = 1 / params["frequency"]
        edge = max(period * EDGE, SHORTEST_EDGE)
        width = max(params["duty"] * period - edge, 0.0)
        low, high = params["low"], params["high"]
        pulse = f"PULSE({low:.12g} {high:.12g} 0 {edge:.6g} {edge:.6g} {width:.12g} {period:.12g})"
        return [f"v{name} {plus} {minus} DC {low:.12g} {pulse}"]

    def period(self, params):
        # The edges set the step; ngspice also steps exactly onto each corner
        return 1 / params["frequency"]


KINDS = (SineSource(), PulseSource())
