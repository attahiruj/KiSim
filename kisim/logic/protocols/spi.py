"""SPI, as the device that answers.

While its select pin is low, a byte goes each way at once, highest bit first: each side takes a bit
as the clock rises and puts out the next as it falls. That is SPI mode 0. In mode 3 the clock rests
high, and the same edges do the same, so one device does both.
"""

from __future__ import annotations

from typing import Protocol

from kisim.logic.model import Pin


class SpiDevice(Protocol):
    def select(self) -> int | None:
        """Its select pin went low. The byte to send during the first one received, or None to
        let go of the output."""

    def exchange(self, byte: int) -> int | None:
        """It received a byte. What to send during the next, or None."""

    def deselect(self) -> None:
        """Its select pin went high."""


class SpiTarget:
    def __init__(self, select: Pin, clock: Pin, data_in: Pin | None, data_out: Pin,
                 device: SpiDevice):  # fmt: skip
        """A device that only sends has no `data_in`."""
        self._clock, self._in, self._out, self._device = clock, data_in, data_out, device
        self._selected = False
        self._count = self._received = 0
        self._sending: int | None = None
        select.watch(self._on_select)
        clock.watch(self._on_clock)
        if select.connected and not select.high:
            self._on_select(False)

    def _on_select(self, high: bool) -> None:
        if high == (not self._selected):
            return
        self._selected = not high
        self._count = self._received = 0
        if high:
            self._out.release()
            self._device.deselect()
        else:
            self._sending = self._device.select()
            self._put()

    def _on_clock(self, high: bool) -> None:
        if not self._selected:
            return
        if high:
            self._received = self._received << 1 | (self._in is not None and self._in.high)
            self._count += 1
            if self._count == 8:
                self._sending = self._device.exchange(self._received & 0xFF)
                self._count = self._received = 0
        else:
            self._put()

    def _put(self) -> None:
        if self._sending is None:
            self._out.release()
        else:
            self._out.drive(bool(self._sending >> (7 - self._count) & 1))
