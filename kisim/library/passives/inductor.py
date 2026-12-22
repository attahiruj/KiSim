"""An inductor or ferrite bead. Its Value is the inductance, such as 10uH. In DC steady states
an inductor is a short circuit, so the Value only has to be readable when the circuit runs over
time, with a scope or a time-varying source. Ferrite beads, whose Value is an impedance such as
600R@100MHz, are taken as 1 uH then."""

from __future__ import annotations

from kisim.circuit.units import parse_value
from kisim.library.kind import Kind

DEFAULT_HENRIES = 1e-6


class Inductor(Kind):
    role = "inductor"
    pins = (("1",), ("2",))
    stock = frozenset(
        {f"Device:L{style}" for style in ("", "_Small", "_45deg", "_Trim")}
        | {f"Device:L_{core}{style}" for core in ("Ferrite", "Iron") for style in ("", "_Small")}
        | {"Device:FerriteBead", "Device:FerriteBead_Small"}
    )

    def params(self, part):
        try:
            henries = parse_value(part.value, "H")
        except ValueError:
            henries = 0.0
        if henries > 0:
            return {"henries": henries, "read": True}
        from kisim import library  # here, as the library loads this module

        bead = library.stock_symbol(part.symbol).startswith("Device:FerriteBead")
        return {"henries": DEFAULT_HENRIES, "read": bead, "value": part.value}

    def timed_problem(self, params):
        if params.get("read", True):
            return None
        return (
            f"cannot read '{params['value']}' as an inductance, such as 10uH. Over time,"
            " with a scope or a time-varying source, the value matters"
        )

    def spice(self, name, nodes, params):
        plus, minus = nodes
        return [f"l{name} {plus} {minus} {params['henries']:.12g}"]


KIND = Inductor()
