"""Microcontrollers and sensors on one bus, in a circuit: real programs, from tests/support/firmware,
that use the chip's own I2C, SPI and serial hardware."""

import math
import time
from pathlib import Path

import pytest
from support.circuits import part

from kisim import native
from kisim.circuit import model
from kisim.engine.transient import TransientEngine

FIRMWARE = Path(__file__).parents[2] / "support" / "firmware"
pytestmark = [
    pytest.mark.chips,
    pytest.mark.skipif(
        native.library() is None, reason="needs KiSim's compiled code: python native/build.py"
    ),
]
UNO = ["GND", "~{RESET}", "+5V", "3V3", "IOREF", "AREF", "D0/RX", "D1/TX",
       *(f"D{i}" for i in range(2, 14)), "A0", "A1", "A2", "A3", "SDA/A4", "SCL/A5"]  # fmt: skip


def chip(reference, role, name, pins, nets, **fields):
    numbered = [(str(i), pin, nets.get(pin)) for i, pin in enumerate(pins, 1)]
    return part(reference, "", {"Role": role, "Part": name, "Version": "1", **fields}, *numbered)


def uno(reference="U1", **nets):
    names = {
        "RX": "D0/RX",
        "TX": "D1/TX",
        "SDA": "SDA/A4",
        "SCL": "SCL/A5",
        "V3": "3V3",
        "V5": "+5V",
    }
    nets = {names.get(pin, pin): net for pin, net in nets.items()}
    return chip(reference, "avr", "Arduino Uno", UNO, {"GND": "GND", **nets})


def tmp102(reference="U2", supply="V3", **fields):
    nets = {"SCL": "SCL", "GND": "GND", "ADD0": "GND", "V+": supply, "SDA": "SDA"}
    pins = ["SCL", "GND", "ALERT", "ADD0", "V+", "SDA"]
    return chip(reference, "thermometer", "TMP102", pins, nets, **fields)


def resistor(reference, value, a, b):
    return part(reference, value, {"Role": "resistor"}, ("1", "", a), ("2", "", b))


def pull_ups(supply="V3"):
    return [resistor("R1", "4k7", supply, "SDA"), resistor("R2", "4k7", supply, "SCL")]


class Run:
    def __init__(self, parts, programs, watch=()):
        built = model.build(parts)
        self.programs = {}
        for component in built.components:
            if component.reference in programs:
                program = component.params["program"]
                program.load(FIRMWARE / programs[component.reference])
                self.programs[component.reference] = program
        self.engine = TransientEngine(built, speed=math.inf, watch=list(watch))
        self.engine.capture.keep = 0.1

    def __enter__(self):
        self.engine.start()
        return self

    def __exit__(self, *_):
        self.engine.stop()

    def until(self, done, reference="U1", seconds=20):
        """What the program sent until `done(text)`, which is given it as text."""
        text, deadline = b"", time.monotonic() + seconds
        while not done(text.decode("latin-1")):
            assert time.monotonic() < deadline, f"too slow; it sent {text}"
            time.sleep(0.005)
            self.engine.step()
            text += self.programs[reference].received()
        return text.decode("latin-1")

    def ask(self, letter):
        self.programs["U1"].send(letter.encode())
        return self.until(lambda text: text.endswith("\n")).strip()

    def go(self, seconds):
        end = self.engine.time + seconds
        self.until(lambda _: self.engine.time >= end, next(iter(self.programs)))


def ready(run):
    assert run.until(lambda text: text.endswith("\n")) == "ready\r\n"


