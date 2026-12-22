"""Each kind of part solved in a small circuit, with hand-written parts instead of KiCad."""

import pytest
from support.circuits import part

from kisim.circuit import model
from kisim.engine import Engine


def source(volts, plus="VIN", reference="V1"):
    fields = {"Role": "vsource", "V": str(volts), "Version": "1"}
    return part(reference, f"{volts} V", fields, ("1", "+", plus), ("2", "-", "GND"))


def two_pin(reference, role, value, a, b, names=("", ""), **fields):
    return part(reference, value, {"Role": role, **fields}, ("1", names[0], a), ("2", names[1], b))


def resistor(reference, ohms, a, b):
    return two_pin(reference, "resistor", str(ohms), a, b)


def solve(*parts, clicks=()):
    engine = Engine(model.build(parts))
    engine.step()
    for uuid in clicks:
        state = engine.inputs()[uuid]
        component = next(c for c in model.build(parts).components if c.uuid == uuid)
        engine.set_input(uuid, component.kind.click(state))
        engine.step()
    return engine


def test_capacitor_is_open_and_inductor_is_short_at_dc():
    results = solve(
        source(5),
        resistor("R1", 1000, "VIN", "A"),
        two_pin("C1", "capacitor", "100nF", "A", "GND"),
        resistor("R2", 1000, "VIN", "B"),
        two_pin("L1", "inductor", "L", "B", "GND"),  # an unread value is fine at DC
    ).read()
    assert abs(results["uuid-C1"]["i"]) < 1e-9
    assert results["uuid-C1"]["v"] == pytest.approx(5, abs=1e-3)
    assert results["uuid-L1"]["i"] == pytest.approx(5e-3, rel=1e-3)
    assert abs(results["uuid-L1"]["v"]) < 1e-6


@pytest.mark.parametrize("vf", [0.7, 0.3])
def test_diode_drops_its_forward_voltage_at_10_ma(vf):
    results = solve(
        source(10 + vf),
        resistor("R1", 1000, "VIN", "A"),
        two_pin("D1", "diode", "D", "GND", "A", names=("K", "A"), Vf=str(vf)),
    ).read()
    assert results["uuid-D1"]["v"] == pytest.approx(vf, abs=0.01)
    assert results["uuid-D1"]["i"] == pytest.approx(10e-3, rel=0.01)


def test_diode_blocks_in_reverse():
    results = solve(
        source(5),
        resistor("R1", 1000, "VIN", "A"),
        two_pin("D1", "diode", "D", "A", "GND", names=("K", "A"), Vf="0.7"),
    ).read()
    assert abs(results["uuid-D1"]["i"]) < 1e-6


def test_zener_regulates_with_positive_current():
    results = solve(
        source(12),
        resistor("R1", 1000, "VIN", "A"),
        two_pin("D1", "zener", "5V1", "A", "GND", names=("K", "A"), Vz="5.1"),
    ).read()
    assert results["uuid-D1"]["v"] == pytest.approx(5.1, abs=0.1)
    assert results["uuid-D1"]["i"] == pytest.approx(6.9e-3, rel=0.03)


def test_current_source_pushes_its_current_out_of_pin_2():
    results = solve(
        two_pin("I1", "isource", "1mA", "GND", "A", I="1m", Version="1"),
        resistor("R1", 1000, "A", "GND"),
    ).read()
    assert results["uuid-I1"] == {"i": pytest.approx(1e-3), "v": pytest.approx(1.0)}
    assert results["uuid-R1"]["i"] == pytest.approx(1e-3)


def test_switch_closes_on_click():
    parts = (source(5), resistor("R1", 1000, "VIN", "A"), two_pin("SW1", "switch", "", "A", "GND"))
    assert abs(solve(*parts).read()["uuid-R1"]["i"]) < 1e-6
    closed = solve(*parts, clicks=["uuid-SW1"])
    assert closed.read()["uuid-R1"]["i"] == pytest.approx(5e-3, rel=1e-3)
    assert closed.inputs()["uuid-SW1"] is True


def test_changeover_moves_the_current_from_a_to_c():
    sw = part(
        "SW1", "SW_SPDT", {"Role": "changeover"},
        ("1", "A", "OUTA"), ("2", "B", "VIN"), ("3", "C", "OUTC"),
    )  # fmt: skip
    parts = (
        source(5),
        sw,
        resistor("R1", 1000, "OUTA", "GND"),
        resistor("R2", 1000, "OUTC", "GND"),
    )
    for clicks, through in (((), "R1"), (["uuid-SW1"], "R2")):
        results = solve(*parts, clicks=clicks).read()
        other = "R2" if through == "R1" else "R1"
        assert results[f"uuid-{through}"]["i"] == pytest.approx(5e-3, rel=1e-3)
        assert abs(results[f"uuid-{other}"]["i"]) < 1e-6
        assert results["uuid-SW1"]["v"] == pytest.approx(5)


