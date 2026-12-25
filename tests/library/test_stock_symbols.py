"""Every stock symbol a kind adopts exists in KiCad's own libraries, with the pins it needs.

Reads the .kicad_sym files of an installed KiCad. Set KICAD_SYMBOL_DIR if they are not in a
usual place; skipped without them.
"""

from __future__ import annotations

import itertools
import os
import re
from pathlib import Path

import pytest

from kisim import library

_PLACES = [
    os.environ.get("KICAD_SYMBOL_DIR", ""),
    "/usr/share/kicad/symbols",
    "/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols",
    "C:/Program Files/KiCad/11.0/share/kicad/symbols",
]
OWN_SYMBOLS = Path(__file__).parents[2] / "resources" / "symbols"  # KiSim's own library
SYMBOLS = next((Path(p) for p in _PLACES if p and Path(p, "Device.kicad_sym").exists()), None)
pytestmark = pytest.mark.skipif(SYMBOLS is None, reason="needs KiCad's symbol libraries")

_cache: dict[str, dict[str, tuple[str | None, list[tuple[str, str]]]]] = {}


def _library(name: str):
    if name not in _cache:
        folder = OWN_SYMBOLS if name == "KiSim" else SYMBOLS
        text = (folder / f"{name}.kicad_sym").read_text()
        starts = [m.start() for m in re.finditer(r'\n\t\(symbol "', text)] + [len(text)]
        symbols = {}
        for a, b in itertools.pairwise(starts):
            chunk = text[a:b]
            symbol = re.match(r'\n\t\(symbol "([^"]+)"', chunk).group(1)
            extends = re.search(r'\(extends "([^"]+)"\)', chunk)
            pins = re.findall(
                r'\(pin \w+ \w+.*?\(name "([^"]*)".*?\(number "([^"]*)"', chunk, re.DOTALL
            )
            symbols[symbol] = (extends and extends.group(1), pins)
        _cache[name] = symbols
    return _cache[name]


def _pins(full_name: str) -> list[tuple[str, str]] | None:
    """(name, number) of each pin of a symbol such as "Device:R", or None if it is missing."""
    nickname, entry = full_name.split(":")
    symbols = _library(nickname)
    if entry not in symbols:
        return None
    extends, pins = symbols[entry]
    while not pins and extends:
        extends, pins = symbols[extends]
    return pins


CASES = [(kind, symbol) for kind in library.KINDS.values() for symbol in sorted(kind.stock)]


@pytest.mark.parametrize("kind, symbol", CASES, ids=[s for _, s in CASES])
def test_stock_symbol_exists_and_its_pins_match(kind, symbol):
    pins = _pins(symbol)
    assert pins is not None, f"{symbol} is not in KiCad's libraries"
    if kind.role == "probe":
        return  # a probe takes one pin, or pins named + and -
    matched = []
    for wanted in kind.pins_for(symbol):
        found = [p for p in pins if p[0] in wanted] or [p for p in pins if p[1] in wanted]
        assert found, f"{symbol} has no pin {' or '.join(wanted)}"
        matched.append(found[0])
    assert len(set(matched)) == len(matched), f"{symbol}: two of {kind.role}'s pins are one pin"
    if kind.body_mm > 0:
        assert len(pins) == len(kind.pins), f"{symbol} cannot take {kind.role}'s drawing"
