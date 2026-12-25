"""1-Wire, as the device that answers.

One line, which everything can only pull low, so it needs a resistor to the supply, such as 4k7.
The controller resets it by holding it low for 480 us, and every device answers with a pulse. Then
each bit is a time slot, which the controller starts by pulling the line low: to write 0 it holds
it for most of the slot, and to write 1 lets go at once; to read, it lets go at once and the device
holds the line low for a 0. Bytes go lowest bit first.

Every device has a 64-bit number of its own, its ROM: the family, a serial number and a checksum.
After a reset the controller first says which device it means, or searches for all there are.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Protocol

from kisim.logic.model import Model, Pin

# Seconds
RESET = 440e-6  # low at least this long; the standard's 480 us, less what a slow edge takes off
WAIT, PRESENCE = 30e-6, 120e-6  # from being let go to answering, and for how long
SAMPLE = 30e-6  # from the start of a slot to where the device takes a bit
HOLD = 30e-6  # and how long it holds the line low for a 0

# What the controller says after a reset
READ_ROM, MATCH_ROM, SKIP_ROM, SEARCH_ROM, ALARM_SEARCH = 0x33, 0x55, 0xCC, 0xF0, 0xEC


def crc8(data: Iterable[int]) -> int:
    """The checksum of 1-Wire devices."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ (0x8C if crc & 1 else 0)
    return crc


def rom(family: int, serial: int) -> bytes:
    """A device's own number, from its family code and 48-bit serial number."""
    body = bytes([family, *serial.to_bytes(6, "little")])
    return body + bytes([crc8(body)])


class OneWireDevice(Protocol):
    def command(self, byte: int) -> Iterable[int] | int | Callable[[], bool] | None:
        """The controller chose this device and gave a command. Returns what comes next: the
        bytes to send, how many bytes to take, which then go to write(), or what gives each bit
        to read from now on, such as whether it is ready. None if nothing."""

    def write(self, data: bytes) -> None:
        """The bytes that command() asked for."""

    def alarmed(self) -> bool:
        """Whether it answers a search for devices with an alarm."""


class OneWireTarget:
    def __init__(self, model: Model, line: Pin, rom: bytes, device: OneWireDevice):
        self._model, self._line, self._rom, self._device = model, line, rom, device
        self._rom_bits = [byte >> i & 1 for byte in rom for i in range(8)]
        self._fell = 0.0  # when the line last went low
        self._own = False  # this device holds it low
        self._sampling = None  # the event that takes a written bit
        self._state = self._ignore
        self._sends: Callable[[], int] | None = None  # gives the bits to read, while it sends
        self._taken: list[int] = []  # bits written so far
        line.watch(self._on_line)

    # --- Time slots

    def _on_line(self, high: bool) -> None:
        now = self._model.now
        if high:
            if not self._own and now - self._fell >= RESET:
                self._reset()
            return
        self._fell = now
        if self._own:
            return
        if self._sends is not None:
            if not self._sends():
                self._hold(HOLD)
        elif self._state != self._ignore:
            self._sampling = self._model.after(SAMPLE, lambda: self._state(self._line.high))

    def _hold(self, seconds: float) -> None:
        self._own = True
        self._line.drive(False)
        self._model.after(seconds, self._let_go)

    def _let_go(self) -> None:
        self._line.release()
        # Its own rising edge comes at this same moment, and is no reset
        self._model.after(1e-6, lambda: setattr(self, "_own", False))

    def _reset(self) -> None:
        if self._sampling is not None:
            self._sampling.cancel()
        self._sends, self._taken = None, []
        self._state = self._ignore
        self._model.after(WAIT, lambda: self._hold(PRESENCE))
        self._model.after(WAIT + PRESENCE, lambda: self._expect(self._rom_command))

    # --- What the bits mean

    def _ignore(self, bit: int) -> None:
        """Not this device's turn, until the next reset."""

    def _stop(self) -> None:
        self._sends, self._state = None, self._ignore

    def _expect(self, then: Callable[[bytes], None], count: int = 1) -> None:
        """Take `count` bytes."""
        self._sends, self._taken = None, []

        def take(bit: int) -> None:
            self._taken.append(bit)
            if len(self._taken) == 8 * count:
                bits = self._taken
                then(bytes(
                    sum(b << i for i, b in enumerate(bits[n : n + 8]))
                    for n in range(0, len(bits), 8)
                ))  # fmt: skip

        self._state = take

    def _send(self, data: Iterable[int]) -> None:
        """Give these bytes to read, then ones, as nothing holds the line low."""
        bits = iter([byte >> i & 1 for byte in data for i in range(8)])
        self._sends = lambda: next(bits, 1)

    def _rom_command(self, data: bytes) -> None:
        command = data[0]
        self._stop()
        if command == SKIP_ROM:
            self._expect(self._function)
        elif command == READ_ROM:
            self._sends = self._rom_then_command().__next__
        elif command == MATCH_ROM:
            self._expect(self._match, 8)
        elif command == SEARCH_ROM or (command == ALARM_SEARCH and self._device.alarmed()):
            self._search(0)

    def _rom_then_command(self):
        """Its number, bit by bit, and with the last bit get ready for a command."""
        for sent, bit in enumerate(self._rom_bits, 1):
            if sent == len(self._rom_bits):
                self._expect(self._function)
            yield bit

    def _match(self, data: bytes) -> None:
        self._stop()
        if data == self._rom:
            self._expect(self._function)

    def _search(self, place: int) -> None:
        """Send a bit of the number, then its opposite. All devices do so at once, so where they
        differ the controller reads 0 twice. It answers with the bit it goes on with."""
        if place == len(self._rom_bits):
            self._expect(self._function)
            return
        bit = self._rom_bits[place]
        answers = iter((bit, 1 - bit))

        def sends() -> int:
            value = next(answers)
            if value == 1 - bit:
                self._sends = None
            return value

        def chosen(way: int) -> None:
            if way == bit:
                self._search(place + 1)
            else:
                self._stop()

        self._sends, self._state = sends, chosen

    def _function(self, data: bytes) -> None:
        self._stop()
        then = self._device.command(data[0])
        if callable(then):
            self._sends = then
        elif isinstance(then, int):
            self._expect(self._written, then)
        elif then is not None:
            self._send(then)

    def _written(self, data: bytes) -> None:
        self._stop()
        self._device.write(data)
