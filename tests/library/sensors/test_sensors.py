"""Analog sensors solved with ngspice, against their datasheets' figures."""

import pytest
from support.circuits import part

from kisim import library
from kisim.circuit import convert, model
from kisim.circuit.errors import ModelError
from kisim.engine import Engine
from kisim.library.sensor import Quantity
from kisim.library.sensors import photoresistor, temperature, thermistor
from kisim.library.variant import Variant


def _source(volts):
    fields = {"Role": "vsource", "V": str(volts), "Version": "1"}
    return part("V1", "", fields, ("1", "+", "VIN"), ("2", "-", "GND"))


def _load(ohms, a, b):
    return part("R1", str(ohms), {"Role": "resistor"}, ("1", "", a), ("2", "", b))


def _temperature(name, volts, celsius):
    fields = {"Role": "tempsensor", "Part": name, "Temperature": str(celsius)}
    pins = (("1", "+V_{S}", "VIN"), ("2", "V_{OUT}", "OUT"), ("3", "GND", "GND"))
    parts = [_source(volts), part("U1", name, fields, *pins), _load(100e3, "OUT", "GND")]
    engine = Engine(model.build(parts))
    engine.step()
    return engine


@pytest.mark.parametrize(
    ("name", "supply", "celsius", "expected"),
    [
        ("LM35", 5, 25, 0.250),
        ("LM35", 12, 150, 1.500),
        ("TMP36", 3.3, 25, 0.750),
        ("TMP36", 3.3, -40, 0.100),
        ("TMP36", 5, 125, 1.750),
        ("MCP9700", 5, 0, 0.500),
        ("MCP9700", 5, 150, 2.000),
        ("LM35", 4, 25, 0.250),  # its lowest supply
        ("LM35", 3, 25, 0.0),  # too little supply
        ("TMP36", 0, 25, 0.0),
    ],
)
def test_temperature_sensors_give_their_datasheets_voltage(name, supply, celsius, expected):
    values = _temperature(name, supply, celsius).read()["uuid-U1"]
    assert values["v"] == pytest.approx(expected, abs=2e-3)


def test_the_lowest_supply_is_enough_and_the_sensor_draws_its_current():
    values = _temperature("MCP9700", 2.3, 150).read()["uuid-U1"]
    assert values["v"] == pytest.approx(2.0, abs=2e-3)
    assert values["i"] == pytest.approx(6e-6, rel=0.02)


def test_the_output_stops_short_of_the_supply():
    row = Variant("steep", **{**temperature.KIND.by_name("TMP36").data, "slope": 0.05})
    library.use([*library.BUILT_IN, temperature.KIND.with_variants([row])])
    try:
        values = _temperature("steep", 5, 125).read()["uuid-U1"]  # 6.75 V wanted
    finally:
        library.use(library.BUILT_IN)
    assert values["v"] == pytest.approx(4.9, abs=2e-3)


def test_changing_the_temperature_during_a_run_moves_the_output():
    engine = _temperature("TMP36", 5, 25)
    kind = temperature.KIND
    params = next(c for c in engine._components if c.uuid == "uuid-U1").params
    state = kind.adjust(engine.inputs()["uuid-U1"], 5, params)
    assert kind.setting(state, params) == "30 \u00b0C"
    engine.set_input("uuid-U1", state)
    engine.step()
    assert engine.read()["uuid-U1"]["v"] == pytest.approx(0.8, abs=2e-3)


def _divider(sensor):
    """The sensor's resistance, from a divider with 10k above it."""
    engine = Engine(model.build([_source(5), _load(10e3, "VIN", "A"), sensor]))
    engine.step()
    values = engine.read()["uuid-S1"]
    return values["v"] / values["i"]


@pytest.mark.parametrize(
    ("celsius", "ohms"),
    [(25, 10e3), (0, 33620.6), (50, 3587.0), (100, 697.2)],  # 10k exp(3950 (1/T - 1/298.15))
)
def test_a_thermistor_follows_its_beta(celsius, ohms):
    fields = {"Role": "thermistor", "Beta": "3950", "Temperature": str(celsius)}
    sensor = part("S1", "10k", fields, ("1", "", "A"), ("2", "", "GND"))
    assert _divider(sensor) == pytest.approx(ohms, rel=2e-3)


@pytest.mark.parametrize(
    ("name", "lux", "ohms"),
    [
        ("GL5528", 10, 15e3),
        ("GL5528", 100, 15e3 / 10**0.6),
        ("GL5528", 0, 1e6),
        ("GL5516", 1000, 750),
    ],
)
def test_a_photoresistor_falls_with_light(name, lux, ohms):
    fields = {"Role": "photoresistor", "Part": name, "Light": str(lux)}
    sensor = part("S1", name, fields, ("1", "", "A"), ("2", "", "GND"))
    assert _divider(sensor) == pytest.approx(ohms, rel=2e-3)


def test_light_steps_over_decades_and_reaches_darkness():
    light = photoresistor.KIND.quantities[0]
    assert light.moved(100, 1) == 200
    assert light.moved(300, 1) == 500
    assert light.moved(300, -1) == 200
    assert light.moved(10, -4) == 0
    assert light.moved(0, 1) == 1
    assert light.moved(100e3, 1) == 100e3


def test_quantities_read_what_they_show_and_refuse_the_impossible():
    quantity = Quantity("temperature", "\u00b0C", 25.0, -40.0, 125.0)
    assert quantity.field == "KiSim.Temperature"
    assert quantity.read(quantity.text(21.5)) == 21.5
    assert quantity.read(" -10 ") == -10
    for text in ("126", "nan", "inf"):
        with pytest.raises(ValueError, match="from -40 \u00b0C to 125 \u00b0C"):
            quantity.read(text)
    with pytest.raises(ValueError, match="Try 25 \u00b0C"):
        quantity.read("hot")


def test_a_bad_field_says_what_to_fix():
    fields = {"Role": "tempsensor", "Part": "TMP36", "Temperature": "300"}
    with pytest.raises(ModelError, match="KiSim.Temperature: It must be from"):
        temperature.KIND.params(part("U1", "", fields))
    fields = {"Role": "tempsensor", "Part": "LM99"}
    with pytest.raises(ModelError, match="LM99.*can be: LM35, TMP36"):
        temperature.KIND.params(part("U1", "", fields))
    fields = {"Role": "thermistor", "Beta": "3950"}
    with pytest.raises(ModelError, match="such as 10k"):
        thermistor.KIND.params(part("RT1", "Thermistor_NTC", fields))


def test_start_fills_in_a_stock_sensors_fields():
    from dataclasses import replace

    def fields(symbol, value):
        placed = replace(part("U1", value, {}, ("1", "", "A")), symbol=symbol)
        return convert.missing_fields([placed])["uuid-U1"]

    assert fields("Sensor_Temperature:LM35-LP", "LM35-LP")["KiSim.Part"] == "LM35"
    assert fields("Sensor_Temperature:MCP9700Ax-ETT", "")["KiSim.Part"] == "MCP9700"
    assert fields("Device:R_Photo", "R_Photo")["KiSim.Part"] == "GL5528"
    assert fields("Device:R_Photo", "GL5516")["KiSim.Part"] == "GL5516"
    assert fields("Device:Thermistor_NTC", "10k")["KiSim.Beta"] == "3950"
    assert library.kind("tempsensor") is temperature.KIND
