"""An Arduino Uno running a real sketch, tests/support/firmware/check.ino: by itself, and in a
circuit with ngspice."""

import math
import time
from pathlib import Path

import pytest
from support.circuits import part

from kisim import native
from kisim.circuit import model
from kisim.circuit.errors import ModelError
from kisim.engine.transient import TransientEngine
from kisim.library.mcus import avr
from kisim.logic.bench import Bench
from kisim.mcu.avr import Avr
from kisim.mcu.firmware import Image

FIRMWARE = Path(__file__).parents[2] / "support" / "firmware" / "check.hex"
pytestmark = pytest.mark.skipif(
    native.library() is None, reason="needs KiSim's compiled code: python native/build.py"
)


def uno(**fields):
    fields = {f"KiSim.{name}": value for name, value in fields.items()}
    bench = Bench(avr.KIND, {"KiSim.Part": "Arduino Uno", **fields})
    bench.pull_up("RESET", 10e3)
    bench.program = bench.params["program"]
    return bench


@pytest.fixture
def bench():
    bench = uno()
    bench.program.load(FIRMWARE)
    return bench


def say(bench, text, seconds=0.02):
    bench.program.received()
    bench.program.send(text.encode())
    bench.run(seconds)
    return bench.program.received().decode()


def test_without_a_program_it_does_nothing():
    bench = uno()
    bench.run(0.1)
    assert bench.program.state == "No program"
    assert not any(bench.edges(name) for name in ("PB5", "PB1", "PB0"))


def test_a_sketch_starts_keeps_time_and_talks(bench):
    bench.run(0.1)
    assert bench.program.state == "Running"
    assert bench.program.received().decode().startswith("hello")
    edges = [t for t, _ in bench.edges("PB5", since=0.05)]
    gaps = [b - a for a, b in zip(edges, edges[1:])]
    assert len(gaps) > 40
    assert sum(gaps) / len(gaps) == pytest.approx(1e-3, rel=1e-3)
    millis = int(say(bench, "t", 0.01))
    assert millis == pytest.approx(bench.time * 1000, abs=12)


def test_pwm_has_its_frequency_and_duty(bench):
    bench.run(0.1)
    edges = bench.edges("PB1", since=0.05)
    rises = [t for t, high in edges if high]
    falls = [t for t, high in edges if not high]
    period = (rises[-1] - rises[0]) / (len(rises) - 1)
    assert 1 / period == pytest.approx(490.2, rel=1e-3)  # 16 MHz / 64 / 510
    fall = next(t for t in falls if t > rises[0])
    assert (fall - rises[0]) / period == pytest.approx(64 / 255, abs=0.005)


def test_an_interrupt_answers_within_microseconds(bench):
    bench.drive("PD3", False)
    bench.run(0.05)
    asked = bench.time
    bench.drive("PD3", True)
    bench.run(0.001)
    ((answered, high),) = bench.edges("PB0", since=asked)
    assert high and 1e-6 < answered - asked < 30e-6


def test_pull_ups_and_what_overrides_them(bench):
    bench.run(0.05)
    assert say(bench, "b") == "1\r\n"
    bench.drive("PD2", False)
    assert say(bench, "b") == "0\r\n"  # held low against its pull-up
    bench.release("PD2")
    assert say(bench, "b") == "1\r\n"


def test_the_serial_port_receives_all_that_is_typed(bench):
    bench.run(0.05)
    text = "hello, ACDC! " * 40  # far more than the port's own buffer
    assert say(bench, text, 0.3) == "".join(
        chr(ord(c) + 1) for c in text.replace("a", "").replace("b", "")
        .replace("t", "").replace("x", "")
    )  # fmt: skip


def test_reset_from_the_window_and_from_its_pin(bench):
    bench.run(0.05)
    bench.program.received()
    bench.program.reset()
    bench.run(0.02)
    assert b"hello" in bench.program.received()
    bench.drive("RESET", False)
    bench.run(0.01)
    assert bench.program.state == "Held in reset"
    assert not bench.high("PB5") and not bench.edges("PB5", since=bench.time - 0.005)
    bench.drive("RESET", True)
    bench.run(0.02)
    assert bench.program.state == "Running" and b"hello" in bench.program.received()


def test_a_slower_clock_makes_it_slower():
    bench = uno(Clock="8MHz")
    bench.program.load(FIRMWARE)
    bench.run(0.1)
    edges = [t for t, _ in bench.edges("PB5", since=0.05)]
    assert (edges[-1] - edges[0]) / (len(edges) - 1) == pytest.approx(2e-3, rel=1e-3)
    with pytest.raises(ModelError, match="KiSim.Clock"):
        uno(Clock="fast")


def test_power_off_and_on_starts_it_again(bench):
    bench.run(0.05)
    bench.program.received()
    bench.power(0.0)
    bench.run(0.01)
    assert bench.program.state == "No power"
    bench.power(5.0)
    bench.run(0.02)
    assert b"hello" in bench.program.received()


