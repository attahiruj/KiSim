"""Chips' pins in a real circuit: what they drive, draw and see, and when."""

import time

import pytest
from support.circuits import part

from kisim import library
from kisim.circuit import model
from kisim.engine.transient import TransientEngine
from kisim.library.chip import Chip
from kisim.logic.model import Model

pytestmark = pytest.mark.chips


class PinModel(Model):
    def start(self):
        self.params["script"](self)


class TestChip(Chip):
    """Runs whatever a test asks of it."""

    __test__ = False
    role = "testchip"
    signals = (("A",), ("B",))
    script = staticmethod(lambda model: None)

    def params(self, part):
        return {**self.wired(part), "script": self.script}

    def model(self, params):
        return PinModel(params)


@pytest.fixture
def chip():
    kind = TestChip()
    library.use([*library.BUILT_IN, kind])
    yield kind
    library.use(library.BUILT_IN)


def _source(volts="5", net="VCC", role="vsource", **fields):
    fields = {"V": volts, "Version": "1", **fields} if role == "vsource" else fields
    pins = (("1", "+", net), ("2", "-", "GND"))
    return part(f"V{net}", "", {"Role": role, **fields}, *pins)


def _chip(reference="U1", a="A", b=None, supply="VCC", extra=()):
    pins = (("1", "VDD", supply), ("2", "GND", "GND"), ("3", "A", a), ("4", "B", b), *extra)
    return part(reference, "", {"Role": "testchip"}, *pins)


def _resistor(reference, ohms, a, b="GND"):
    return part(reference, str(ohms), {"Role": "resistor"}, ("1", "", a), ("2", "", b))


def _run(*parts, seconds=0.002, watch=()):
    engine = TransientEngine(model.build(parts), speed=float("inf"), watch=list(watch))
    engine.start()
    try:
        deadline = time.monotonic() + 20
        while engine.time < seconds and time.monotonic() < deadline:
            engine.step()
        engine.step()
    finally:
        engine.stop()
    assert engine.time >= seconds
    return engine


@pytest.mark.parametrize(
    ("script", "volts", "amps"),
    [
        (lambda m: m.pin("A").drive(True), 5 * 1000 / 1025, 5 / 1025),
        (lambda m: m.pin("A").drive(False), 0, 0),
        (lambda m: m.pin("A").pull(up=35e3), 5 / 36, 5 / 36e3),
        (lambda m: None, 0, 0),
    ],
    ids=["high", "low", "pull-up", "let go"],
)
def test_a_pin_drives_a_load_from_the_chips_supply(chip, script, volts, amps):
    chip.script = script
    # The capacitor makes it no digital net, and would show any ringing
    capacitor = part("C1", "10p", {"Role": "capacitor"}, ("1", "", "A"), ("2", "", "GND"))
    engine = _run(_source(), _chip(), _resistor("R1", 1000, "A"), capacitor)
    assert not engine._cosim._followers
    assert engine.voltages()["A"] == pytest.approx(volts, abs=2e-3)
    supply = engine.read()["uuid-U1"]["i"]
    assert supply == pytest.approx(1e-3 + amps, abs=5e-6)  # its own milliamp, and the load's


def test_pins_change_when_the_model_says_whatever_the_step(chip):
    def script(m):
        for i in range(20):
            m.after(1e-3 + i * 37.3e-6, lambda i=i: m.pin("A").drive(i % 2 == 0))

    chip.script = script
    diode = part("D1", "", {"Role": "diode", "Vf": "0.7"}, ("1", "K", "GND"), ("2", "A", "A"))
    engine = _run(_source(), _chip(), diode, seconds=0.003, watch=["A"])
    record = engine.capture.record(0)
    volts, times = record.values["A"], record.times
    edges = [times[i] for i in range(len(volts) - 1) if abs(volts[i + 1] - volts[i]) > 0.3]
    assert edges[-19:] == pytest.approx([1e-3 + i * 37.3e-6 for i in range(1, 20)], abs=2e-6)


