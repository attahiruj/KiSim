"""A capacitor. Its Value is the capacitance, such as 100nF. In DC steady states a capacitor is
an open circuit, so the Value only has to be readable when the circuit runs over time, with a
scope or a time-varying source."""

from __future__ import annotations

from kisim.circuit.units import parse_value
from kisim.library.kind import Kind

LEAK_OHMS = 1e12  # keeps a net that only a capacitor touches from floating
DEFAULT_FARADS = 1e-6

_STYLES = ("", "_Small", "_US", "_Small_US")


class Capacitor(Kind):
    role = "capacitor"
    pins = (("1",), ("2",))
    stock = frozenset(
        {f"Device:C{style}" for style in _STYLES}
        | {f"Device:C_Polarized{style}" for style in _STYLES}
    )

    def params(self, part):
        try:
            farads = parse_value(part.value, "F")
        except ValueError:
            farads = 0.0
        if farads > 0:
            return {"farads": farads, "read": True}
        return {"farads": DEFAULT_FARADS, "read": False, "value": part.value}

    def timed_problem(self, params):
        if params.get("read", True):
            return None
        return (
            f"cannot read '{params['value']}' as a capacitance, such as 100nF. Over time,"
            " with a scope or a time-varying source, the value matters"
        )

    def spice(self, name, nodes, params):
        plus, minus = nodes
        return [
            f"c{name} {plus} {minus} {params['farads']:.12g}",
            f"rleak{name} {plus} {minus} {LEAK_OHMS:g}",
        ]


KIND = Capacitor()
