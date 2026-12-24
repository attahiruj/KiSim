"""What a simulated processor offers KiSim, whatever its make. A new make of microcontroller, on
another simulator, is a new subclass; everything else, from pins to the serial monitor, is shared.
"""

from __future__ import annotations

from collections.abc import Iterable

from kisim.mcu.firmware import Image

# Why run() came back
REACHED, PIN_CHANGED, CRASHED = 0, 1, -1


class CpuError(Exception):
    """This computer cannot run it, in words for the user."""


class Cpu:
    """Made without a program. Time is counted in clock cycles since then, through resets."""

    hertz: float

    def load(self, image: Image) -> None:
        raise NotImplementedError

    def reset(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        """Free it."""

    @property
    def cycles(self) -> int:
        raise NotImplementedError

    def run(self, until: int) -> int:
        """Run up to cycle `until`, or to just after the first instruction that changes what a
        pin does. REACHED, PIN_CHANGED or CRASHED."""
        raise NotImplementedError

    def changed_pins(self) -> Iterable[tuple[str, bool | None, bool]]:
        """Each pin that does something else than at the last call: its name, whether it is
        driven high or low, or None if it is an input, and whether its pull-up is on."""
        raise NotImplementedError

    def sense(self, pin: str, high: bool, volts: float) -> None:
        """What a pin is at, for run() to read."""
        raise NotImplementedError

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
