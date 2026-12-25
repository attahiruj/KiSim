"""Debugging a program: with a client that speaks GDB's protocol, and with GDB itself."""

import os
import shutil
import socket
import subprocess
import time
from pathlib import Path

import pytest

from kisim import native
from kisim.library.mcus import avr
from kisim.logic.bench import Bench
from kisim.mcu import sketch
from kisim.mcu.firmware import Image
from kisim.mcu.gdb import Server

CHECK = Path(__file__).parents[1] / "support" / "firmware" / "check.hex"
pytestmark = pytest.mark.skipif(native.library() is None, reason="needs KiSim's compiled code")

# ldi r24,0x20; out DDRB,r24; loop: sbi PINB,5; inc r25; rjmp loop
LOOP = bytes.fromhex("80e2 84b9 1d9a 9395 fdcf")
SPIN = 4  # the address of `loop`


class Client:
    """Speaks to a Server while the simulation runs."""

    def __init__(self, bench):
        self.bench = bench
        self.socket = socket.create_connection(
            ("127.0.0.1", bench.params["program"].debugger.port), timeout=2
        )
        self.socket.setblocking(False)
        self.waiting = b""

    def send(self, text):
        self.socket.sendall(b"$%s#%02x" % (text.encode(), sum(text.encode()) % 256))

    def answer(self):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            self.bench.run(1e-4)
            try:
                self.waiting += self.socket.recv(9999)
            except BlockingIOError:
                pass
            start, end = self.waiting.find(b"$"), self.waiting.find(b"#")
            if start >= 0 and len(self.waiting) >= end + 3 > 3:
                found, self.waiting = self.waiting[start + 1 : end], self.waiting[end + 3 :]
                return found.decode()
        raise AssertionError("no answer")

    def ask(self, text):
        self.send(text)
        return self.answer()

    @property
    def pc(self):
        return int.from_bytes(bytes.fromhex(self.ask("g"))[35:39], "little")


@pytest.fixture
def bench():
    bench = Bench(avr.KIND, {"KiSim.Part": "Arduino Uno"})
    bench.pull_up("RESET", 10e3)
    bench.pull_up("PB5", 10e3)
    program = bench.params["program"]
    program.image = Image(((0, LOOP),))
    program.loads += 1
    program.debug(True)
    bench.run(1e-3)
    yield bench
    program.close()


def test_it_listens_on_this_computer_only():
    one, two = Server(), Server()
    assert one._listener.getsockname()[0] == "127.0.0.1" and one.port != two.port
    one.close()
    two.close()


def test_connecting_stops_the_chip_and_leaving_lets_it_go(bench):
    program = bench.params["program"]
    assert program.state == "Running"
    client = Client(bench)
    assert client.ask("?") == "S05"
    assert program.state.startswith("Stopped at 0x")
    before = len(bench.edges("PB5"))
    bench.run(1e-3)  # the circuit goes on, but its clock stands still
    assert len(bench.edges("PB5")) == before
    client.socket.close()
    time.sleep(0.02)
    bench.run(1e-3)
    assert program.state == "Running" and len(bench.edges("PB5")) > before


def test_breakpoints_steps_registers_and_memory(bench):
    client = Client(bench)
    assert client.ask(f"Z0,{SPIN:x},2") == "OK"
    assert client.ask("c") == "S05" and client.pc == SPIN
    counts = []
    for _ in range(3):
        assert client.ask("c") == "S05" and client.pc == SPIN
        counts.append(bytes.fromhex(client.ask("g"))[25])
    assert [b - a for a, b in zip(counts, counts[1:])] == [1, 1]
    assert client.ask("s") == "S05" and client.pc == SPIN + 2
    assert client.ask("s") == "S05" and client.pc == SPIN + 4

    registers = bytearray.fromhex(client.ask("g"))
    registers[25], registers[32], registers[33:35] = 7, 0x83, b"\xff\x04"
    assert client.ask("G" + registers.hex()) == "OK"
    assert client.ask("g") == registers.hex()
    assert client.ask("m0,a") == LOOP.hex()
    assert client.ask("M800200,2:beef") == "OK" and client.ask("m800200,3") == "beef00"
    assert client.ask("M800025,1:00") == "E01"  # a peripheral's register
    assert client.ask("M0,1:00") == "E01"  # the program
    assert client.ask("mffffff,4") == "E01"
    assert client.ask("vMustReplyEmpty") == ""

    assert client.ask(f"z0,{SPIN:x},2") == "OK"
    client.send("c")
    bench.run(2e-3)
    client.socket.sendall(b"\x03")
    assert client.answer() == "S02"


