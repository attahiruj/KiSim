import pytest

from kisim.circuit import convert, model
from kisim.circuit.schematic import Part, Pin


def _part(ref, symbol, value="", fields=None, sim_params="", pins=(), excluded=False):
    return Part(
        uuid=f"u-{ref}",
        reference=ref,
        value=value,
        fields=fields or {},
        pins=list(pins),
        excluded=excluded,
        symbol=symbol,
        sim_params=sim_params,
    )


def test_stock_parts_get_fields_and_one_gets_the_version():
    parts = [
        _part("D1", "Device:LED", "LED"),
        _part("D2", "Device:LED", "LED green"),
        _part("R1", "Device:R", "330"),
        _part("SW1", "Switch:SW_Push", "SW_Push"),
        _part("V1", "Simulation_SPICE:VDC", "VDC", sim_params="dc=9"),
        _part("#PWR01", "power:GND", "GND"),
    ]
    added = convert.missing_fields(parts)
    assert added["u-D1"]["KiSim.Color"] == "red" and added["u-D1"]["KiSim.Vf"] == "2.0"
    assert added["u-D2"]["KiSim.Color"] == "green" and added["u-D2"]["KiSim.Vf"] == "2.2"
    assert added["u-R1"] == {"KiSim.Role": "resistor"}
    assert added["u-SW1"]["KiSim.Role"] == "button"
    assert added["u-V1"]["KiSim.V"] == "9"
    assert "u-#PWR01" not in added
    assert sum("KiSim.Version" in fields for fields in added.values()) == 1


def test_existing_kisim_parts_and_unknown_or_excluded_parts_are_left_alone():
    parts = [
        _part("D1", "Device:LED", fields={"KiSim.Role": "led", "KiSim.Version": "1"}),
        _part("D2", "Device:LED", "LED"),
        _part("U1", "MCU:Whatever"),
        _part("J1", "Device:R", excluded=True),
    ]
    added = convert.missing_fields(parts)
    assert list(added) == ["u-D2"]
    assert "KiSim.Version" not in added["u-D2"]


def test_a_source_without_a_voltage_is_not_guessed():
    assert convert.missing_fields([_part("V1", "Simulation_SPICE:VDC", "VDC")]) == {}
    added = convert.missing_fields([_part("V1", "Simulation_SPICE:VDC", "5 V")])
    assert added["u-V1"]["KiSim.V"] == "5"


@pytest.mark.parametrize(
    ("value", "sim_params", "volts"),
    [
        ("9V", "", "9"), ("500mV", "", "0.5"), ("3V3", "", "3.3"), ("Li-ion 3.7 V", "", "3.7"),
        ("-12", "", "-12"), ("CR2032", "", None), ("CR2032 3V", "", "3"), ("VDC", "dc=-5", "-5"),
        ("VDC", "dc=500m", "0.5"),
    ],
)  # fmt: skip
def test_a_sources_volts_are_read_from_its_value(value, sim_params, volts):
    part = _part("V1", "Simulation_SPICE:VDC", value, sim_params=sim_params)
    assert convert.missing_fields([part]).get("u-V1", {}).get("KiSim.V") == volts


def test_two_stock_leds_in_series_simulate_after_conversion():
    gnd, a, b, c = "GND", "n1", "n2", "n3"
    parts = [
        _part("V1", "Simulation_SPICE:VDC", "5 V", pins=[Pin("1", "+", a), Pin("2", "-", gnd)]),
        _part("R1", "Device:R", "120", pins=[Pin("1", "", a), Pin("2", "", b)]),
        _part("D1", "Device:LED", "LED", pins=[Pin("1", "K", c), Pin("2", "A", b)]),
        _part("D2", "Device:LED", "LED", pins=[Pin("1", "K", gnd), Pin("2", "A", c)]),
    ]
    added = convert.missing_fields(parts)
    converted = [
        Part(**{**p.__dict__, "fields": {**p.fields, **added.get(p.uuid, {})}}) for p in parts
    ]
    circuit = model.build(converted)
    assert len(circuit.by_role("led")) == 2


def test_test_points_and_the_spice_voltmeter_become_probes():
    parts = [
        _part("V1", "Simulation_SPICE:VDC", "VDC", sim_params="dc=5"),
        _part("TP1", "Connector:TestPoint", "TestPoint"),
        _part("TP2", "Connector:TestPoint_Probe", "TestPoint_Probe"),
        _part("U1", "Simulation_SPICE:VOLTMETER_DIFF", "VOLTMETER_DIFF"),
        _part("J1", "Connector:Conn_01x02", "Conn"),
    ]
    added = convert.missing_fields(parts)
    for uuid in ("u-TP1", "u-TP2", "u-U1"):
        assert added[uuid] == {"KiSim.Role": "probe", "KiSim.Probe": "v"}
    assert "u-J1" not in added
