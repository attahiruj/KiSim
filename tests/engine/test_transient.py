"""Running circuits over time with ngspice in the background, against real time."""

import math
import time
from types import SimpleNamespace

import pytest
from support.circuits import part

from kisim.circuit import model
from kisim.engine import EngineError
from kisim.engine.transient import TransientEngine, step_for
from kisim.scope import analysis


def sine_source(frequency="1k", amplitude="1", net="IN"):
    fields = {"Role": "vsine", "Offset": "0", "Amplitude": amplitude, "Frequency": frequency}
    return part("V1", "VSIN", {**fields, "Version": "1"}, ("1", "+", net), ("2", "-", "GND"))


def scope(a="IN", b="OUT"):
    return part("SC1", "Osc", {"Role": "scope"}, ("1", "A", a), ("2", "B", b), ("3", "C", None))


def rc_filter():
    return [
        sine_source(),
        part("R1", "1k", {"Role": "resistor"}, ("1", "", "IN"), ("2", "", "OUT")),
        part("C1", "100n", {"Role": "capacitor"}, ("1", "", "OUT"), ("2", "", "GND")),
        part("SW1", "", {"Role": "switch"}, ("1", "", "OUT"), ("2", "", "GND")),
        scope(),
    ]


@pytest.fixture
def engine():
    engine = TransientEngine(model.build(rc_filter()))
    engine.capture.keep = 0.05
    engine.start()
    yield engine
    engine.stop()


