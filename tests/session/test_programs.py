"""Choosing an Arduino's program during a run, on the real schematic of the example, through a
headless KiCad 11."""

import shutil
import time
from pathlib import Path

import pytest
from support.kicad import needs_kicad, open_kicad

from kisim import native
from kisim.kicad import link
from kisim.mcu.firmware import FirmwareError
from kisim.session.app import App, _modified_time

EXAMPLE = Path(__file__).parents[2] / "examples" / "05_arduino_weather_station"
CHECK = Path(__file__).parents[1] / "support" / "firmware" / "check.hex"
FIELD = "KiSim.Firmware"
pytestmark = [
    needs_kicad,
    pytest.mark.chips,
    pytest.mark.skipif(native.library() is None, reason="needs KiSim's compiled code"),
]


@pytest.fixture
def project(tmp_path):
    """A copy of the example. Yields its schematic, in a headless KiCad."""
    folder = tmp_path / "weather"
    ignore = shutil.ignore_patterns("*.lck", "*.kisim.json", "*.kicad_prl")
    shutil.copytree(EXAMPLE, folder, ignore=ignore)
    with open_kicad(folder / "05_arduino_weather_station.kicad_sch") as kicad:
        yield kicad.get_schematic()


def board(schematic):
    return next(p for p in link.read(schematic).parts if p.reference == "U1")


def test_the_field_names_the_program_and_a_choice_is_kept_at_stop(project):
    app = App(project)
    uuid = board(project).uuid
    program = app._components[uuid].params["program"]
    assert program.path.name == "weather.ino.hex" and program.image and not program.error
    assert app._programs.notice() == ""

    folder = app._file.parent
    inside = shutil.copy(CHECK, folder / "check.hex")
    bad = folder / "bad.hex"
    bad.write_text("not a program")
    app._view.start(app._parts)
    app._saved_at = _modified_time(app._file)  # as run() does
    try:
        with pytest.raises(FirmwareError):
            app._programs.choose(uuid, bad)
        assert app._programs.to_keep() == {}
        app._programs.choose(uuid, inside)
        assert program.path == inside
    finally:
        app._view.stop()
    assert board(project).fields[FIELD] == "code/weather/weather.ino.hex"
    app._finish()
    assert board(project).fields[FIELD] == "check.hex"  # so that the project can be moved
    assert project.is_document_modified()  # as one change, for the user to save or undo
    assert app._programs.to_keep() == {}
    assert app._programs.find("${KIPRJMOD}/check.hex") == inside
    assert app._programs.write(CHECK) == str(CHECK)  # outside the project: where it is


def test_a_save_during_the_run_keeps_the_choice(project):
    app = App(project)
    uuid = board(project).uuid
    app._view.start(app._parts)
    app._saved_at = 0
    try:
        app._programs.choose(uuid, CHECK)
        project.save()
        app._clean_saved_file()
    finally:
        app._view.stop()
    text = app._file.read_text()
    assert str(CHECK) in text and not project.is_document_modified()


def test_no_program_and_a_missing_one_are_told(project):
    uuid = board(project).uuid
    link.set_fields(project, {uuid: {FIELD: "gone.hex"}}, "test")
    app = App(project)
    assert app._programs.notice() == "U1: cannot use gone.hex. Click it to see why"
    link.set_fields(project, {uuid: {FIELD: ""}}, "test")
    app = App(project)
    assert app._programs.notice() == "U1 has no program: click it to choose one"
    app._solve()  # the rest runs


def test_the_lamp_dims_with_the_light_and_its_button_works(project):
    app = App(project)
    parts = {c.reference: c for c in app._circuit.components}
    program = parts["U1"].params["program"]
    engine = app._engine
    engine.set_speed(1.0)

    def run(seconds):
        until, deadline = engine.time + seconds, time.monotonic() + 30
        while engine.time < until:
            assert time.monotonic() < deadline, "too slow"
            time.sleep(0.02)
            engine.step()

    def lamp():
        """How bright the LED is drawn, the mean over the last PWM periods."""
        run(0.7)  # its glow takes a moment to fade
        return engine.read()[parts["D1"].uuid]["glow"]

    engine.start()
    try:
        run(1.8)  # it waits for the DHT11 to wake up
        assert program.received().startswith(b"Ready.")
        photo, button = parts["R2"], parts["SW1"]
        state = engine.inputs().get(photo.uuid, app._inputs[photo.uuid])
        seen = [lamp()]
        for lux in ("20", "5"):
            state = photo.kind.typed(lux, state, photo.params)
            engine.set_input(photo.uuid, state)
            seen.append(lamp())
        assert seen[0] < 0.01 < seen[1] < seen[2] and seen[2] > 0.1, seen  # not flickering

        up = button.kind.initial_input(button.params)
        down = button.kind.click(up)
        for state, expected in ((down, 0), (up, 0), (down, seen[2])):
            engine.set_input(button.uuid, state)
            assert lamp() == pytest.approx(expected, rel=0.05, abs=0.01)
        run(1.5)  # sending the display a new picture is slower for a moment
        assert engine.rate() is None or engine.rate() > 0.7  # real time, but for a busy computer
    finally:
        engine.stop()


def test_a_new_microcontroller_gets_the_field_to_fill_in(project):
    symbol = next(s for s in project.get_symbols() if s.reference == "U1")
    ours = [f for f in symbol.proto.user_fields if f.name.startswith("KiSim.")]
    for field in ours:
        symbol.proto.user_fields.remove(field)
    project.update_items([symbol])
    assert FIELD not in board(project).fields
    app = App(project)
    assert board(project).fields[FIELD] == ""
    assert "has no program" in app._programs.notice()
