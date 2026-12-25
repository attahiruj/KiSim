"""I2C, as the device that answers.

The bus has two lines that every device can only pull low, so it needs a resistor from each to the
supply. Data changes while the clock is low; data that changes while it is high is a start (it
falls) or a stop (it rises). Bytes go highest bit first, each followed by a bit low to acknowledge
it. The first after a start is the address, and whether the controller reads (1) or writes (0).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from kisim.logic.model import Model, Pin

SPIKE = 50e-9  # seconds; a device sees nothing shorter, nor data that changes along with the clock


class I2cDevice(Protocol):
    def begin(self, reading: bool) -> bool:
        """The controller called this address. Whether to answer."""

    def receive(self, byte: int) -> bool:
        """It wrote a byte. Whether to acknowledge it."""

    def send(self) -> int:
        """The next byte, for it to read."""

    def end(self) -> None:
        """It is done, or starts anew."""


def _only(pin: Pin) -> bool:
    return len(pin._watchers) == 1


class I2cTarget:
    def __init__(
        self, model: Model, data: Pin, clock: Pin, address: Callable[[], int], device: I2cDevice
    ):
        """`address` gives the 7-bit address, and is asked at every start, as pins may set it."""
        self._model = model
        self._data, self._clock, self._address, self._device = data, clock, address, device
        self._turn = False  # after this byte, the device sends
        self._listening = False  # to the bits of a byte, or sending them
        self._called = False  # by its address
        self._first = False  # this byte is the address
        self._sending = False
        self._count = self._byte = 0  # clock pulses since the byte began, and its bits
        self._acknowledged = False
        self._clocked = False  # the clock moved since data last did
        data.device = clock.device = self
        data.watch(self._on_data)
        clock.watch(self._on_clock)

    def reads(self, data: Pin, clock: Pin) -> bool:
        """Whether these pins, on some net each, are its own and nothing else follows them."""
        return self._data is data and self._clock is clock and _only(data) and _only(clock)

    def take(self, byte: int) -> None:
        """The controller sent all eight bits at once. The clock is low, as after the eighth."""
        if self._listening and not self._sending:
            self._clocked = True
            self._byte, self._count = byte, 8
            self._complete()

    def _on_data(self, high: bool) -> None:
        if self._clock.high:
            self._clocked = False
            self._model.after(SPIKE, lambda: self._start_or_stop(high))

    def _start_or_stop(self, high: bool) -> None:
        if self._clocked or self._data.high != high:
            return
        if self._called:
            self._called = False
            self._device.end()
        self._listening = self._first = not high
        self._sending = False
        self._count = self._byte = 0
        self._data.release()

    def _on_clock(self, high: bool) -> None:
        self._clocked = True
        if not self._listening:
            return
        if high:
            if self._count < 8 and not self._sending:
                self._byte = self._byte << 1 | self._data.high
            elif self._count == 8 and self._sending:
                self._acknowledged = not self._data.high
            self._count += 1
        elif self._count == 8:
            self._complete()
        elif self._count >= 9:
            self._next()
        elif self._sending:
            self._put()

    def _complete(self) -> None:
        """Eight bits have passed. The ninth is the receiver's."""
        if self._sending:
            self._data.release()
            return
        if self._first:
            self._first = False
            reading = bool(self._byte & 1)
            self._called = self._byte >> 1 == self._address() and self._device.begin(reading)
            self._listening = self._called
            answer = self._called
            self._turn = reading
        else:
            answer = self._device.receive(self._byte)
            self._turn = False
        if answer:
            self._data.drive(False)

    def _next(self) -> None:
        self._count = self._byte = 0
        self._data.release()
        if self._sending and not self._acknowledged:
            self._listening = False  # the controller has read enough
            return
        self._sending = self._sending or self._turn
        if self._sending:
            self._byte = self._device.send() & 0xFF
            self._put()

    def _put(self) -> None:
        if self._byte >> (7 - self._count) & 1:
            self._data.release()
        else:
            self._data.drive(False)
