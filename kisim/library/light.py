"""How bright a light looks. Not a kind: a helper that lights share."""

from __future__ import annotations


def seen(glow: float | None) -> float:
    """How bright to draw a light that gives `glow` of its full light, both from 0 to 1. The eye
    tells dim lights apart far better than bright ones: a quarter of the light looks half as
    bright. In steps of a hundredth, so that a light is redrawn only when it looks different."""
    return round(min(max(glow or 0.0, 0.0), 1.0) ** 0.5, 2)
