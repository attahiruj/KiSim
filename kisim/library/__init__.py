"""KiSim's library of parts: one module per kind of part, grouped by category.

To add a kind, such as a sensor:

1. Write a module in the right category, or a new category package such as library/sensors,
   with a Kind subclass (see library/kind.py) and a module-level KIND instance. A module with
   closely related kinds, such as NPN and PNP transistors, has a KINDS tuple instead.
2. List that module in _MODULES below.
3. Add its tests under tests/library, in the same category.

Nothing else in KiSim names specific kinds, so that is all it takes.
"""

from __future__ import annotations

import re

from kisim.library.indicators import buzzer, lamp, led
from kisim.library.inputs import button, changeover, potentiometer, switch
from kisim.library.instruments import oscilloscope, probe
from kisim.library.kind import Kind
from kisim.library.passives import capacitor, fuse, inductor, resistor
from kisim.library.semiconductors import bjt, diode, mosfet, zener
from kisim.library.sources import isource, vsource, waveform

_MODULES = (
    vsource, isource, waveform,
    resistor, capacitor, inductor, fuse,
    diode, zener, bjt, mosfet,
    led, lamp, buzzer,
    button, switch, changeover, potentiometer,
    probe, oscilloscope,
)  # fmt: skip

KINDS: dict[str, Kind] = {
    kind.role: kind
    for module in _MODULES
    for kind in getattr(module, "KINDS", None) or (module.KIND,)
}
_BY_SYMBOL = {symbol: kind for kind in KINDS.values() for symbol in kind.stock}
_OWN = re.compile(r"\w*KiSim(_\d+)?")
_COPY = re.compile(r"_\d+$")


def kind(role: str) -> Kind | None:
    """The kind with this KiSim.Role, or None."""
    return KINDS.get(role)


def stock_symbol(symbol: str) -> str:
    """The stock library symbol a schematic's symbol stands for, such as "Device:LED".

    KiCad's API names a symbol that differs from its library's copy after its own copy in the
    schematic, such as ":LED_1" (it changes when a part is edited, or updated through the API),
    so that is matched by name, when the stock symbols with that name are one kind of part. And KiSim's own library may
    be in KiCad under another name: KiCad's Plugin and Content Manager adds it with a prefix, as
    PCM_KiSim, and a second copy gets a number, as KiSim_1.
    """
    if symbol in _BY_SYMBOL:
        return symbol
    nickname, _, name = symbol.partition(":")
    if _OWN.fullmatch(nickname) and f"KiSim:{name}" in _BY_SYMBOL:
        return f"KiSim:{name}"
    if not nickname:
        entry = _COPY.sub("", name)
        matches = sorted(
            (stock for stock in _BY_SYMBOL if stock.partition(":")[2] == entry),
            key=lambda stock: not stock.startswith("Device:"),
        )
        # Several libraries may have it, such as Device:D and Simulation_SPICE:D: fine when they
        # are the same kind of part
        if matches and len({_BY_SYMBOL[stock].role for stock in matches}) == 1:
            return matches[0]
    return symbol


def by_symbol(symbol: str) -> Kind | None:
    """The kind that adopts this stock library symbol, such as "Device:LED", or None. See
    stock_symbol() for the other names KiCad may give it."""
    return _BY_SYMBOL.get(stock_symbol(symbol))
