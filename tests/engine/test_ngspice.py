"""Solving circuits with ngspice, with hand-written parts instead of KiCad."""

import pytest
from support.circuits import circuit_parts, part

from kisim.circuit import model
from kisim.engine import Engine, EngineError


@pytest.mark.parametrize(
    "r1, pressed, expected",
    [("330", True, 9.0e-3), ("330", False, None), ("1k", True, 3.05e-3), ("1k", False, None)],
)
def test_circuit_table(r1, pressed, expected):
    engine = Engine(model.build(circuit_parts(r1).values()))
    engine.set_input("uuid-SW1", pressed)
    engine.step()
    results = engine.read()
    for uuid in ("uuid-V1", "uuid-R1", "uuid-D1", "uuid-SW1"):
        if expected is None:
            assert abs(results[uuid]["i"]) < 1e-6
        else:
            assert results[uuid]["i"] == pytest.approx(expected, rel=0.05)


def test_button_can_be_toggled_repeatedly():
    engine = Engine(model.build(circuit_parts().values()))
    for pressed in (True, False, True):
        engine.set_input("uuid-SW1", pressed)
        engine.step()
        assert (engine.read()["uuid-D1"]["i"] > 1e-3) == pressed


def test_glow_depends_on_current_not_voltage():
    engine = Engine(model.build(circuit_parts().values()))
    engine.step()
    led = engine.read()["uuid-D1"]
    assert led["v"] > 1.0  # leakage still puts a voltage across the LED
    assert led["glow"] < 0.001


def test_unsolvable_circuit():
    parts = circuit_parts()
    parts["V2"] = part(
        "V2", "3 V", {"Role": "vsource", "V": "3"}, ("1", "", "VIN"), ("2", "", "GND")
    )
    with pytest.raises(EngineError, match="could not solve"):
        Engine(model.build(parts.values())).step()


def test_test_point_reads_its_net_against_ground():
    parts = circuit_parts()
    parts["TP1"] = part("TP1", "TestPoint", {"Role": "probe"}, ("1", "1", "A"))
    engine = Engine(model.build(parts.values()))
    engine.set_input("uuid-SW1", True)
    engine.step()
    results, voltages = engine.read(), engine.voltages()
    assert results["uuid-TP1"] == {"v": pytest.approx(voltages["A"])}
    assert voltages["A"] == pytest.approx(5 - 330 * 9.0e-3, abs=0.1)
    assert voltages["GND"] == 0.0


def test_differential_probe_reads_between_its_pins_and_ignores_its_output():
    parts = circuit_parts()
    parts["U1"] = part(
        "U1",
        "VOLTMETER_DIFF",
        {"Role": "probe"},
        ("1", "+", "VIN"),
        ("2", "-", "A"),
        ("3", "out", None),
    )
    engine = Engine(model.build(parts.values()))
    engine.set_input("uuid-SW1", True)
    engine.step()
    results = engine.read()
    assert results["uuid-U1"]["v"] == pytest.approx(results["uuid-R1"]["v"])
    # A probe draws nothing, so the LED current is the same as without it
    assert results["uuid-D1"]["i"] == pytest.approx(9.0e-3, rel=0.05)


def test_reset_puts_clicked_parts_back_as_they_start():
    engine = Engine(model.build(circuit_parts().values()))
    engine.set_input("uuid-SW1", True)
    engine.step()
    assert engine.read()["uuid-D1"]["i"] > 1e-3
    engine.reset()
    engine.step()
    assert engine.inputs()["uuid-SW1"] is False
    assert abs(engine.read()["uuid-D1"]["i"]) < 1e-6
