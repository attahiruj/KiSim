"""Turn KiSim.* fields and nets into a circuit. Knows nothing about KiCad's API.

What each role means comes from kisim.library; this module only checks and assembles.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from kisim import library
from kisim.circuit.errors import ModelError
from kisim.circuit.units import READINGS
from kisim.library.kind import Kind

FORMAT_VERSION = "1"
GROUND_NETS = ("GND", "0")

__all__ = ["Circuit", "Component", "ModelError", "build"]


@dataclass(frozen=True)
class Component:
    uuid: str
    reference: str
    role: str
    nets: tuple[str, ...]  # net name of each pin, in the order of its kind's pins
    params: dict[str, Any] = field(default_factory=dict)  # from the kind's params()
    probe: str = ""  # what to show next to the part: "", "v", "i", "vi" or "iv"

    @property
    def kind(self) -> Kind:
        return library.kind(self.role)


@dataclass(frozen=True)
class Circuit:
    components: list[Component]
    ground: str
    # Whether it runs over time (see Kind.timed) rather than as DC steady states
    timed: bool = False

    def by_role(self, role: str) -> list[Component]:
        return [component for component in self.components if component.role == role]


def build(parts) -> Circuit:
    """Build a circuit from the parts read by link.read(). Reports every problem at once."""
    parts = [part for part in parts if not part.reference.startswith("#") and not part.excluded]
    problems = _check_version(parts)
    components = []

    for part in parts:
        try:
            components.append(_component(part))
        except ModelError as error:
            problems.append(f"{part.reference}: {error}")

    uuids = [part.uuid for part in parts]
    for part in parts:
        if uuids.count(part.uuid) > 1:
            problems.append(f"{part.reference}: sheets used more than once are not supported")

    # Instruments take no part in the circuit, so only the other parts' nets can be measured
    nets = {net for component in components if component.kind.in_circuit for net in component.nets}
    ground = next((net for net in GROUND_NETS if net in nets), None)
    if components and ground is None:
        problems.append("No ground: connect a GND power symbol to the circuit")
    components = [
        replace(component, nets=tuple(net or ground for net in component.nets))
        for component in components
    ]
    for component in components:
        if not component.kind.in_circuit and not set(component.nets) <= nets:
            problems.append(f"{component.reference}: not on a net KiSim simulates")

    traceable = any(component.kind.traceable for component in components)
    for component in components:
        if component.kind.captures and not component.nets and not traceable:
            problems.append(
                f"{component.reference}: connect at least one of its inputs, or place probes"
                " (such as test points) for it to show"
            )

    timed = any(component.kind.timed for component in components)
    if timed:
        for component in components:
            problem = component.kind.timed_problem(component.params)
            if problem:
                problems.append(f"{component.reference}: {problem}")

    if problems:
        raise ModelError("\n".join(problems))
    return Circuit(components, ground, timed)


def _check_version(parts) -> list[str]:
    if not any("KiSim.Role" in part.fields for part in parts):
        return ["No KiSim parts: add a KiSim.Role field to each symbol you want to simulate"]
    versions = {part.fields["KiSim.Version"] for part in parts if "KiSim.Version" in part.fields}
    if not versions:
        return [f"No format version: add the field KiSim.Version={FORMAT_VERSION} to one symbol"]
    if versions != {FORMAT_VERSION}:
        found = ", ".join(sorted(versions))
        return [f"This KiSim reads KiSim.Version={FORMAT_VERSION}, but the schematic has {found}"]
    return []


def _component(part) -> Component:
    role = part.fields.get("KiSim.Role")
    if not role:
        raise ModelError("missing field KiSim.Role (or tick 'Exclude from simulation')")
    kind = library.kind(role)
    if kind is None:
        known = ", ".join(library.KINDS)
        raise ModelError(f"unknown KiSim.Role '{role}' (known roles: {known})")
    return Component(
        part.uuid, part.reference, role, kind.nets(part), kind.params(part), _probe(part, kind)
    )


def _probe(part, kind: Kind) -> str:
    """What KiSim.Probe asks the part to show beside itself."""
    text = part.fields.get("KiSim.Probe", kind.default_probe).strip().lower()
    if text in ("", "none"):
        return ""
    if not set(text) <= set(READINGS) or len(set(text)) != len(text):
        raise ModelError(f"KiSim.Probe must be v, i or vi, not '{text}'")
    if "i" in text and not kind.measures_current:
        raise ModelError(
            f"a {kind.role} draws no current. To see a current, set KiSim.Probe=i on the part"
            " it flows through"
        )
    return text
