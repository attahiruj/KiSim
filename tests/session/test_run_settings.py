"""The run settings the floater sets: kept per schematic, and stepped through by its buttons."""

import math

from kisim.session import run_settings
from kisim.session.run_settings import AUTO, FASTEST, RunSettings, step_speed, step_step


def test_settings_round_trip_per_schematic_with_start_paused_shared(tmp_path):
    path = tmp_path / "run.json"
    assert run_settings.load("a.kicad_sch", path) == RunSettings()
    run_settings.save("a.kicad_sch", RunSettings(speed=0.1, step=2e-6, start_paused=True), path)
    assert run_settings.load("a.kicad_sch", path) == RunSettings(0.1, 2e-6, True)
    other = run_settings.load("b.kicad_sch", path)
    assert (other.speed, other.step, other.start_paused) == (1.0, AUTO, True)
    path.write_text("not json")
    assert run_settings.load("a.kicad_sch", path) == RunSettings()


def test_unknown_values_fall_back_to_the_defaults(tmp_path):
    path = tmp_path / "run.json"
    path.write_text('{"start_paused": "yes", "schematics": {"a": {"speed": 3.7, "step": -1}}}')
    assert run_settings.load("a", path) == RunSettings()


def test_speed_steps_stay_within_the_ends():
    assert step_speed(1.0, 1) == 2.0
    assert step_speed(1.0, -1) == 0.5
    assert step_speed(FASTEST, 1) == FASTEST
    assert step_speed(0.01, -1) == 0.01
    assert RunSettings(speed=FASTEST).engine_speed == math.inf


def test_step_goes_finer_from_auto_and_back_to_auto_past_the_coarsest():
    assert step_step(AUTO, -1, current=1e-4) == 5e-5  # finer than what auto picked
    assert step_step(AUTO, 1, current=1e-4) == AUTO
    assert step_step(1e-3, 1, current=0) == AUTO
    assert step_step(1e-6, -1, current=0) == 5e-7
    assert step_step(1e-7, -1, current=0) == 1e-7