def test_too_many_breakpoints_are_refused_and_the_rest_kept(bench):
    client = Client(bench)
    answers = [client.ask(f"Z0,{2 * i + 0x100:x},2") for i in range(65)]
    assert answers == ["OK"] * 64 + ["E01"]
    assert client.ask("z0,100,2") == "OK" and client.ask(f"Z0,{SPIN:x},2") == "OK"
    assert client.ask("c") == "S05"


def test_a_reset_and_a_new_program_keep_the_breakpoints(bench):
    program = bench.params["program"]
    client = Client(bench)
    assert client.ask(f"Z0,{SPIN:x},2") == "OK"
    assert client.ask("qRcmd," + b"reset".hex()) == "OK"
    bench.run(1e-3)
    assert client.pc == 0
    program.image = Image(((0, LOOP),))
    program.loads += 1
    bench.run(1e-3)
    assert client.pc == 0 and client.ask("c") == "S05" and client.pc == SPIN


def test_turning_it_off_lets_the_chip_go_and_rubbish_does_no_harm(bench):
    program = bench.params["program"]
    client = Client(bench)
    client.socket.sendall(b"GET / HTTP/1.1\r\n\r\n$zz#00$m#6d$G00#d7$Z0,q,2#")
    assert client.ask("?") is not None
    program.debug(False)
    bench.run(1e-3)
    assert program.state == "Running" and program.debugger is None
    program.debug(True)  # the port is free again
    assert Client(bench).ask("?") == "S05"


@pytest.mark.skipif(shutil.which("avr-gdb") is None, reason="needs avr-gdb")
def test_the_real_gdb_debugs_a_sketch(tmp_path):
    if "CI" in os.environ or sketch.find_cli() is None:
        pytest.skip("needs arduino-cli")
    path = tmp_path / "count" / "count.ino"
    path.parent.mkdir()
    path.write_text(
        "volatile int count = 40;\n"
        "__attribute__((noinline)) void more(int by) {\n"
        "  count += by;\n"
        "}\n"
        "void setup() {}\n"
        "void loop() {\n"
        "  more(2);\n"
        "  delay(1);\n"
        "}\n"
    )
    bench = Bench(avr.KIND, {"KiSim.Part": "Arduino Uno"})
    bench.pull_up("RESET", 10e3)
    program = bench.params["program"]
    try:
        program.load(path)
        while program.compiling:
            program.refresh()
            time.sleep(0.01)
        assert not program.error, program.error
        program.debug(True)
        commands = [
            f"target remote 127.0.0.1:{program.debugger.port}", "monitor reset", "break more",
            "continue", "print count", "print by", "backtrace", "finish", "print count",
            "set var count = 100", "delete", "break count.ino:7", "continue", "print count",
            "stepi", "info registers pc", "detach",
        ]  # fmt: skip
        arguments = [x for command in commands for x in ("-ex", command)]
        gdb = subprocess.Popen(
            ["avr-gdb", "-nx", "-batch", str(program.symbols), *arguments],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )  # fmt: skip
        deadline = time.monotonic() + 15
        while gdb.poll() is None and time.monotonic() < deadline:
            bench.run(1e-3)
        if gdb.poll() is None:
            gdb.kill()
        said = gdb.communicate(timeout=5)[0]
        print(said)
        values = [line.split(" = ")[1] for line in said.splitlines() if line.startswith("$")]
        assert values[:3] == ["40", "2", "42"] and values[3] == "100", said
        assert "more (by=2)" in said and "count.ino:7" in said, said
        bench.run(0.02)
        assert program.state == "Running"
        made = program.symbols
    finally:
        program.close()
    assert not made.exists()


@pytest.mark.parametrize("packet", ["m0,-1", "m-1,4", "c1ffffffff", "c-1", "M0", "Gzz"])
def test_a_packet_that_makes_no_sense_is_refused(bench, packet):
    client = Client(bench)
    assert client.ask(packet) == "E01"
    assert client.ask("m0,a") == LOOP.hex()


def test_a_client_that_never_reads_is_dropped(bench):
    client = Client(bench)
    client.ask("?")
    ask = b"$m0,800#%02x" % (sum(b"m0,800") % 256)
    started = time.monotonic()
    try:
        for _ in range(3000):
            client.socket.sendall(ask * 20)
            bench.run(1e-5)
    except (OSError, BlockingIOError):
        pass
    for _ in range(50):
        bench.run(1e-5)
        time.sleep(0.01)
    assert time.monotonic() - started < 8
