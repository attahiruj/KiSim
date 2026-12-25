"""Pictures of real parts, such as a display's module with what it shows, as plain data.
kicad.pictures draws them on the sheet beside the part's symbol, so parts never need KiCad's API.

Coordinates are in mm on the sheet, from the picture's top left corner, y downwards. Shapes are
listed as they are laid: the board first, and what lies on it after.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

from kisim.library.sketch import RGB


class Box(NamedTuple):
    x: float
    y: float
    width: float
    height: float
    fill: RGB
    corner: float = 0.0  # the radius of its corners


class Disc(NamedTuple):
    x: float
    y: float
    radius: float
    fill: RGB


@dataclass
class Picture:
    width: float
    height: float
    shapes: list[Box | Disc]


def blend(a: RGB, b: RGB, share: float) -> RGB:
    """`a` with this share of `b` in it, from 0 to 1."""
    return tuple(round(x + (y - x) * share) for x, y in zip(a, b))


def runs(rows: list[list[bool]]) -> list[tuple[int, int, int, int]]:
    """Few boxes (x, y, width, height) that cover the lit pixels of a screen without gaps."""
    found, open_runs = [], {}
    for y, row in enumerate([*rows, []]):
        now, x = {}, 0
        while x < len(row):
            if not row[x]:
                x += 1
                continue
            start = x
            while x < len(row) and row[x]:
                x += 1
            now[(start, x - start)] = open_runs.pop((start, x - start), y)
        found += [(x, top, wide, y - top) for (x, wide), top in open_runs.items()]
        open_runs = now
    return found
