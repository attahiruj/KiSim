"""Lets GDB debug the program in a simulated microcontroller, over GDB's own remote protocol.

A Server listens on this computer only. The simulation serves it, in its own thread, as the
processor can be looked at only between two stretches of its run. So while KiSim is paused, GDB
waits for its answers.
"""

from __future__ import annotations

import os
import select
import socket
import time

from kisim.mcu.cpu import Cpu

PORT = 1234  # and the next ones, for more microcontrollers
PORTS = 20
LOOK_EVERY = 0.01  # seconds between looks at the connection
PATIENCE = 0.5  # seconds for GDB to take an answer, as the simulation waits meanwhile
LINGER = 0.002  # seconds to wait for GDB's next question, as it asks many in a row
MOST = 0.05  # seconds to go on answering before the circuit has its turn
MOST_BYTES = 0x1000  # in a packet
STOPPED, INTERRUPTED = "S05", "S02"  # signals: a trap, and Ctrl+C


class Server:
    def __init__(self):
        """Raises OSError if no port is free."""
        self._listener = _listen()
        self.port: int = self._listener.getsockname()[1]
        self._peer: socket.socket | None = None
        self._cpu: Cpu | None = None
        self._received = b""
        self._breaks: set[int] = set()
        self._running = True  # as far as GDB knows
        self._looked = 0.0
        self.resets = 0  # goes up at each "monitor reset"

    def close(self) -> None:
        """From any thread. The simulation then lets the processor go."""
        for each in (self._listener, self._peer):
            if each is not None:
                each.close()

    def serve(self, cpu: Cpu) -> None:
        """Answer what GDB asked about `cpu`, and tell it if it stopped. Call it often."""
        if cpu is not self._cpu:  # a new program, or a restart
            self._cpu = cpu
            cpu.break_at(self._breaks)
            if not self._running:
                cpu.halt()
        now = time.monotonic()
        if self._running and self._peer is not None and cpu.halted:
            self._running = False
            self._send(STOPPED)
        elif now - self._looked < LOOK_EVERY:
            return
        try:
            if self._peer is None and not self._accept():
                return
            while time.monotonic() - now < MOST and select.select([self._peer], [], [], LINGER)[0]:
                data = self._peer.recv(MOST_BYTES)
                if not data:
                    self._leave()
                    return
                self._received += data
                self._answer_all()
                if self._peer is None:
                    return
        except (OSError, ValueError):  # it went away, or close() did it
            self._leave()
        finally:
            self._looked = time.monotonic()

    # --- Inside

    def _accept(self) -> bool:
        try:
            self._peer, _ = self._listener.accept()
        except BlockingIOError:
            return False
        self._peer.settimeout(PATIENCE)
        self._peer.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._received = b""
        self._cpu.halt()  # as GDB expects of whatever it connects to
        self._running = False
        return True

    def _leave(self) -> None:
        peer, self._peer = self._peer, None
        if peer is not None:
            peer.close()
        self._breaks.clear()
        self._cpu.break_at(())
        self._running = True
        if self._cpu.halted:
            self._cpu.go()

    def _send(self, text: str) -> None:
        if self._peer is not None:
            data = text.encode("latin-1")
            try:
                self._peer.sendall(b"$%s#%02x" % (data, sum(data) % 256))
            except OSError:
                self._leave()

    def _answer_all(self) -> None:
        while self._received and self._peer is not None:
            first = self._received[:1]
            if first == b"\x03":  # Ctrl+C
                self._received = self._received[1:]
                if self._running:
                    self._cpu.halt()
                    self._running = False
                    self._send(INTERRUPTED)
                continue
            if first != b"$":  # an acknowledgement
                self._received = self._received[1:]
                continue
            end = self._received.find(b"#")
            if end < 0 or len(self._received) < end + 3:
                if len(self._received) > 4 * MOST_BYTES:
                    self._received = b""  # not GDB
                return  # the rest is still to come
            packet, check = self._received[1:end], self._received[end + 1 : end + 3]
            self._received = self._received[end + 3 :]
            if check.lower() != b"%02x" % (sum(packet) % 256):
                self._peer.sendall(b"-")
                continue
            self._peer.sendall(b"+")
            try:
                answer = self._answer(packet.decode("latin-1"))
            except (ValueError, IndexError, OverflowError):
                answer = "E01"
            if answer is not None:
                self._send(answer)

    def _answer(self, packet: str) -> str | None:
        """What to say to a packet: "" to one it does not know, None to say nothing yet."""
        cpu, kind, rest = self._cpu, packet[:1], packet[1:]
        if kind == "?":
            return STOPPED
        if kind == "g":
            return cpu.registers().hex()
        if kind == "G":
            cpu.set_registers(_as_long(bytes.fromhex(rest), cpu.registers()))
            return "OK"
        if kind == "m":
            address, size = (int(n, 16) for n in rest.split(","))
            if address < 0 or size < 0:
                return "E01"
            return cpu.peek(address, min(size, MOST_BYTES // 2)).hex() or "E01"
        if kind == "M":
            where, data = rest.split(":")
            return "OK" if cpu.poke(int(where.split(",")[0], 16), bytes.fromhex(data)) else "E01"
        if kind in "Zz" and rest[:2] in ("0,", "1,"):  # a breakpoint, of either sort
            address = int(rest.split(",")[1], 16)
            wanted = self._breaks | {address} if kind == "Z" else self._breaks - {address}
            if not cpu.break_at(wanted):
                return "E01"
            self._breaks = wanted
            return "OK"
        if kind in ("c", "s"):
            if rest:
                registers = cpu.registers()
                cpu.set_registers(registers[:-4] + int(rest, 16).to_bytes(4, "little"))
            self._running = True
            cpu.go(step=kind == "s")
            return None
        if kind == "H":
            return "OK"
        if kind == "D":
            self._send("OK")
            self._leave()
            return None
        if kind == "k":
            self._leave()
            return None
        if packet.startswith("qSupported"):
            return f"PacketSize={MOST_BYTES:x}"
        if packet == "qAttached":
            return "1"  # so that GDB leaves the program running when it goes
        if packet.startswith("qRcmd,"):
            command = bytes.fromhex(packet[6:]).decode("latin-1").strip()
            if command == "reset":
                self.resets += 1
                return "OK"
            return b"KiSim knows only: monitor reset\n".hex()
        return ""


def _as_long(data: bytes, whole: bytes) -> bytes:
    if len(data) != len(whole):
        raise ValueError("not all the registers")
    return data


def _listen() -> socket.socket:
    for port in range(PORT, PORT + PORTS):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if os.name == "posix":  # elsewhere it would share a port that another program has
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", port))
            listener.listen(1)
            listener.setblocking(False)
            return listener
        except OSError as error:
            listener.close()
            failed = error
    raise failed
