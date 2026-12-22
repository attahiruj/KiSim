"""Building a circuit from parts, with hand-written parts instead of KiCad."""

from dataclasses import replace

import pytest
from support.circuits import circuit_parts, part, without_field

from kisim.circuit import model


@pytest.mark.parametrize(
    "reference, field",
    [("V1", "Role"), ("V1", "V"), ("D1", "Vf"), ("D1", "Color"), ("SW1", "Mode")],
)
def test_missing_field(reference, field):
    parts = circuit_parts()
    parts[reference] = without_field(parts[reference], field)
    with pytest.raises(model.ModelError, match=f"{reference}: missing field KiSim.{field}"):
        model.build(parts.values())


def test_unknown_role():
    parts = circuit_parts()
    parts["R1"] = part("R1", "330", {"Role": "flux"}, ("1", "", "VIN"), ("2", "", "A"))
    with pytest.raises(model.ModelError, match="R1: unknown KiSim.Role 'flux'"):
        model.build(parts.values())


def test_missing_ground():
    parts = {
        ref: replace(p, pins=[replace(q, net="N1" if q.net == "GND" else q.net) for q in p.pins])
        for ref, p in circuit_parts().items()
    }
    with pytest.raises(model.ModelError, match="No ground"):
        model.build(parts.values())


def test_version():
    parts = circuit_parts()
    with pytest.raises(model.ModelError, match="No KiSim parts"):
        model.build([])
    with pytest.raises(model.ModelError, match="KiSim.Version=1"):
        model.build([without_field(parts["V1"], "Version"), parts["R1"]])
    parts["V1"].fields["KiSim.Version"] = "2"
    with pytest.raises(model.ModelError, match="the schematic has 2"):
        model.build(parts.values())


def test_excluded_part_is_ignored():
    parts = circuit_parts()
    parts["J1"] = part("J1", "Conn", {}, ("1", "", "VIN"))
    with pytest.raises(model.ModelError, match="J1: missing field KiSim.Role"):
        model.build(parts.values())
    parts["J1"] = replace(parts["J1"], excluded=True)
    model.build(parts.values())


def test_probe_field_on_a_part():
    parts = circuit_parts()
    parts["R1"].fields["KiSim.Probe"] = "I"
    circuit = model.build(parts.values())
    assert {c.reference: c.probe for c in circuit.components if c.probe} == {"R1": "i"}


@pytest.mark.parametrize(
    "reference, probe, message",
    [
        ("R1", "x", "KiSim.Probe must be v, i or vi"),
        ("R1", "vv", "KiSim.Probe must be v, i or vi"),
        ("TP1", "i", "a probe draws no current"),
    ],
)
def test_bad_probe_field(reference, probe, message):
    parts = circuit_parts()
    parts["TP1"] = part("TP1", "TestPoint", {"Role": "probe"}, ("1", "1", "A"))
    parts[reference].fields["KiSim.Probe"] = probe
    with pytest.raises(model.ModelError, match=f"{reference}: {message}"):
        model.build(parts.values())


def test_probe_on_a_net_nothing_else_uses():
    parts = circuit_parts()
    parts["TP1"] = part("TP1", "TestPoint", {"Role": "probe"}, ("1", "1", "LONELY"))
    with pytest.raises(model.ModelError, match="TP1: not on a net KiSim simulates"):
        model.build(parts.values())
