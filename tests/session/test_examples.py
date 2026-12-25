"""The examples in examples/ do what their notes say, read through a headless KiCad 11.

They are made by tools/make_examples.py. These read them as KiSim does on Start, then simulate.
"""

import dataclasses
import itertools
import math
import re
import time
from pathlib import Path

import pytest
from kipy.proto.common.types.enums_pb2 import KiCadObjectType
from support.kicad import needs_kicad, open_kicad

from kisim import native
from kisim.circuit import convert, model
from kisim.engine import Engine
from kisim.engine.transient import TransientEngine
from kisim.kicad import link
from kisim.library.displays import font
from kisim.scope import analysis, channels

pytestmark = needs_kicad

EXAMPLES = Path(__file__).parents[2] / "examples"


def _circuit(name: str):
    with open_kicad(EXAMPLES / name / f"{name}.kicad_sch") as kicad:
        snapshot = link.read(kicad.get_schematic())
    # As on Start: stock parts added or replaced by hand get KiSim's fields
    added = convert.missing_fields(snapshot.parts)
    parts = [
        dataclasses.replace(p, fields={**p.fields, **added[p.uuid]}) if p.uuid in added else p
        for p in snapshot.parts
    ]
    circuit = model.build(parts)
    return circuit, {c.reference: c for c in circuit.components}


def _one(parts, prefix):
    """The only part whose reference starts with `prefix`, however the sheet was annotated."""
    (found,) = [c for reference, c in parts.items() if reference.rstrip("0123456789") == prefix]
    return found


def _click(engine, component, state):
    state = component.kind.click(state)
    engine.set_input(component.uuid, state)
    return state


def test_ac_dc_blinker_rectifies_regulates_and_blinks():
    """Switched on, the rectified rail charges, the zener regulates it and the two LEDs blink in
    turn. As the notes warn, the empty capacitor's surge at switch-on can blow the fuse, by
    chance; then it is replaced, as a user would."""
    circuit, parts = _circuit("ac_dc_blinker")
    assert circuit.timed
    scope = _one(parts, "SC")
    found, left_out = channels.sources(scope, circuit)
    names = [s.name for s in found]
    assert names[:3] == ["TP1", "TP2", "TP3"] and names[3].startswith("VM") and left_out == 0
    fuse = _one(parts, "F")

    engine = TransientEngine(circuit, speed=5, watch=channels.watched(found))
    engine.start()
    try:
        switch = _one(parts, "SW")
        on = _click(engine, switch, switch.kind.initial_input(switch.params))  # the AC on
        for _ in range(5):
            time.sleep(0.3)
            engine.step()
            if not engine.inputs()[fuse.uuid]:
                break
            _click(engine, fuse, True)  # blown by the surge: replace it
        assert not engine.inputs()[fuse.uuid], "the fuse kept blowing at switch-on"
        started = engine.time
        leds = {c.params["color"]: c for c in parts.values() if c.kind.role == "led"}
        lit = {color: [] for color in ("red", "green")}
        rails = []
        end = time.monotonic() + 4  # 20 simulated seconds
        while time.monotonic() < end:
            time.sleep(0.1)
            engine.step()
            values, volts = engine.read(), engine.voltages()
            if engine.time > started + 2:  # once C1 has charged
                rails.append((volts["/DCP"], volts["/VREG"]))
                for color, seen in lit.items():
                    seen.append(values[leds[color].uuid]["i"] > 5e-3)
        assert rails, "no samples after C1 charged"
        # VREG sits near the zener's 9.1 V, but sags to about 7.9 V at the bottom of DCP's ripple
        # while an LED is lit: R1 (100 ohm) then passes less than the LED takes
        assert all(9 < dc < 11.5 and 7.5 < reg < 9.6 for dc, reg in rails), (
            f"rails out of range: {rails[:3]}..., fuse blown: {engine.inputs()[fuse.uuid]}"
        )
        for color, seen in lit.items():
            assert any(seen) and not all(seen), f"the {color} LED does not blink"
        assert any(a != b for a, b in zip(lit["red"], lit["green"]))  # in turn

        # The scope's differential probe sees the 12 V, 50 Hz AC
        record = engine.capture.record(engine.time - 0.2)
        ac = [a - b for a, b in zip(record.values["/AC1"], record.values["/AC2"])]
        measured = analysis.measure(record.times, ac)
        assert measured["freq"] == pytest.approx(50, rel=0.02)
        assert measured["max"] == pytest.approx(12, rel=0.05)

        assert engine.inputs()[fuse.uuid] is False, "the fuse blew once C1 had charged"

        # The switch turns the AC off: the rail falls and the blinking stops
        _click(engine, switch, on)
        time.sleep(2)
        engine.step()
        assert engine.voltages()["/VREG"] < 3
    finally:
        engine.stop()


