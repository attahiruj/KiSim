"""DHT11 and DHT22 asked over their wire, as firmware does, first alone and then in ngspice."""

import time

import pytest
from support.circuits import part

from kisim import library
from kisim.circuit import model
from kisim.engine import EngineError
from kisim.engine.transient import TransientEngine
from kisim.library.chip import Chip
from kisim.library.sensors import humidity
from kisim.logic.bench import Bench
from kisim.logic.model import Model

pytestmark = pytest.mark.chips


def decode(edges):
    """The five bytes in a reply, from (time, high) edges, by how long each high lasts."""
    ends = zip(edges, edges[1:])
    highs = [b[0] - a[0] for a, b in ends if a[1] and not b[1]]
    bits = [high > 50e-6 for high in highs[-40:]]
    assert len(bits) == 40
    return [sum(bit << (7 - i) for i, bit in enumerate(bits[n : n + 8])) for n in range(0, 40, 8)]


def ask(bench, hold):
    bench.drive("DATA", False)
    bench.run(hold)
    since = bench.time
    bench.release("DATA")
    bench.run(0.01)
    return bench.edges("DATA", since)


@pytest.mark.parametrize(
    ("name", "celsius", "percent", "expected"),
    [
        ("DHT11", 24, 53, [53, 0, 24, 0, 77]),
        # The AM2302 datasheet's two examples: 65.2 % and 35.1 °C, then -10.1 °C
        ("DHT22", 35.1, 65.2, [0x02, 0x8C, 0x01, 0x5F, 0xEE]),
        ("DHT22", -10.1, 65.2, [0x02, 0x8C, 0x80, 0x65, 0x73]),
    ],
)
def test_the_reply_is_the_datasheets(name, celsius, percent, expected):
    fields = {
        "KiSim.Part": name, "KiSim.Temperature": str(celsius), "KiSim.Humidity": str(percent),
    }  # fmt: skip
    bench = Bench(humidity.KIND, fields)
    bench.pull_up("DATA")
    edges = ask(bench, 0.018)
    assert decode(edges) == expected
    gaps = [b[0] - a[0] for a, b in zip(edges, edges[1:])]
    assert gaps[:3] == pytest.approx([30e-6, 80e-6, 80e-6], abs=1e-9)
    assert bench.high("DATA")
    assert decode(ask(bench, 0.018)) == expected  # and it can be asked again


def test_too_short_a_request_is_ignored_and_sensing_changes_the_reply():
    bench = Bench(humidity.KIND, {"KiSim.Part": "DHT11"})
    bench.pull_up("DATA")
    assert len(ask(bench, 0.002)) == 1  # only the wire going high again
    bench.sense(temperature=40)
    assert decode(ask(bench, 0.018))[2] == 40
    bench.power(1.0)
    assert len(ask(bench, 0.018)) == 1


class HostModel(Model):
    """Asks 1 ms after power, and keeps the edges of the reply."""

    def start(self):
        self.params["edges"].clear()
        self.wire = self.pin("IO")
        self.after(1e-3, lambda: self.wire.drive(False))
        self.after(20e-3, self.listen)

    def listen(self):
        self.wire.watch(lambda high: self.params["edges"].append((self.now, high)))
        self.wire.release()


class Host(Chip):
    """A stand-in for a microcontroller."""

    role = "host"
    signals = (("IO",),)
    edges: list = []

    def params(self, part):
        return {**self.wired(part), "edges": self.edges}

    def model(self, params):
        return HostModel(params)


def _run(*extra, seconds, watch=None, keep=0.1):
    library.use([*library.BUILT_IN, Host()])
    try:
        parts = [
            part("V1", "", {"Role": "vsource", "V": "5", "Version": "1"},
                 ("1", "+", "VCC"), ("2", "-", "GND")),
            part("U1", "", {"Role": "host"},
                 ("1", "VDD", "VCC"), ("2", "GND", "GND"), ("3", "IO", "W")),
            part("U2", "DHT11", {"Role": "dht", "Part": "DHT11", "Temperature": "31"},
                 ("1", "VDD", "VCC"), ("2", "DATA", "W"), ("3", "NC", None), ("4", "GND", "GND")),
            part("R1", "4k7", {"Role": "resistor"}, ("1", "", "VCC"), ("2", "", "W")),
            *extra,
        ]  # fmt: skip
        engine = TransientEngine(model.build(parts), speed=float("inf"), watch=watch or [])
        engine.capture.keep = keep  # the shorter, the finer it records
        engine.start()
        try:
            deadline = time.monotonic() + 20
            while engine.time < seconds and time.monotonic() < deadline:
                engine.step()
            engine.step()
        finally:
            engine.stop()
        assert engine.time >= seconds
        return engine, list(Host.edges)
    finally:
        library.use(library.BUILT_IN)


@pytest.mark.parametrize("through_ngspice", [False, True], ids=["digital", "ngspice"])
def test_a_reply_is_the_same_on_a_digital_net_and_through_ngspice(through_ngspice):
    engine, edges = _run(seconds=0.03, watch=["W"] if through_ngspice else None)
    assert bool(engine._cosim._followers) is not through_ngspice
    assert decode(edges) == [50, 0, 31, 0, 81]
    gaps = [b[0] - a[0] for a, b in zip(edges, edges[1:])]
    assert gaps[1:3] == pytest.approx([80e-6, 80e-6], abs=3e-6)
    assert engine.voltages()["W"] == pytest.approx(5, abs=0.01)  # the pull-up


def test_a_scope_sees_the_wires_edges_sharply():
    engine, _ = _run(seconds=0.026, watch=["W"], keep=0.02)
    record = engine.capture.record(0)
    volts = record.values["W"]
    crossings = [
        (record.times[i], record.times[i + 1])
        for i in range(len(volts) - 1)
        if (volts[i] > 2.5) != (volts[i + 1] > 2.5)
    ]
    assert len(crossings) >= 84  # the answer: 42 pulses, up and down
    assert all(b - a <= 1.01e-6 for a, b in crossings)


def test_a_part_that_is_no_pull_up_puts_the_wire_in_the_circuit():
    capacitor = part("C1", "1n", {"Role": "capacitor"}, ("1", "", "W"), ("2", "", "GND"))
    engine, edges = _run(capacitor, seconds=0.03)
    assert not engine._cosim._followers
    assert decode(edges) == [50, 0, 31, 0, 81]


def test_a_failing_model_stops_the_run_and_names_the_part(monkeypatch):
    monkeypatch.setattr(HostModel, "listen", lambda self: 1 / 0)
    with pytest.raises(EngineError, match="U1's model failed: ZeroDivisionError"):
        _run(seconds=0.03)