def test_a_crash_is_told(bench):
    bench.run(0.05)
    say(bench, "x", 0.05)
    assert bench.program.state.startswith("Crashed at 0x")
    bench.program.reset()
    bench.run(0.05)
    assert bench.program.state == "Running"


def circuit(*extra, a0="WIPER"):
    """An Uno on its own supply, a divider on A0, and D4 through 1 kohm to D5."""
    pins = [
        ("6", "GND", "GND"), ("3", "~{RESET}", None), ("5", "+5V", "V5"), ("4", "3V3", "V3"),
        ("2", "IOREF", None), ("9", "A0", a0), ("30", "AREF", None),
        *((str(15 + i), n, {"D4": "KEY1", "D5": "KEY2", "D13": "OUT", "D9": "PWM"}.get(n))
          for i, n in enumerate(["D0/RX", "D1/TX", *(f"D{i}" for i in range(2, 14))])),
        *((str(9 + i), n, None) for i, n in
          enumerate(["A1", "A2", "A3", "SDA/A4", "SCL/A5"], 1)),
    ]  # fmt: skip
    uno = part("U1", "", {"Role": "avr", "Part": "Arduino Uno", "Version": "1"}, *pins)

    def r(name, value, a, b):
        return part(name, value, {"Role": "resistor"}, ("1", "", a), ("2", "", b))

    return model.build([
        uno, r("R1", "30k", "V5", "WIPER"), r("R2", "10k", "WIPER", "GND"),
        r("R3", "1k", "KEY1", "KEY2"), r("R4", "1k", "OUT", "GND"), r("R5", "330", "V3", "GND"),
        part("C1", "1n", {"Role": "capacitor"}, ("1", "", "PWM"), ("2", "", "GND")), *extra,
    ])  # fmt: skip


@pytest.mark.chips
def test_in_a_circuit_it_powers_it_reads_it_and_drives_it():
    built = circuit()
    program = next(c.params["program"] for c in built.components if c.reference == "U1")
    program.load(FIRMWARE)
    engine = TransientEngine(built, speed=math.inf, watch=["OUT", "PWM"])
    engine.capture.keep = 0.2

    def run(until):
        deadline = time.monotonic() + 20
        while engine.time < until:
            assert time.monotonic() < deadline, "too slow"
            time.sleep(0.005)
            engine.step()

    engine.start()
    try:
        run(0.03)
        assert program.state == "Running"
        volts = engine.voltages()
        assert volts["V5"] == pytest.approx(5, abs=0.01)
        assert volts["V3"] == pytest.approx(3.3, abs=0.01)
        # D5 follows D4 through a resistor when read a few microseconds after, as keypads need
        assert program.received().decode() == "hello 01\r\n"
        program.send(b"a")
        run(engine.time + 0.02)
        assert int(program.received()) == pytest.approx(1023 / 4, abs=2)
        run(0.1)
        record = engine.capture.record(0.05)
        out = record.values["OUT"]
        assert max(out) == pytest.approx(5 * 1000 / 1025, abs=0.02) and min(out) < 0.01
        rises = [record.times[i] for i in range(1, len(out)) if out[i - 1] < 2.5 <= out[i]]
        assert (rises[-1] - rises[0]) / (len(rises) - 1) == pytest.approx(2e-3, rel=2e-3)
    finally:
        engine.stop()


def test_ground_must_be_connected():
    pins = [("6", "GND", None), ("5", "+5V", None), ("28", "D13", "OUT")]
    fields = {"Role": "avr", "Part": "Arduino Uno"}
    with pytest.raises(ModelError, match="GND"):
        avr.KIND.nets(part("U1", "", fields, *pins))


@pytest.mark.chips
def test_a_bare_chip_runs_from_its_supply_with_a_crystal_beside_it():
    pins = [
        ("7", "VCC", "V5"), ("20", "AVCC", "V5"), ("8", "GND", "GND"), ("22", "GND", "GND"),
        ("21", "AREF", None), ("9", "XTAL1/PB6", "X1"), ("10", "XTAL2/PB7", "X2"),
        ("1", "~{RESET}/PC6", "RST"),
        *((str(100 + i), f"PB{i}", "OUT" if i == 5 else None) for i in range(6)),
        *((str(200 + i), f"PC{i}", None) for i in range(6)),
        *((str(300 + i), f"PD{i}", None) for i in range(8)),
    ]  # fmt: skip
    built = model.build([
        part("V1", "", {"Role": "vsource", "V": "5"}, ("1", "+", "V5"), ("2", "-", "GND")),
        part("U1", "", {"Role": "avr", "Part": "ATmega328P", "Version": "1"}, *pins),
        part("Y1", "", {"Role": "crystal"}, ("1", "", "X1"), ("2", "", "X2")),
        part("R1", "10k", {"Role": "resistor"}, ("1", "", "V5"), ("2", "", "RST")),
        part("SW1", "", {"Role": "switch"}, ("1", "", "RST"), ("2", "", "GND")),
        part("R2", "1k", {"Role": "resistor"}, ("1", "", "OUT"), ("2", "", "GND")),
    ])  # fmt: skip
    program = next(c.params["program"] for c in built.components if c.reference == "U1")
    program.load(FIRMWARE)
    engine = TransientEngine(built, speed=math.inf, watch=["OUT"])
    engine.capture.keep = 0.1

    def run(seconds):
        until, deadline = engine.time + seconds, time.monotonic() + 20
        while engine.time < until:
            assert time.monotonic() < deadline, "too slow"
            time.sleep(0.005)
            engine.step()

    engine.start()
    try:
        run(0.05)
        assert program.state == "Running" and program.received().startswith(b"hello")
        assert max(engine.capture.record(0.02).values["OUT"]) > 4.5
        engine.set_input("uuid-SW1", True)  # the reset button
        run(0.02)
        assert program.state == "Held in reset"
        engine.set_input("uuid-SW1", False)
        run(0.05)
        assert program.state == "Running" and program.received().startswith(b"hello")
    finally:
        engine.stop()