def test_scope_bench_shows_its_four_inputs():
    circuit, parts = _circuit("scope_bench")
    found, _ = channels.sources(parts["SC1"], circuit)
    assert [s.name for s in found] == ["A", "B", "C", "D"]
    engine = TransientEngine(circuit, watch=channels.watched(found))
    engine.start()
    try:
        time.sleep(0.4)
        engine.step()
        record = engine.capture.record(engine.time - 0.01)
        by_name = {s.name: analysis.measure(record.times, record.values[s.plus]) for s in found}
        assert by_name["A"]["freq"] == pytest.approx(1000, rel=0.02)
        assert by_name["A"]["pp"] == pytest.approx(5, rel=0.02)
        assert 4.5 < by_name["B"]["pp"] < 5  # the RC filter (0.1 ms) rounds its edges
        assert by_name["C"]["max"] > 4 and by_name["C"]["min"] < -4  # the inductor kicks back
        assert by_name["D"]["freq"] == pytest.approx(3000, rel=0.02)
        assert by_name["D"]["pp"] == pytest.approx(2, rel=0.1)  # half of the 2 V sine
    finally:
        engine.stop()


def _kinds(parts, role):
    """The parts of a role, such as "led", in order of reference."""
    return [c for _, c in sorted(parts.items()) if c.kind.role == role]


def test_dc_parts_respond_to_clicks():
    """Each part does what the sheet's notes say. Parts are found by what they are and what
    they connect to, not by reference, so re-annotating the sheet does not break this."""
    circuit, parts = _circuit("dc_parts")
    assert not circuit.timed
    engine = Engine(circuit)
    state = dict(engine.inputs())
    (power,) = _kinds(parts, "switch")
    (fuse,) = _kinds(parts, "fuse")
    (lamp,) = _kinds(parts, "lamp")
    (pot,) = _kinds(parts, "potentiometer")
    (changeover,) = _kinds(parts, "changeover")
    (buzzer,) = _kinds(parts, "buzzer")
    leds = {led.params["color"]: led for led in _kinds(parts, "led")}
    red, green = leds["red"], leds["green"]
    # Of the two push buttons, one feeds the buzzer and the other overloads the battery
    (buzz,) = [b for b in _kinds(parts, "button") if buzzer.nets[0] in b.nets]
    (overload,) = [b for b in _kinds(parts, "button") if b is not buzz]

    def solve():
        engine.step()
        state.update(engine.inputs())
        return engine.read(), engine.voltages()

    def click(component):
        state[component.uuid] = _click(engine, component, state[component.uuid])

    def lit(led, values):
        return values[led.uuid]["i"] > 1e-3

    values, volts = solve()
    assert volts["/RAIL"] == pytest.approx(0, abs=0.01)  # the power switch starts open
    click(power)
    values, volts = solve()
    assert volts["/RAIL"] == pytest.approx(9, abs=0.1)
    assert volts["/ZEN"] == pytest.approx(5.1, abs=0.2)  # the zener holds it
    assert volts["/ISRC"] == pytest.approx(2.2, rel=0.02)  # 1 mA through 2.2 kohm
    brightness = [abs(values[lamp.uuid]["i"])]  # the pot starts halfway: the MOSFET is off
    for _ in range(5):
        click(pot)
        values, _ = solve()
        brightness.append(abs(values[lamp.uuid]["i"]))
    assert brightness[0] < 1e-3 and brightness[-1] > 0.05
    assert brightness == sorted(brightness)  # brighter at each click

    before = lit(red, values), lit(green, values)
    assert before[0] != before[1]  # one LED or the other
    click(changeover)
    values, _ = solve()
    assert (lit(red, values), lit(green, values)) == (before[1], before[0])

    click(buzz)
    values, _ = solve()
    assert values[buzzer.uuid]["on"] == 1.0

    click(overload)
    values, volts = solve()
    assert state[fuse.uuid] is True  # blown
    assert volts["/RAIL"] < 0.5
    click(overload)
    click(fuse)  # replaced
    values, volts = solve()
    assert volts["/RAIL"] == pytest.approx(9, abs=0.1)


