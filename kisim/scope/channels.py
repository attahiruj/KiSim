"""Which signals a scope shows, one per channel.

A scope with any of its inputs wired shows those inputs, A to D, each against ground. A scope
with none wired shows the probes placed on the schematic instead (parts whose kind is
`traceable`, such as test points): one channel each, named after the probe, in the order of
their references, up to MAX_CHANNELS. A probe with + and - pins is shown as the voltage between
them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from kisim.circuit.model import Circuit, Component

MAX_CHANNELS = 8


@dataclass(frozen=True)
class Source:
    name: str  # the channel's name: "A" to "D", or a probe's reference, such as "TP1"
    plus: str  # the net measured
    minus: str = ""  # the net it is measured against; "" for ground

    @property
    def nets(self) -> tuple[str, ...]:
        return (self.plus, self.minus) if self.minus else (self.plus,)

    def describe(self) -> str:
        """Such as "net OUT" or "OUT \u2212 IN"."""
        return f"{self.plus} \u2212 {self.minus}" if self.minus else f"net {self.plus}"


def sources(scope: Component, circuit: Circuit) -> tuple[list[Source], int]:
    """The scope's channels, and how many probes did not fit in them."""
    if scope.nets:
        names = scope.params.get("channels", ())
        return [Source(name, net) for name, net in zip(names, scope.nets)], 0
    probes = sorted(
        (c for c in circuit.components if c.kind.traceable), key=lambda c: _natural(c.reference)
    )
    found = []
    for probe in probes[:MAX_CHANNELS]:
        plus, minus = (probe.nets + ("",))[:2]
        found.append(Source(probe.reference, plus, "" if minus == circuit.ground else minus))
    return found, max(len(probes) - MAX_CHANNELS, 0)


def watched(found: list[Source]) -> list[str]:
    """Every net the channels need recorded, once each."""
    nets: list[str] = []
    for source in found:
        nets += [net for net in source.nets if net not in nets]
    return nets


def _natural(reference: str) -> list:
    """TP2 before TP10."""
    return [int(part) if part.isdigit() else part for part in re.split(r"(\d+)", reference)]