@pytest.mark.chips
def test_two_boards_hear_each_other_within_microseconds():
    """U1's square wave on D13 interrupts U2, which copies it to D8."""

    def board(name, **nets):
        pins = [
            (str(i), n, nets.get(n)) for i, n in enumerate(
                ["GND", "~{RESET}", "+5V", "3V3", "IOREF", "AREF", "D0/RX", "D1/TX",
                 *(f"D{i}" for i in range(2, 14)), "A0", "A1", "A2", "A3", "SDA/A4", "SCL/A5"], 1)
        ]  # fmt: skip
        fields = {"Role": "avr", "Part": "Arduino Uno", "Version": "1"}
        return part(name, "", fields, *pins)

    built = model.build([
        board("U1", GND="GND", D13="WAVE"), board("U2", GND="GND", D3="WAVE", D8="COPY"),
    ])  # fmt: skip
    for component in built.components:
        component.params["program"].load(FIRMWARE)
    engine = TransientEngine(built, speed=math.inf, watch=["WAVE", "COPY"])
    engine.capture.keep = 0.1
    engine.start()
    try:
        deadline = time.monotonic() + 20
        while engine.time < 0.1:
            assert time.monotonic() < deadline, "too slow"
            time.sleep(0.005)
            engine.step()
        record = engine.capture.record(0.05)
    finally:
        engine.stop()

    def rises(values):
        pairs = zip(record.times[1:], values, values[1:])
        return [t for t, a, b in pairs if a < 2.5 <= b]

    asked, answered = rises(record.values["WAVE"]), rises(record.values["COPY"])
    assert len(asked) > 15
    for rise in asked[:-1]:
        after = min(t for t in answered if t > rise)
        assert after - rise < 60e-6


def words(*code):
    return b"".join(word.to_bytes(2, "little") for word in code)


def test_a_serial_pin_is_the_programs_until_it_turns_the_port_on():
    bench = uno()
    bench.pull_up("PD1", 10e3)
    # ldi r24,2; out DDRD,r24; rjmp .
    bench.program.image = Image(((0, words(0xE082, 0xB98A, 0xCFFF)),))
    bench.program.loads += 1
    bench.run(1e-3)
    assert not bench.high("PD1")


def test_a_program_that_erases_flash_past_the_end_stays_within_it():
    data = avr.MEGA328
    chip = Avr(data["core"], data["hertz"], data["analog"], data["jobs"])
    # Z = 0x8100, twice the size of the flash and a page; SPMCSR = PGERS | SELFPRGEN; spm
    code = words(0xE0E0, 0xE8F1, 0xE003, 0x9300, 0x0057, 0x95E8, 0xCFFF)
    chip.load(Image(((0, code), (0x100, b"data"))))
    while chip.run(20000) == 1:
        pass
    assert chip.peek(0x100, 4) == b"\xff" * 4 and chip.peek(0, len(code)) == code
    chip.close()


@pytest.mark.parametrize("bits", [(0x20, 0x08), (0x08, 0x20), (0x28,)])
def test_an_empty_serial_port_interrupts_in_whatever_order_it_is_set_up(bits):
    bench = uno()
    code = []
    for bit in bits:  # lds r24,UCSR0B; ori r24,bit; sts UCSR0B,r24
        code += [0x9180, 0xC1, 0x6080 | (bit & 0xF0) << 4 | bit & 15, 0x9380, 0xC1]
    vector = words(0x940C, 0x90)  # jmp 0x120
    handler = words(0xE595, 0x9390, 0xC6, 0x9518)  # ldi r25,0x55; sts UDR0,r25; reti
    bench.program.image = Image((
        (0, words(0x940C, 0x80)),  # jmp 0x100
        (0x4C, vector),
        (0x100, words(*code, 0x9478, 0xCFFF)),  # sei; rjmp .
        (0x120, handler),
    ))  # fmt: skip
    bench.program.loads += 1
    bench.run(5e-3)
    assert bench.program.received().startswith(b"UUU")
