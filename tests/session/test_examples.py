"""The examples in examples/ do what their notes say, read through a headless KiCad 11.

These read them as KiSim does on Start, then simulate.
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


def test_the_ac_dc_supply_rectifies_regulates_and_blinks():
    """Switched on, the rectified rail charges, the zener regulates it and the two LEDs blink in
    turn. As the notes warn, the empty capacitor's surge at switch-on can blow the fuse, by
    chance; then it is replaced, as a user would."""
    circuit, parts = _circuit("03_ac_dc_led_blinker")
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


def test_the_filters_show_on_the_scope():
    circuit, parts = _circuit("04_rc_rl_filters_scope")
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


def test_the_dimmer_buzzer_and_fuse_respond_to_clicks():
    """Each part does what the sheet's notes say. Parts are found by what they are and what
    they connect to, not by reference, so re-annotating the sheet does not break this."""
    circuit, parts = _circuit("02_lamp_dimmer_buzzer_fuse")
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


@pytest.mark.parametrize("name", sorted(p.name for p in EXAMPLES.iterdir() if p.is_dir()))
def test_each_sheet_is_titled_dated_and_its_story_names_its_parts(name):
    """Renumbering a sheet must not leave its story pointing at the wrong parts."""
    with open_kicad(EXAMPLES / name / f"{name}.kicad_sch") as kicad:
        schematic = kicad.get_schematic()
        title = schematic.get_title_block()
        references = {symbol.reference for symbol in schematic.get_symbols()}
        texts = [t.value for t in schematic.get_items(types=[KiCadObjectType.KOT_SCH_TEXT])]
    heading, story = sorted(texts, key=len)
    assert heading == title.title and int(name[:2]) == int(heading.split(".")[0])
    assert title.date and title.revision
    named = set(re.findall(r"\b(?:BT|BZ|DS|LP|RV|SC|SW|TH|TP|VM|[CDFILQRUV])\d+\b", story))
    assert named and named <= references, f"not on the sheet: {named - references}"


def test_the_led_lights_while_pressed_and_dims_with_a_larger_resistor():
    circuit, parts = _circuit("01_led_push_button")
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
    resistor.params["ohms"] = 1000.0  # as the story suggests trying
    engine = Engine(circuit)
    _click(engine, button, engine.inputs()[button.uuid])
    assert 1e-3 < current() < lit / 2


@pytest.mark.chips
@pytest.mark.skipif(native.library() is None, reason="needs KiSim's compiled code")
def test_the_weather_station_shows_what_its_sensors_sense():
    """Each sensor has its place on the display, which changes with that sensor alone. The DHT11
    answers in bits, and at 3 degrees or less the last line warns of frost."""
    name = "05_arduino_weather_station"
    circuit, parts = _circuit(name)
    (board,), (screen,) = _kinds(parts, "avr"), _kinds(parts, "oledmodule")
    program, screen = board.params["program"], screen.params["screen"]
    program.load(EXAMPLES / name / board.params["firmware"])
    engine = TransientEngine(circuit, speed=math.inf, watch=["/DATA"])
    engine.capture.keep = 2.5
    told = b""

    def run(seconds):
        nonlocal told
        until, deadline = engine.time + seconds, time.monotonic() + 30
        while engine.time < until:
            assert time.monotonic() < deadline, "the simulation is too slow"
            time.sleep(0.005)
            engine.step()
            told += program.received()

    def lines():
        """The display's big numbers, the line of each small sensor, and the last line."""
        rows = screen.frame.rows
        return {
            "barometer": rows[0:18],
            "dht": rows[22:30],
            "tempsensor": rows[32:40],
            "thermistor": rows[42:50],
            "last": rows[53:64],
        }

    def type_in(role, value):
        (sensor,) = _kinds(parts, role)
        state = engine.inputs()[sensor.uuid]
        engine.set_input(sensor.uuid, sensor.kind.typed(str(value), state, sensor.params))

    engine.start()
    try:
        run(2.2)
        assert told.startswith(b"Ready.")
        shown = lines()
        assert all(any(rows) for rows in shown.values())
        for role, value, wait in (
            ("tempsensor", 40, 0.6),
            ("thermistor", 50, 0.6),
            ("dht", 31, 2.4),
            ("barometer", 3, 0.6),
        ):
            type_in(role, value)
            run(wait)
            before, shown = shown, lines()
            changed = {line for line in shown if shown[line] != before[line]}
            assert changed == {role} | ({"last"} if role == "barometer" else set())
            if role == "dht":
                assert _dht_bytes(engine.capture.record(0), "/DATA")[:3:2] == (50, 31)
        lit = sum(bin(row).count("1") for row in shown["last"])
        assert lit > 11 * 128 / 2  # the warning is dark on light
        run(2)
        assert told.splitlines()[1] == b"25.0 C" and told.splitlines()[-1] == b"3.0 C"
    finally:
        engine.stop()


def _dht_bytes(record, net):
    """The first four bytes of the last answer on a DHT11's wire, whose checksum must fit. Each bit
    is a high time: short for 0, long for 1."""
    high = [v > 2.5 for v in record.values[net]]
    edges = [(record.times[i], high[i]) for i in range(1, len(high)) if high[i] != high[i - 1]]
    pulses = [b[0] - a[0] for a, b in itertools.pairwise(edges) if a[1]]
    bits = "".join("1" if pulse > 50e-6 else "0" for pulse in pulses[-40:])
    found = tuple(int(bits[i : i + 8], 2) for i in range(0, 40, 8))
    assert len(bits) == 40 and found[4] == sum(found[:4]) & 255
    return found[:4]


@pytest.mark.chips
@pytest.mark.skipif(native.library() is None, reason="needs KiSim's compiled code")
def test_every_display_draws():
    circuit, parts = _circuit("06_display_test")
    for board in _kinds(parts, "avr"):
        folder = EXAMPLES / "06_display_test"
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