def test_a_model_sees_an_analog_signal_cross_its_thresholds(chip):
    seen = []
    chip.script = lambda m: m.pin("A").watch(lambda high: seen.append((m.now, high)))
    sine = _source(net="A", role="vsine", Offset="2.5", Amplitude="2.5", Frequency="100")
    _run(_source(), _chip(), sine, seconds=0.02)
    # 2.5 + 2.5 sin(wt) is 3.5 V at 0.655 ms and falls through 1.5 V at 5.655 ms
    assert [high for _, high in seen[:3]] == [True, False, True]
    expected = [0.655e-3, 5.655e-3, 10.655e-3]
    assert [when for when, _ in seen[:3]] == pytest.approx(expected, abs=1.1e-4)


def test_a_chip_without_enough_supply_does_nothing(chip):
    chip.script = lambda m: m.pin("A").drive(True)
    engine = _run(_source("1.5"), _chip(), _resistor("R1", 1000, "A"))
    assert engine.voltages()["A"] == pytest.approx(0, abs=1e-3)


def test_chips_with_different_supplies_share_a_digital_net(chip):
    chip.script = lambda m: m.pin("A").drive(True) if m.supply > 4 else None
    parts = [_source(), _source("3", "V3"), _chip(), _chip("U2", supply="V3")]
    engine = _run(*parts, _resistor("R1", 10e3, "A", "V3"))
    assert list(engine._cosim._followers) == ["A"]
    assert engine.voltages()["A"] == pytest.approx(5, abs=0.01)
    # The pull-up is still in the circuit, so what it carries still reads right
    assert engine.read()["uuid-R1"]["i"] == pytest.approx(0.2e-3, rel=0.01)


def test_two_pins_of_one_name_are_joined_inside_the_chip(chip):
    chip.script = lambda m: None
    grounds = _chip(extra=(("5", "GND", "GND2"),))
    engine = _run(_source(), grounds, _resistor("R1", 1000, "VCC", "GND2"))
    assert engine.voltages()["GND2"] == pytest.approx(0, abs=1e-3)


def test_restarting_starts_the_models_again(chip):
    starts = []
    chip.script = lambda m: starts.append(m.now)
    engine = TransientEngine(model.build([_source(), _chip()]), speed=float("inf"), watch=[])
    engine.start()
    try:
        engine.step()
        engine.reset()
        engine.step()
    finally:
        engine.stop()
    assert starts == [0.0, 0.0]


def test_a_circuit_without_chips_is_left_as_it_was():
    engine = TransientEngine(model.build([_source(), _resistor("R1", 1000, "VCC")]), watch=[])
    assert engine._cosim is None


def test_only_chips_that_affect_each_other_keep_step(chip):
    """Over a net, or a part between two nets, but not by sharing a supply."""
    engine = _run(
        _source(),
        _chip("U1", a="A", b="B"),
        _chip("U2", a="B"),
        _chip("U3", a="C"),
        _chip("U4", a="D", b="E"),
        _resistor("R1", 1000, "C", "D"),
        _resistor("R2", 1000, "E", "VCC"),
        _resistor("R3", 1000, "A"),
    )
    clocks = [c.scheduler for c in engine._cosim._system.chips]
    assert clocks[0] is clocks[1] and clocks[2] is clocks[3]
    assert clocks[0] is not clocks[2]


def test_chips_apart_change_their_own_nets_each_on_time(chip):
    """Whichever of them ran first, ngspice gets the changes of all in order."""
    turn = iter((0.0, 13.7e-6))

    def script(m):
        late = next(turn)
        for i in range(20):
            m.after(1e-3 + late + i * 37.3e-6, lambda i=i: m.pin("A").drive(i % 2 == 0))

    chip.script = script
    nets = ("P", "Q")
    diodes = [
        part(f"D{n}", "", {"Role": "diode", "Vf": "0.7"}, ("1", "K", "GND"), ("2", "A", n))
        for n in nets
    ]
    chips = [_chip(f"U{n}", a=n) for n in nets]
    engine = _run(_source(), *chips, *diodes, seconds=0.003, watch=nets)
    record = engine.capture.record(0)
    for net, late in zip(nets, (0.0, 13.7e-6)):
        volts, times = record.values[net], record.times
        edges = [times[i] for i in range(len(volts) - 1) if abs(volts[i + 1] - volts[i]) > 0.3]
        expected = [1e-3 + late + i * 37.3e-6 for i in range(1, 20)]
        assert edges[-19:] == pytest.approx(expected, abs=2e-6)
