"""Buses that need no pins: where only KiSim's own devices listen to a processor's I2C or SPI port,
it hands each byte over whole. The devices do the same at the same times, and a display's thousands
of clock pulses a second cost next to nothing.

These say which devices those are, or None if the pins are needed, such as when a scope watches one,
another processor is on the bus, or something of the circuit's own.
"""

from __future__ import annotations

from kisim.logic.model import Pin
from kisim.logic.protocols.i2c import I2cTarget
from kisim.logic.protocols.spi import SpiTarget


def i2c_devices(data: Pin, clock: Pin) -> list[I2cTarget] | None:
    if not data.peers or not clock.peers or len(data.peers) != len(clock.peers):
        return None
    found = []
    for pin in data.peers:
        device = pin.device
        if not isinstance(device, I2cTarget):
            return None
        if not any(device.reads(pin, other) for other in clock.peers):
            return None
        found.append(device)
    return found


def spi_devices(clock: Pin, out: Pin, back: Pin) -> list[SpiTarget] | None:
    """`out` is the controller's output, and `back` its input."""
    if not clock.peers or out.peers is None or back.peers is None:
        return None
    found = [pin.device for pin in clock.peers]
    for pin, device in zip(clock.peers, found):
        if not isinstance(device, SpiTarget) or not device.reads(pin, out.peers):
            return None
    if any(pin.device not in found for pin in (*out.peers, *back.peers)):
        return None
    return found
