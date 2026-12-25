"""How a light looks. Not a kind: a helper that lights share."""

from __future__ import annotations

from kisim.library.sketch import RGB, Circle

INK = (25, 20, 20)  # a part's own lines, over its light: dark, as light ones would wash it out
FAINTEST = 0.4  # how solid the light of a barely lit one is, so that it still shows its colour
# From the middle out: how far, and how much towards white. Little of it, as white looks pale
CORE = ((0.3, 0.6), (0.55, 0.25), (1.0, 0.0))
GLOW = ((1.15, 0.5), (1.3, 0.25))  # light on the sheet around it: how far, and how solid


def seen(glow: float | None) -> float:
    """How bright to draw a light that gives `glow` of its full light, both from 0 to 1. The eye
    tells dim lights apart far better than bright ones: a quarter of the light looks half as
    bright. In steps of a hundredth, so that a light is redrawn only when it looks different."""
    return round(min(max(glow or 0.0, 0.0), 1.0) ** 0.5, 2)


def shine(color: RGB, brightness: float, radius: float) -> list[Circle]:
    """A light at the part's middle, `radius` in body units.

    Where fills overlap, KiCad shows only the one drawn first, over the sheet's own colour: it
    does not mix them. So the innermost comes first, and only the glow outside is see-through at
    full brightness, or the sheet's dark would turn the colours to mud."""
    solid = 1 - (1 - FAINTEST) * (1 - brightness) ** 2  # its full colour long before full light
    rings = [(far, _paler(color, white * brightness), solid) for far, white in CORE]
    rings += [(far, color, alpha * brightness) for far, alpha in GLOW]
    return [
        Circle((0, 0), far * radius, fill=fill, alpha=round(alpha, 3), color=fill)
        for far, fill, alpha in rings
    ]


def _paler(color: RGB, white: float) -> RGB:
    return tuple(round(c + (255 - c) * white) for c in color)
