"""The oscilloscope and the sine and pulse sources: reading fields and stock symbols."""

import pytest
from support.circuits import part

from kisim.circuit import convert, model
from kisim.circuit.schematic import Part, Pin
from kisim.library.instruments.oscilloscope import KIND as SCOPE
from kisim.library.sources.waveform import KINDS

SINE, PULSE = KINDS


def test_sine_fields_come_from_kicads_sim_params():
    fields = SINE.stock_fields("VSIN", "dc=2.5 ampl=500m f=2k ac=1")
    assert fields == {
        "KiSim.Role": "vsine", "KiSim.Offset": "2.5", "KiSim.Amplitude": "0.5",
        "KiSim.Frequency": "2000",
    }  # fmt: skip
    assert SINE.stock_fields("VSIN", "")["KiSim.Frequency"] == "1000"  # KiCad's defaults


def test_pulse_fields_come_from_kicads_sim_params():
    fields = PULSE.stock_fields("VPULSE", "y1=0 y2=5 td=0 tr=1u tf=1u tw=250u per=1m")
    assert fields["KiSim.Low"] == "0" and fields["KiSim.High"] == "5"
    assert fields["KiSim.Frequency"] == "1000" and fields["KiSim.Duty"] == "0.25"


def test_sources_netlist_and_period():
    sine = part(
        "V1",
        "",
        {"Role": "vsine", "Amplitude": "1", "Frequency": "1k"},
        ("1", "+", "A"),
        ("2", "-", "GND"),
    )
    params = SINE.params(sine)
    assert SINE.period(params) == pytest.approx(1e-3)
    assert "SIN(0 1 1000)" in SINE.spice("0", ("a", "b"), params)[0]
    pulse = part(
        "V2",
        "",
        {"Role": "vpulse", "High": "5", "Frequency": "1k", "Duty": "0.5"},
        ("1", "+", "A"),
        ("2", "-", "GND"),
    )
    line = PULSE.spice("0", ("a", "b"), PULSE.params(pulse))[0]
    assert line.startswith("v0 a b DC 0 PULSE(0 5 0 1e-06 1e-06 ")
    bad = part(
        "V3",
        "",
        {"Role": "vpulse", "High": "5", "Frequency": "1k", "Duty": "2"},
        ("1", "+", "A"),
        ("2", "-", "GND"),
    )
    with pytest.raises(model.ModelError, match="KiSim.Duty must be from 0 to 1"):
        PULSE.params(bad)


def test_scope_takes_its_connected_inputs_only():
    sc = part(
        "SC1",
        "Osc",
        {"Role": "scope"},
        ("1", "A", "X"),
        ("2", "B", None),
        ("3", "C", "Y"),
        ("4", "D", None),
    )
    assert SCOPE.nets(sc) == ("X", "Y")
    assert SCOPE.params(sc) == {"channels": ("A", "C")}
    empty = part("SC2", "Osc", {"Role": "scope"}, ("1", "A", None))
    assert SCOPE.nets(empty) == () and SCOPE.params(empty) == {"channels": ()}


def test_stock_scope_and_sources_convert():
    parts = [
        Part("u1", "V1", "VSIN", {}, [Pin("1", "+", "IN"), Pin("2", "-", "GND")], symbol="Simulation_SPICE:VSIN", sim_params="dc=0 ampl=1 f=1k"),
        Part("u2", "SC1", "Oscilloscope", {}, [Pin("1", "A", "IN")], symbol="KiSim:Oscilloscope"),
    ]  # fmt: skip
    added = convert.missing_fields(parts)
    assert added["u1"]["KiSim.Role"] == "vsine" and added["u2"]["KiSim.Role"] == "scope"


def test_unreadable_capacitor_is_fine_at_dc_but_not_over_time():
    def circuit(*extra):
        return [
            part("V1", "5", {"Role": "vsource", "V": "5", "Version": "1"}, ("1", "+", "IN"), ("2", "-", "GND")),
            part("R1", "1k", {"Role": "resistor"}, ("1", "", "IN"), ("2", "", "OUT")),
            part("C1", "C", {"Role": "capacitor"}, ("1", "", "OUT"), ("2", "", "GND")),
            *extra,
        ]  # fmt: skip

    model.build(circuit())
    with pytest.raises(model.ModelError, match="C1: cannot read 'C' as a capacitance"):
        model.build(circuit(part("SC1", "Osc", {"Role": "scope"}, ("1", "A", "OUT"))))


def _probe_circuit(*extra):
    return [
        part("V1", "5", {"Role": "vsource", "V": "5", "Version": "1"}, ("1", "+", "IN"), ("2", "-", "GND")),
        part("R1", "1k", {"Role": "resistor"}, ("1", "", "IN"), ("2", "", "OUT")),
        part("R2", "1k", {"Role": "resistor"}, ("1", "", "OUT"), ("2", "", "GND")),
        *extra,
    ]  # fmt: skip


def test_a_scope_with_nothing_wired_needs_probes():
    free = part("SC1", "Osc", {"Role": "scope"}, ("1", "A", None))
    with pytest.raises(
        model.ModelError, match="SC1: connect at least one of its inputs, or place probes"
    ):
        model.build(_probe_circuit(free))
    model.build(_probe_circuit(free, part("TP1", "TP", {"Role": "probe"}, ("1", "1", "OUT"))))


def test_a_free_scope_shows_each_probe_and_a_wired_one_only_its_inputs():
    from kisim.scope.channels import MAX_CHANNELS, sources, watched

    probes = [part(f"TP{i}", "TP", {"Role": "probe"}, ("1", "1", "OUT")) for i in (10, 2, 1)]
    diff = part("VM1", "V", {"Role": "probe"}, ("1", "+", "IN"), ("2", "-", "OUT"))
    free = part("SC1", "Osc", {"Role": "scope"}, ("1", "A", None))
    circuit = model.build(_probe_circuit(free, diff, *probes))
    scope = circuit.by_role("scope")[0]
    found, left_out = sources(scope, circuit)
    assert [s.name for s in found] == ["TP1", "TP2", "TP10", "VM1"]  # by reference, naturally
    assert (found[0].plus, found[0].minus) == ("OUT", "")  # against ground
    assert (found[3].plus, found[3].minus) == ("IN", "OUT")
    assert left_out == 0 and watched(found) == ["OUT", "IN"]

    wired = part("SC2", "Osc", {"Role": "scope"}, ("1", "A", None), ("2", "B", "IN"))
    circuit = model.build(_probe_circuit(wired, *probes))
    assert [(s.name, s.plus) for s in sources(circuit.by_role("scope")[0], circuit)[0]] == [
        ("B", "IN")
    ]

    many = [part(f"TP{i}", "TP", {"Role": "probe"}, ("1", "1", "OUT")) for i in range(1, 20)]
    circuit = model.build(_probe_circuit(free, *many))
    found, left_out = sources(circuit.by_role("scope")[0], circuit)
    assert len(found) == MAX_CHANNELS and left_out == 19 - MAX_CHANNELS