@pytest.mark.chips
def test_sensors_answer_what_they_sense():
    """Darkness lights the LED, the LM35 and thermistor follow their temperature, and the DHT11
    sends its reading when the button asks for it."""
    circuit, parts = _circuit("sensors")
    found, _ = channels.sources(_one(parts, "SC"), circuit)
    (ldr,), (lm35,), (thermistor,), (dht,) = (
        _kinds(parts, role) for role in ("photoresistor", "tempsensor", "thermistor", "dht")
    )
    (led,), (button,) = _kinds(parts, "led"), _kinds(parts, "button")
    (divider,) = _kinds(parts, "probe")
    engine = TransientEngine(circuit, speed=math.inf, watch=channels.watched(found), max_step=2e-5)
    engine.capture.keep = 0.02

    def run(seconds):
        until, deadline = engine.time + seconds, time.monotonic() + 20
        while engine.time < until:
            assert time.monotonic() < deadline, "the simulation is too slow"
            time.sleep(0.005)
            engine.step()

    def type_in(sensor, value):
        kind, state = sensor.kind, engine.inputs()[sensor.uuid]
        engine.set_input(sensor.uuid, kind.typed(str(value), state, sensor.params))

    engine.start()
    try:
        run(0.01)
        volts = engine.voltages()
        assert engine.read()[led.uuid]["i"] < 1e-4  # daylight
        assert volts["/LM35"] == pytest.approx(0.25, abs=0.002)
        assert volts[divider.nets[0]] == pytest.approx(2.5, abs=0.01)
        type_in(ldr, 10)
        type_in(lm35, 40)
        type_in(thermistor, 50)
        run(0.01)
        volts = engine.voltages()
        assert engine.read()[led.uuid]["i"] > 1e-3
        assert volts["/LM35"] == pytest.approx(0.40, abs=0.002)
        assert volts[divider.nets[0]] < 1.6

        type_in(dht, 31)
        pressed = _click(engine, button, engine.inputs()[button.uuid])
        run(0.025)
        released = engine.time
        _click(engine, button, pressed)
        run(0.008)
        record = engine.capture.record(released)
        data = record.values["/DATA"]
        edges = [
            (record.times[i], data[i] > 2.5)
            for i in range(1, len(data))
            if (data[i] > 2.5) != (data[i - 1] > 2.5)
        ]
        # Each bit is a high time: short for 0, long for 1. The first is the sensor's hello, or
        # what was left of the button's release
        highs = [b[0] - a[0] for a, b in itertools.pairwise(edges) if a[1]][-40:]
        assert len(highs) == 40
        bits = "".join("1" if high > 50e-6 else "0" for high in highs)
        humidity, _, celsius, _, checksum = (int(bits[i : i + 8], 2) for i in range(0, 40, 8))
        assert (humidity, celsius) == (50, 31)
        assert checksum == (humidity + celsius) & 255
    finally:
        engine.stop()


