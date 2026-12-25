"""Shapes a library part draws itself with, as plain data. kicad.symbols turns them into KiCad
drawing items, so parts never need KiCad's API.

Coordinates are in body units: x runs between the two pins of Kind.frame, by default from the
minus pin to the plus pin, with the body centred on 0, and one unit is half the body length the
part declares (Kind.body_mm). y points towards the pin Kind.side names, if any. Otherwise it
points to the side where the part's details go: above the body on screen when the pins lie side
by side, or to its right when they lie one above the other.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Union

RGB = tuple[int, int, int]
Point = tuple[float, float]


@dataclass(frozen=True)
class Line:
    points: tuple[Point, ...]
    closed: bool = False
    fill: RGB | None = None  # None leaves it unfilled
    alpha: float = 1.0  # of the fill
    color: RGB | None = None  # of the stroke; None uses the theme's symbol colour


@dataclass(frozen=True)
class Circle:
    center: Point
    radius: float
    fill: RGB | None = None
    alpha: float = 1.0
    outline: bool = False  # a full-width outline rather than KiCad's thinnest
    color: RGB | None = None  # of the outline, as solid as the fill; None uses the theme's


Shape = Union[Line, Circle]  # as `|` between classes needs Python 3.10


def arrow(tail: Point, tip: Point, color: RGB | None = None) -> list[Line]:
    """A straight arrow with an open head, such as an LED's light rays."""
    dx, dy = tip[0] - tail[0], tip[1] - tail[1]
    length = math.hypot(dx, dy)
    head = []
    for turn in (0.5, -0.5):
        c, s = math.cos(math.pi - turn), math.sin(math.pi - turn)
        head.append(
            (
                tip[0] + 0.4 * (dx * c - dy * s) / length,
                tip[1] + 0.4 * (dx * s + dy * c) / length,
            )
        )
    return [Line((tail, tip), color=color), Line((head[0], tip, head[1]), color=color)]
