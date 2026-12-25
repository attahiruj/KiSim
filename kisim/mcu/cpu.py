"""What a simulated processor offers KiSim, whatever its make. A new make of microcontroller, on
another simulator, is a new subclass; everything else, from pins to the serial monitor, is shared.
"""

from __future__ import annotations

from collections.abc import Iterable

from kisim.mcu.firmware import Image

# Why run() came back
REACHED, PIN_CHANGED, BYTE_SENT, STOPPED, CRASHED = 0, 1, 2, 3, -1


class CpuError(Exception):
    """This computer cannot run it, in words for the user."""


class Cpu:
    """Made without a program. Time is counted in clock cycles since then, through resets."""

    hertz: float
    timed_pins: frozenset[str] = frozenset()  # those edge() is wanted for, as serial inputs are

    def load(self, image: Image) -> None:
        raise NotImplementedError

    def leave_alone(self, pins: Iterable[str]) -> None:
        """These pins have nothing on them. It need not say what it does with them, and reads
        them as what it does itself."""

    def reset(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        """Free it."""

    @property
    def cycles(self) -> int:
        raise NotImplementedError

    def run(self, until: int) -> int:
        """Run up to cycle `until`, or to just after the first instruction that changes what a
        pin does, or sends a whole byte. REACHED, PIN_CHANGED, BYTE_SENT, STOPPED
        for a debugger, or CRASHED."""
        raise NotImplementedError

    def changed_pins(self) -> Iterable[tuple[str, bool | None, bool]]:
        """Each pin that does something else than at the last call: its name, whether it is
        driven high or low, or None if it is an input, and whether its pull-up is on."""
        raise NotImplementedError

    def sense(self, pin: str, high: bool, volts: float) -> None:
        """What a pin is at, for run() to read."""
        raise NotImplementedError

    def edge(self, pin: str, high: bool, cycle: int) -> None:
        """One of `timed_pins` turned high or low at a cycle that may have passed: a processor
        may be ahead of another one, by up to the scheduler's APART."""

    # Optional: sending whole bytes, see kisim.logic.whole_bytes
    i2c_pins: tuple[str, str] | None = None  # data and clock, if it can
    spi_pins: tuple[str, str, str] | None = None  # clock, output and input, if it can

    def send_whole(self, i2c: bool, spi: bool) -> None:
        """Which of the two may stop run() with BYTE_SENT, rather than use pins, for each byte."""

    def whole_byte(self) -> tuple[bool, int]:
        """After BYTE_SENT: whether it went over SPI, and the byte."""
        raise NotImplementedError

    def answer(self, byte: int) -> None:
        """What came back over SPI meanwhile, before the next run()."""

    # Optional: being debugged, see kisim.mcu.gdb. While stopped, run() only lets time pass, as
    # a real chip's clock stands still while the circuit around it goes on

    def break_at(self, addresses: Iterable[int]) -> bool:
        """Stop before the instructions at these addresses, and no others. False if too many."""
        return False

    def halt(self) -> None:
        """Stop where it is."""

    @property
    def halted(self) -> bool:
        return False

    def go(self, step: bool = False) -> None:
        """Carry on, or only for one instruction."""

    def registers(self) -> bytes:
        """All of them, in GDB's order for this processor."""
        return b""

    def set_registers(self, data: bytes) -> None:
        """All of them at once, as registers() gives them."""

    def peek(self, address: int, size: int) -> bytes:
        """Memory by GDB's addresses. Shorter, or empty, where there is none."""
        return b""

    def poke(self, address: int, data: bytes) -> bool:
        """Write to memory. Whether it could."""
        return False

    def power(self, supply: float, reference: float) -> None:
        """The volts of its supply, and of its analog reference pin."""

    def receive(self, data: bytes) -> int:
        """Bytes for its serial port. Returns how many it took."""
        return 0

    def sent(self) -> bytes:
        """What its serial port sent since the last call."""
        return b""

    def where(self) -> str:
        """Where the program is, to say where it crashed."""
        return ""