@pytest.mark.parametrize("name", sorted(p.name for p in EXAMPLES.iterdir() if p.is_dir()))
def test_each_sheet_is_titled_dated_and_its_notes_name_its_parts(name):
    """Renumbering a sheet must not leave its notes pointing at the wrong parts."""
    with open_kicad(EXAMPLES / name / f"{name}.kicad_sch") as kicad:
        schematic = kicad.get_schematic()
        title = schematic.get_title_block()
        references = {symbol.reference for symbol in schematic.get_symbols()}
        texts = [
            t.value
            for t in schematic.get_items(types=[KiCadObjectType.KOT_SCH_TEXT])
            if t.value.startswith("KiSim example: ")
        ]
    assert title.title and title.date and title.revision
    (notes,) = texts
    named = set(re.findall(r"\b(?:BT|BZ|LP|RV|SC|SW|TH|TP|VM|[CDFILQRUV])\d+\b", notes))
    assert named and named <= references, f"not on the sheet: {named - references}"


def test_led_button_lights_while_pressed_and_dims_with_a_larger_resistor():
    circuit, parts = _circuit("led_button")
    (button,), (led,), (resistor,) = (
        _kinds(parts, "button"), _kinds(parts, "led"), _kinds(parts, "resistor")
    )  # fmt: skip
    engine = Engine(circuit)

    def current():
        engine.step()
        return engine.read()[led.uuid]["i"]

    assert current() < 1e-6
    state = _click(engine, button, engine.inputs()[button.uuid])
    lit = current()
    assert lit > 5e-3
    _click(engine, button, state)
    assert current() < 1e-6
    resistor.params["ohms"] = 1000.0  # as the notes suggest trying
    engine = Engine(circuit)
    _click(engine, button, engine.inputs()[button.uuid])
    assert 1e-3 < current() < lit / 2


@pytest.mark.chips
@pytest.mark.skipif(native.library() is None, reason="needs KiSim's compiled code")
def test_the_weather_station_tells_what_its_sensor_senses_and_warns_of_frost():
    circuit, parts = _circuit("arduino_weather")
    (board,), (sensor,), (led,) = (_kinds(parts, r) for r in ("avr", "barometer", "led"))
    found, _ = channels.sources(_one(parts, "SC"), circuit)
    assert [s.name for s in found] == ["TP1", "TP2"]
    program = board.params["program"]
    program.load(EXAMPLES / "arduino_weather" / "weather" / "weather.ino.hex")
    engine = TransientEngine(circuit, speed=math.inf, watch=channels.watched(found))

    def told(lines):
        text, deadline = b"", time.monotonic() + 20
        while text.count(b"\n") < lines:
            assert time.monotonic() < deadline, f"too slow; it sent {text}"
            time.sleep(0.005)
            engine.step()
            text += program.received()
        return text.decode().splitlines()

    engine.start()
    try:
        assert told(2) == ["Weather station ready.", "25.0 C  1013 hPa  50 %"]
        assert engine.read()[led.uuid]["i"] < 1e-4
        state = engine.inputs()[sensor.uuid]
        engine.set_input(sensor.uuid, sensor.kind.typed("-7.5", state, sensor.params))
        assert told(3)[-1] == "-7.5 C  1013 hPa  50 %  frost!"
        assert engine.read()[led.uuid]["i"] > 1e-3
    finally:
        engine.stop()


