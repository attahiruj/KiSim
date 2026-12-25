"""What every display shares: a Screen, which its model writes and KiSim draws from."""

from __future__ import annotations

from typing import Any

from kisim.circuit.errors import ModelError
from kisim.library.chip import Chip
from kisim.library.displays import font
from kisim.library.picture import Box, Disc, Picture, runs
from kisim.library.sketch import RGB

MODULE_PULL_UP = 4.7e3  # ohms, from each I2C line to the supply, on most modules
BOARD, HOLE, PAD = (0, 84, 48), (28, 32, 34), (214, 182, 92)
COLOR_FIELD = "KiSim.Color"


class Screen:
    """What a display shows now. Its model runs in another thread than the drawing, so `frame` is
    only ever replaced whole, by something that is never changed and can be compared."""

    def __init__(self):
        self.frame: Any = None  # None while it has no power


class Display(Chip):
    """Its params() must include those of wired(), and "screen", a Screen."""

    pictured = True

    def look(self, values, params):
        return params["screen"].frame


def color(part, default: str, known) -> str:
    """The KiSim.Color field, one of `known`."""
    name = part.fields.get(COLOR_FIELD, "").strip().lower() or default
    if name not in known:
        raise ModelError(f"{COLOR_FIELD} can be: {', '.join(known)}, not '{name}'")
    return name


def board(
    width: float, height: float, pads: int, left: float, fill: RGB = BOARD, top: float = 1.8,
    hole: float = 1.5, inset: float = 2.5,
) -> list[Box | Disc]:  # fmt: skip
    """A circuit board with a hole in each corner, and a row of pads 2.54 mm apart along the top,
    the first `left` from the edge."""
    found: list[Box | Disc] = [Box(0, 0, width, height, fill, 1.0)]
    for x in (inset, width - inset):
        for y in (inset, height - inset):
            found += [Disc(x, y, hole + 0.5, PAD), Disc(x, y, hole, HOLE)]
    for i in range(pads):
        found += [Disc(left + 2.54 * i, top, 0.9, PAD), Disc(left + 2.54 * i, top, 0.45, HOLE)]
    return found


def text(words: str, x: float, y: float, dot: float, fill: RGB) -> list[Box]:
    """Small print on a board, of dots this big: 6 to a letter across, and 7 high."""
    found = []
    for i, letter in enumerate(words):
        rows = [[bool(row >> (4 - k) & 1) for k in range(5)] for row in font.shape(ord(letter))]
        left = x + 6 * i * dot
        found += [
            Box(left + a * dot, y + b * dot, c * dot, d * dot, fill) for a, b, c, d in runs(rows)
        ]
    return found


def scaled(width: float, height: float, shapes: list[Box | Disc], scale: float) -> Picture:
    """A picture of something this big in life, on the sheet at this scale."""
    found = []
    for shape in shapes:
        if isinstance(shape, Box):
            x, y, wide, high, fill, corner = shape
            found.append(
                Box(x * scale, y * scale, wide * scale, high * scale, fill, corner * scale)
            )
        else:
            x, y, radius, fill = shape
            found.append(Disc(x * scale, y * scale, radius * scale, fill))
    return Picture(width * scale, height * scale, found)