@pytest.mark.parametrize("watch", [[], ["SDA", "SCL"]], ids=["digital", "with a scope"])
def test_an_uno_reads_an_i2c_sensor_with_arduinos_library(watch):
    parts = [uno(V3="V3", SDA="SDA", SCL="SCL"), tmp102(Temperature="-25"), *pull_ups()]
    with Run(parts, {"U1": "buses.hex"}, watch) as run:
        ready(run)
        assert run.ask("n") == "2"  # the library's code for an address nobody answers
        if not watch:
            assert run.ask("s") == "48"
        assert run.ask("t") == "E700"
        assert run.ask("T") == "E700"
        if watch:
            run.ask("t")
            record = run.engine.capture.record()
            clock = record.values["SCL"]
            assert max(clock) == pytest.approx(3.3, abs=0.3) and min(clock) < 0.1
            times = record.times
            rises = [times[i] for i in range(1, len(clock)) if clock[i - 1] < 1.6 <= clock[i]]
            gaps = sorted(b - a for a, b in zip(rises, rises[1:]))
            assert gaps[len(gaps) // 2] == pytest.approx(10e-6, rel=0.1)  # 100 kHz


def test_without_pull_ups_the_chips_own_do_while_nothing_loads_them():
    # Arduino's library turns the ATmega's pull-ups on; a lowly 1 kohm to ground beats those
    parts = [uno(V3="V3", SDA="SDA", SCL="SCL"), tmp102(supply="V3")]
    with Run(parts, {"U1": "buses.hex"}) as run:
        ready(run)
        assert run.ask("t") == "1900"
    stuck = [*parts, resistor("R1", "1k", "SDA", "GND")]
    with Run(stuck, {"U1": "buses.hex"}) as run:
        ready(run)
        run.programs["U1"].send(b"t")
        run.go(0.5)
        assert (
            run.programs["U1"].received() == b""
        )  # it waits for the bus for ever, as real ones do


@pytest.mark.parametrize("watch", [[], ["SCK", "MISO"]], ids=["digital", "with a scope"])
def test_an_uno_reads_an_spi_sensor_in_two_modes_and_at_full_speed(watch):
    nets = {"GND": "GND", "CSB": "CS", "SDI": "MOSI", "SCK": "SCK", "SDO": "MISO", "VDD": "V3"}
    sensor = chip("U2", "barometer", "BME280", ["GND", "CSB", "SDI", "SCK", "SDO", "VDDIO", "VDD"],
                  {**nets, "VDDIO": "V3"})  # fmt: skip
    board = uno(V3="V3", D10="CS", D11="MOSI", D12="MISO", D13="SCK")
    with Run([board, sensor], {"U1": "buses.hex"}, watch) as run:
        ready(run)
        assert [run.ask(letter) for letter in "0123"] == ["60"] * 4


def test_spi_bytes_come_back_through_a_wire():
    board = uno(D11="LOOP", D12="LOOP")
    with Run([board, resistor("R1", "100k", "LOOP", "GND")], {"U1": "buses.hex"}) as run:
        ready(run)
        assert run.ask("l") == "A701A7"


@pytest.mark.parametrize("watch", [[], ["WIRE"]], ids=["digital", "with a scope"])
def test_two_boards_talk_over_their_serial_pins(watch):
    # What U1 prints, U2 hears. It sends other characters back, and U1 sends those back again
    boards = [uno("U1", TX="WIRE"), uno("U2", RX="WIRE", TX="BACK")]
    with Run(boards, {"U1": "buses.hex", "U2": "check.hex"}, watch) as run:
        ready(run)
        run.programs["U1"].send(b"KLMNO")
        assert run.until(lambda text: len(text) >= 5) == "KLMNO"
        if watch:
            record = run.engine.capture.record(run.engine.time - 0.004)
            wire, times = record.values["WIRE"], record.times
            edges = [
                times[i] for i in range(1, len(wire)) if (wire[i - 1] < 2.5) != (wire[i] < 2.5)
            ]
            assert min(b - a for a, b in zip(edges, edges[1:])) == pytest.approx(104e-6, rel=0.03)


@pytest.mark.parametrize("watch", [[], ["A", "B"]], ids=["digital", "with a scope"])
def test_two_boards_hear_each_other_at_a_high_speed(watch):
    # One is always a little ahead of the other, by more than a bit takes at this speed
    boards = [uno("U1", TX="A", RX="B"), uno("U2", RX="A", TX="B")]
    with Run(boards, {"U1": "relay.hex", "U2": "relay.hex"}, watch) as run:
        run.go(0.01)
        run.programs["U1"].send(b"A")
        run.go(0.01)
        heard = run.programs["U2"].received()
    assert len(heard) > 40
    assert heard == bytes((ord("C") + 2 * i) % 256 for i in range(len(heard)))


def test_an_attiny85_reads_i2c_with_its_usi_and_makes_pwm():
    pins = ["~{RESET}/PB5", "XTAL1/PB3", "XTAL2/PB4", "GND", "AREF/PB0", "PB1", "PB2", "VCC"]
    tiny = chip("U1", "avr", "ATtiny85", pins, {
        "GND": "GND", "VCC": "V3", "AREF/PB0": "SDA", "PB2": "SCL", "PB1": "OUT", "XTAL2/PB4": "PWM",
        "~{RESET}/PB5": "V3",
    })  # fmt: skip
    supply = part("V1", "", {"Role": "vsource", "V": "3.3"}, ("1", "+", "V3"), ("2", "-", "GND"))
    parts = [
        supply,
        tiny,
        tmp102(Temperature="40"),
        *pull_ups(),
        resistor("R3", "10k", "PWM", "GND"),
    ]
    with Run(parts, {"U1": "tiny.hex"}, ["OUT", "PWM"]) as run:
        run.go(0.06)
        record = run.engine.capture.record()
    assert run.programs["U1"].state == "Running"
    times = record.times

    def rises(values, low=1.6):
        return [times[i] for i in range(1, len(values)) if values[i - 1] < low <= values[i]]

    def at(values, time):
        return values[next(i for i, t in enumerate(times) if t > time)] > 1.6

    out, pwm = record.values["OUT"], record.values["PWM"]
    sent, now = [], 0.005  # between its first message and its second
    for _ in range(3):
        begin = next(t for t, v in zip(times, out) if t >= now and v < 1.6)
        bits = [at(out, begin + (n + 1.5) * 104e-6) for n in range(8)]
        sent.append(sum(bit << i for i, bit in enumerate(bits)))
        now = begin + 9.5 * 104e-6
    assert sent == [1, 0x28, 0x00]  # it answered: 40 degrees
    edges = [t for t in rises(pwm) if t > 0.02]
    period = (edges[-1] - edges[0]) / (len(edges) - 1)
    assert period == pytest.approx(250e-6, rel=0.02)
    fall = next(t for t in times if t > edges[0] and not at(pwm, t))
    assert (fall - edges[0]) / period == pytest.approx(0.25, abs=0.03)


def test_an_atmega2560_has_four_serial_ports_i2c_and_its_own_analog_pins():
    ports = [f"P{p}{b}" for p in "ABCDEFGHJKL" for b in range(6 if p == "G" else 8)]
    nets = {"GND": "GND", "VCC": "V5", "AVCC": "V5", "PD1": "SDA", "PD0": "SCL", "PF0": "HALF",
            "PL0": "OUT", "PD3": "TX1", "PD2": "RX1", "PH1": "TX2", "PJ1": "TX3",
            "~{RESET}": "V5"}  # fmt: skip
    mega = chip("U1", "avr", "ATmega2560", ["~{RESET}", "VCC", "GND", "AVCC", "AREF", *ports], nets)
    supply = part("V1", "", {"Role": "vsource", "V": "5"}, ("1", "+", "V5"), ("2", "-", "GND"))
    parts = [supply, mega, tmp102(supply="V3", Temperature="25"), *pull_ups("V5"),
             part("V2", "", {"Role": "vsource", "V": "3.3"}, ("1", "+", "V3"), ("2", "-", "GND")),
             resistor("R3", "10k", "V5", "HALF"), resistor("R4", "10k", "HALF", "GND"),
             # An Uno listens to each other port in turn
             uno("U3", RX="TX1")]  # fmt: skip
    with Run(parts, {"U1": "mega.hex", "U3": "buses.hex"}, ["OUT", "TX2", "TX3"]) as run:
        text = run.until(lambda text: text.endswith("\n"))
        zero, celsius, half = text.split()
        assert (zero, celsius) == ("zero", "25") and int(half) == pytest.approx(512, abs=2)
        run.go(0.03)
        record = run.engine.capture.record()
    for net, baud in (("TX2", 19200), ("TX3", 38400)):
        values, times = record.values[net], record.times
        edges = [
            times[i] for i in range(1, len(values)) if (values[i - 1] < 2.5) != (values[i] < 2.5)
        ]
        assert min(b - a for a, b in zip(edges, edges[1:])) == pytest.approx(1 / baud, rel=0.05), (
            net
        )
    assert max(record.values["OUT"]) > 4.9


def test_bytes_sent_whole_arrive_when_those_sent_over_the_pins_do(monkeypatch):
    """See kisim.logic.whole_bytes. A processor on a bus of KiSim's own devices alone uses them."""
    from kisim.logic.protocols.i2c import I2cTarget
    from kisim.logic.protocols.spi import SpiTarget
    from kisim.mcu import model as mcu

    nets = {"GND": "GND", "CSB": "CS", "SDI": "MOSI", "SCK": "SCK", "SDO": "MISO", "VDD": "V3"}
    names = ["GND", "CSB", "SDI", "SCK", "SDO", "VDDIO", "VDD"]
    spi = chip("U3", "barometer", "BME280", names, {**nets, "VDDIO": "V3"})
    parts = [
        uno(V3="V3", SDA="SDA", SCL="SCL", D10="CS", D11="MOSI", D12="MISO", D13="SCK"),
        tmp102(Temperature="-25"), spi, *pull_ups(),
    ]  # fmt: skip
    whole = []
    for target, name in ((I2cTarget, "take"), (SpiTarget, "swap")):
        real = getattr(target, name)
        monkeypatch.setattr(
            target, name, lambda self, byte, real=real: whole.append(byte) or real(self, byte)
        )

    def times():
        with Run(parts, {"U1": "buses.hex"}) as run:
            ready(run)
            ((sensor, _),) = [
                c for c in run.engine._cosim._chips.values() if c[0].reference == "U2"
            ]
            device, seen = sensor.model.pins["SDA"].device, []
            for name in ("_complete", "_next"):

                def noted(real=getattr(device, name), name=name):
                    seen.append((name, sensor.model.now))
                    real()

                monkeypatch.setattr(device, name, noted)
            first = run.ask("t")
            steps = [(name, round((when - seen[0][1]) * 1e6, 1)) for name, when in seen]
            return first, [run.ask(mode) for mode in "0123"], steps

    quick = times()
    assert whole
    whole.clear()
    monkeypatch.setattr(mcu, "i2c_devices", lambda *pins: None)
    monkeypatch.setattr(mcu, "spi_devices", lambda *pins: None)
    slow = times()
    assert not whole and slow[:2] == quick[:2]
    assert [name for name, _ in slow[2]] == [name for name, _ in quick[2]]
    # Between bytes the program runs, and its timer's interrupt comes when it comes: 6 us
    for (_, a), (_, b) in zip(slow[2], quick[2]):
        assert a == pytest.approx(b, abs=10)
    for steps in (slow[2], quick[2]):
        within = [b[1] - a[1] for a, b in zip(steps, steps[1:]) if a[0] == "_complete"]
        assert within == pytest.approx([10.0] * len(within), abs=0.2)  # a clock at 100 kHz