@pytest.mark.chips
@pytest.mark.skipif(native.library() is None, reason="needs KiSim's compiled code")
def test_the_lcd_shows_the_temperature_unless_its_contrast_is_wrong():
    circuit, parts = _circuit("arduino_lcd")
    (board,), (lcd,) = (_kinds(parts, r) for r in ("avr", "characterlcd"))
    (sensor,), (contrast,) = (_kinds(parts, r) for r in ("tempsensor", "potentiometer"))
    board.params["program"].load(EXAMPLES / "arduino_lcd" / "thermometer" / "thermometer.ino.hex")
    codes = {font.shape(code): chr(code) for code in (*range(0x20, 0x7F), 0xDF)}
    engine = TransientEngine(circuit, speed=math.inf)
    screen = lcd.params["screen"]

    def shows(done):
        deadline = time.monotonic() + 20
        while screen.frame is None or not done(screen.frame):
            assert time.monotonic() < deadline, f"too slow; it shows {screen.frame}"
            time.sleep(0.005)
            engine.step()

    def text(frame):
        return "".join(codes.get(dots, "?") for dots in frame.cells)

    engine.start()
    try:
        # The bar has a column for each degree
        shows(lambda f: re.match(r"\? 2[45]\.\d\xdfC +\?{5} ", text(f)) and f.light > 0.9)
        engine.set_input(sensor.uuid, sensor.kind.typed("61", engine.inputs()[sensor.uuid],
                                                        sensor.params))  # fmt: skip
        shows(lambda f: re.match(r"\? 6[01]\.\d", text(f)))
        engine.set_input(contrast.uuid, (0.9, 0.1))
        shows(lambda f: f.contrast == 0)
    finally:
        engine.stop()


@pytest.mark.chips
@pytest.mark.skipif(native.library() is None, reason="needs KiSim's compiled code")
def test_the_oled_draws_what_the_potentiometer_gives():
    circuit, parts = _circuit("arduino_oled")
    (board,), (oled,), (pot,) = (_kinds(parts, r) for r in ("avr", "oledmodule", "potentiometer"))
    board.params["program"].load(EXAMPLES / "arduino_oled" / "gauge" / "gauge.ino.hex")
    engine = TransientEngine(circuit, speed=math.inf)
    screen = oled.params["screen"]

    def bar_reaches(columns):
        """How far the bar is filled, on its middle line, from column 78 on."""
        deadline = time.monotonic() + 20
        while True:
            assert time.monotonic() < deadline, "too slow"
            time.sleep(0.005)
            engine.step()
            if screen.frame is not None and screen.frame.rows:
                line = f"{screen.frame.rows[7]:0128b}"[78:126]
                if abs(len(line) - len(line.lstrip("1")) - columns) <= 1:
                    return

    engine.start()
    try:
        bar_reaches(24)
        engine.set_input(pot.uuid, (0.75, 0.1))
        bar_reaches(36)
    finally:
        engine.stop()


@pytest.mark.chips
def test_every_display_draws_in_the_stress_test():
    circuit, parts = _circuit("display_stress")
    for board in _kinds(parts, "avr"):
        folder = EXAMPLES / "display_stress"
        board.params["program"].load(folder / board.params["firmware"])
    screens = [parts[f"DS{n}"].params["screen"] for n in range(1, 9)]
    seen = [set() for _ in screens]
    engine = TransientEngine(circuit, speed=math.inf)
    engine.start()
    try:
        deadline = time.monotonic() + 30
        while min(map(len, seen)) < 4:  # different pictures, so each keeps being drawn
            assert time.monotonic() < deadline, f"too slow: {[len(s) for s in seen]}"
            time.sleep(0.005)
            engine.step()
            for frames, screen in zip(seen, screens):
                frame = screen.frame
                if frame is not None and any(
                    frame.cells if hasattr(frame, "cells") else frame.rows
                ):
                    frames.add(frame)
    finally:
        engine.stop()
    last = [screen.frame for screen in screens]
    assert [len(last[i].cells) for i in (0, 1, 2, 3, 5)] == [32, 32, 80, 32, 80]
    # U3 was told by its pin 2 that it has the small one
    assert [len(last[i].rows) for i in (4, 6, 7)] == [64, 32, 64]