def run_for(engine, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        time.sleep(0.02)
        engine.step()


def test_a_scope_or_sine_makes_the_circuit_timed():
    assert model.build(rc_filter()).timed
    assert step_for(model.build(rc_filter())) == pytest.approx(2e-5)  # 50 steps a period
    dc = [p for p in rc_filter() if p.reference in ("R1", "C1")]
    dc.append(
        part(
            "V1",
            "5",
            {"Role": "vsource", "V": "5", "Version": "1"},
            ("1", "+", "IN"),
            ("2", "-", "GND"),
        )
    )
    assert not model.build(dc).timed


def test_runs_in_real_time_and_records_the_filtered_wave(engine):
    run_for(engine, 0.6)
    assert engine.rate() == pytest.approx(1.0, rel=0.1)
    record = engine.capture.record(since=engine.time - 0.01)
    source = analysis.measure(record.times, record.values["IN"])
    filtered = analysis.measure(record.times, record.values["OUT"])
    assert source["freq"] == pytest.approx(1000, rel=1e-3)
    assert source["pp"] == pytest.approx(2.0, rel=1e-3)
    # An RC low pass with RC = 100 us passes 1/sqrt(1 + (2 pi 1 kHz RC)^2) = 0.847 at 1 kHz
    assert filtered["pp"] / source["pp"] == pytest.approx(0.847, rel=0.01)


def test_clicks_take_effect_without_restarting(engine):
    run_for(engine, 0.2)
    before = engine.time
    engine.set_input("uuid-SW1", True)
    run_for(engine, 0.1)
    assert engine.time > before  # carried on rather than starting again
    record = engine.capture.record(since=engine.time - 0.005)
    assert analysis.measure(record.times, record.values["OUT"])["pp"] < 1e-3
    assert engine.inputs()["uuid-SW1"] is True


def test_pause_stops_simulated_time(engine):
    run_for(engine, 0.1)
    engine.pause()
    paused_at = engine.time
    time.sleep(0.2)
    engine.step()
    assert engine.time == paused_at and engine.paused
    engine.resume()
    run_for(engine, 0.2)
    assert engine.time > paused_at
    assert engine.rate() == pytest.approx(1.0, rel=0.2)  # no rush to make up for the pause


def test_parts_report_values_while_running(engine):
    run_for(engine, 0.1)
    values = engine.read()
    assert abs(values["uuid-V1"]["v"]) <= 1.0 + 1e-6
    assert values["uuid-SC1"] == {}
    assert set(engine.voltages()) >= {"IN", "OUT", "GND"}


def test_a_faster_time_base_restarts_with_smaller_steps(engine):
    assert not engine.ensure_step(2e-5)
    assert engine.ensure_step(1e-6)
    assert engine.max_step == pytest.approx(1e-6)
    run_for(engine, 0.1)
    assert engine.time > 0


def test_a_failing_run_raises_with_ngspice_messages():
    parts = rc_filter()
    # Two ideal sources fighting over one net cannot be solved
    parts.append(
        part("V2", "1", {"Role": "vsource", "V": "1"}, ("1", "+", "IN"), ("2", "-", "GND"))
    )
    engine = TransientEngine(model.build(parts))
    engine.start()
    try:
        with pytest.raises(EngineError):
            for _ in range(50):
                time.sleep(0.02)
                engine.step()
    finally:
        engine.stop()


def test_reset_starts_again_from_time_zero_with_parts_as_they_start(engine):
    engine.set_input("uuid-SW1", True)
    run_for(engine, 0.3)
    assert engine.time > 0.2
    engine.reset()
    assert engine.inputs()["uuid-SW1"] is False
    run_for(engine, 0.1)
    assert engine.time < 0.2  # from 0 again, not carrying on
    record = engine.capture.record(since=0)
    assert max(record.times) <= engine.time < 0.2  # what was recorded before is gone
    filtered = analysis.measure(record.times[-200:], record.values["OUT"][-200:])
    assert filtered["pp"] > 1.0  # the switch no longer shorts the output


def test_reset_keeps_a_pause(engine):
    run_for(engine, 0.1)
    engine.pause()
    engine.reset()
    assert engine.paused
    engine.step()
    assert engine.time < 0.01  # it may take a moment to halt


def test_speed_changes_without_restarting(engine):
    run_for(engine, 0.2)
    before = engine.time
    engine.set_speed(0.25)  # slower: any computer keeps up with that
    run_for(engine, 0.8)
    assert engine.time > before  # carried on rather than starting again
    assert engine.rate() == pytest.approx(0.25, rel=0.3)


def test_a_dimmed_light_is_steady_however_often_it_is_looked_at():
    """Pulses of 6 mA for 0.8 ms of every 2 ms, after which the current flips between + and - at
    each step, as ngspice's can, looked at every 3.1 ms, as on a busy computer."""
    led = part(
        "D1", "", {"Role": "led", "Vf": "2", "Color": "white"}, ("1", "K", "GND"), ("2", "A", "IN")
    )
    engine = TransientEngine(model.build([sine_source(), led]), speed=math.inf)
    vectors = [SimpleNamespace(contents=SimpleNamespace(creal=0.0)) for _ in range(2)]
    light = engine._index["uuid-D1"]
    engine._columns = SimpleNamespace(time=0, every={}, chips={}, watched=[], lights=[(light, 1)])
    engine._light_sums, engine._light_last = [0.0], [0.0]
    seen = []
    for step in range(1, 4000):
        vectors[0].contents.creal = step * 1e-4
        vectors[1].contents.creal = 6e-3 if step % 20 < 8 else 2.5e-3 * (-1) ** step
        if step % 31 == 0:
            engine._want.set()
        engine._receive(SimpleNamespace(vecsa=vectors))
        if step % 31 == 0 and step > 600:
            seen.append(engine._light_means[light])
    assert engine._failure is None
    assert min(seen) > 0.95 * 2.4e-3 and max(seen) < 1.05 * 2.4e-3


def test_a_flickering_light_is_as_bright_as_its_mean_current():
    lamp = part(
        "LP1", "5V 100mA", {"Role": "lamp", "V": "5", "I": "0.1"}, ("1", "", "IN"), ("2", "", "GND")
    )
    engine = TransientEngine(model.build([sine_source(amplitude="5"), lamp]))
    engine.start()
    try:
        run_for(engine, 0.2)
        for _ in range(5):
            run_for(engine, 0.05)
            glow = engine.read()["uuid-LP1"]["glow"]
            assert glow == pytest.approx(2 / 3.14159, abs=0.03)  # a rectified sine's mean
    finally:
        engine.stop()
