"""KiSim's library of parts: one module per kind of part, grouped by category.

A part that differs only in numbers from one KiSim has, such as another MOSFET, is a new row in
its family's `variants` (see library/variant.py). To add a kind, such as a new sort of sensor:

1. Write a module in the right category, or a new category package such as library/sensors,
   with a subclass of Kind (see library/kind.py), or of a base such as Sensor, and a module-level KIND instance. A module with
   closely related kinds, such as NPN and PNP transistors, has a KINDS tuple instead.
2. List that module in _MODULES below.
3. Add its tests under tests/library, in the same category.

Nothing else in KiSim names specific kinds, so that is all it takes.

The same kind of module also works from a folder of the user's own: see library/user.py.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from kisim.library.displays import character, oled
from kisim.library.indicators import buzzer, lamp, led
from kisim.library.inputs import button, changeover, potentiometer, switch
from kisim.library.instruments import oscilloscope, probe
from kisim.library.interfaces import expander
from kisim.library.kind import Kind
from kisim.library.mcus import avr
from kisim.library.passives import capacitor, crystal, fuse, inductor, resistor
from kisim.library.semiconductors import bjt, diode, mosfet, zener
from kisim.library.sensors import (
    barometer,
    humidity,
    onewire_thermometer,
    photoresistor,
    temperature,
    thermistor,
    thermometer,
)  # fmt: skip
from kisim.library.sources import isource, vsource, waveform

_MODULES = (
    vsource, isource, waveform,
    resistor, capacitor, inductor, fuse, crystal,
    diode, zener, bjt, mosfet,
    led, lamp, buzzer,
    button, switch, changeover, potentiometer,
    temperature, thermistor, photoresistor, humidity,
    thermometer, onewire_thermometer, barometer,
    character, oled, expander,
    avr,
    probe, oscilloscope,
)  # fmt: skip

BUILT_IN: tuple[Kind, ...] = tuple(
    kind for module in _MODULES for kind in getattr(module, "KINDS", None) or (module.KIND,)
)
KINDS: dict[str, Kind] = {}
_BY_SYMBOL: dict[str, Kind] = {}
_OWN = re.compile(r"\w*KiSim(_\d+)?")
_COPY = re.compile(r"_\d+$")


def use(kinds: Iterable[Kind]) -> None:
    """Make these the kinds KiSim knows. Normally BUILT_IN; library/user.py adds the user's."""
    kinds = list(kinds)
    KINDS.clear()
    KINDS.update((kind.role, kind) for kind in kinds)
    _BY_SYMBOL.clear()
    _BY_SYMBOL.update((symbol, kind) for kind in kinds for symbol in kind.stock)


use(BUILT_IN)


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