def test_potentiometer_wiper_moves_a_tenth_per_click_and_turns_back():
    pot = part(
        "RV1", "10k", {"Role": "potentiometer"},
        ("1", "1", "VIN"), ("2", "2", "W"), ("3", "3", "GND"),
    )  # fmt: skip
    parts = (source(10), pot)
    engine = solve(*parts)
    assert engine.read()["uuid-RV1"]["v"] == pytest.approx(5)
    assert engine.read()["uuid-RV1"]["i"] == pytest.approx(1e-3)
    seen = []
    for _ in range(8):
        engine = solve(*parts, clicks=["uuid-RV1"] * (len(seen) + 1))
        seen.append(round(engine.read()["uuid-RV1"]["v"], 3))
    assert seen == [6, 7, 8, 9, 10, 9, 8, 7]


def test_fuse_blows_above_its_rating_and_is_replaced_by_a_click():
    parts = (
        source(5),
        resistor("R1", 10, "VIN", "A"),
        two_pin("F1", "fuse", "100mA", "A", "GND"),
    )
    engine = solve(*parts)
    assert engine.inputs()["uuid-F1"] is True  # 500 mA blew it
    assert abs(engine.read()["uuid-F1"]["i"]) < 1e-6

    safe = (source(5), resistor("R1", 10, "VIN", "A"), two_pin("F1", "fuse", "1A", "A", "GND"))
    engine = solve(*safe)
    assert engine.inputs()["uuid-F1"] is False
    assert engine.read()["uuid-F1"]["i"] == pytest.approx(0.5, rel=1e-3)
    engine = solve(*safe, clicks=["uuid-F1"])  # blown by hand
    assert engine.inputs()["uuid-F1"] is True


def test_lamp_glows_fully_at_its_rating_and_buzzer_sounds():
    results = solve(
        source(5),
        two_pin("LA1", "lamp", "Lamp", "VIN", "GND", names=("-", "+"), V="5", I="0.1"),
        two_pin("BZ1", "buzzer", "Buzzer", "VIN", "GND", names=("+", "-"), V="5", I="30m"),
    ).read()
    # Pin 1 of a lamp is named -, so current from + to - is negative here, and still glows
    assert results["uuid-LA1"]["glow"] == pytest.approx(1.0)
    assert abs(results["uuid-LA1"]["i"]) == pytest.approx(0.1)
    assert results["uuid-BZ1"]["on"] == 1.0
    assert results["uuid-BZ1"]["i"] == pytest.approx(0.03)


def bjt(reference, role, c, b, e):
    return part(
        reference, role, {"Role": role, "Beta": "100"}, ("1", "C", c), ("2", "B", b), ("3", "E", e)
    )


@pytest.mark.parametrize("role", ["npn", "pnp"])
def test_bipolar_transistor_amplifies_its_base_current(role):
    if role == "npn":
        parts = (
            source(5),
            resistor("RB", 470e3, "VIN", "B"),
            resistor("RC", 1000, "VIN", "C"),
            bjt("Q1", role, "C", "B", "GND"),
        )
    else:
        parts = (
            source(5),
            resistor("RB", 470e3, "B", "GND"),
            resistor("RC", 1000, "C", "GND"),
            bjt("Q1", role, "C", "B", "VIN"),
        )
    q = solve(*parts).read()["uuid-Q1"]
    assert q["ib"] == pytest.approx(4.3 / 470e3, rel=0.05)
    assert q["i"] == pytest.approx(100 * q["ib"], rel=0.1)
    assert q["v"] > 1.0  # active, not saturated


def fet(reference, role, d, g, s, vth="2"):
    return part(
        reference, role, {"Role": role, "Vth": vth}, ("1", "D", d), ("2", "G", g), ("3", "S", s)
    )


@pytest.mark.parametrize("role", ["nmos", "pmos"])
def test_mosfet_switches_with_its_gate(role):
    gate_on, gate_off = ("VIN", "GND") if role == "nmos" else ("GND", "VIN")
    for gate, on in ((gate_on, True), (gate_off, False)):
        if role == "nmos":
            parts = (source(5), resistor("RD", 1000, "VIN", "D"), fet("Q1", role, "D", gate, "GND"))
        else:
            parts = (source(5), resistor("RD", 1000, "D", "GND"), fet("Q1", role, "D", gate, "VIN"))
        q = solve(*parts).read()["uuid-Q1"]
        if on:
            assert q["i"] == pytest.approx(5e-3, rel=0.02) and 0 <= q["v"] < 0.1
        else:
            assert abs(q["i"]) < 1e-6
