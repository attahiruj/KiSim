"""Microchip's AVR microcontrollers, and the Arduino boards with one: the Uno and the Nano.

The boards run from their own USB supply, so their 5V and 3V3 pins give power. VIN does nothing.
The serial port works in KiSim's window for the part, not on its pins yet.
"""

from __future__ import annotations

from kisim.library.mcus.mcu import Mcu
from kisim.library.variant import Variant
from kisim.mcu import avr

LIB = "MCU_Microchip_ATmega"
MODULE = "MCU_Module"

# The ATmega328P's own pins. The analog channel of each is below
_PORTS = tuple(
    (f"P{port}{bit}",) for port, bits in (("B", 6), ("C", 6), ("D", 8)) for bit in range(bits)
)
MEGA328 = {
    "core": "atmega328p", "flash": 32 * 1024, "architecture": 5, "hertz": 16e6,
    "analog": {**{f"PC{i}": i for i in range(6)}, "ADC6": 6, "ADC7": 7},
}  # fmt: skip


def _arduino(more: tuple = ()) -> tuple:
    """The pins of an Arduino board with an ATmega328P: D0 to D13 and A0 to A5, and `more`."""
    also = {0: "RX", 1: "TX"}
    pins = []
    for i in range(14):
        port = f"PD{i}" if i < 8 else f"PB{i - 8}"
        names = (f"D{i}/{also[i]}",) if i in also else (f"D{i}",)
        pins.append((port, *names))
    pins += [
        (f"PC{i}", f"A{i}", *((f"{('SDA', 'SCL')[i - 4]}/A{i}",) if i > 3 else ()))
        for i in range(6)
    ]
    return (*pins, *more, ("RESET", "~{RESET}"), ("AREF",))


_BOARD = {**MEGA328, "maybe": (), "supply": 5.0}


class AvrFamily(Mcu):
    role = "avr"
    supply_pin = ("VCC", "AVCC", "+5V", "5V")
    variants = (
        Variant(
            "ATmega328P",
            {f"{LIB}:ATmega328{p}-{package}" for p in ("P", "") for package in ("P", "A", "M", "MM")},
            pins=(*_PORTS, ("PB6", "XTAL1/PB6"), ("PB7", "XTAL2/PB7"),
                  ("RESET", "~{RESET}/PC6"), ("AREF",)),
            maybe=(("ADC6",), ("ADC7",)), supply=None, feeds=(), **MEGA328,
        ),
        Variant(
            "Arduino Uno", {f"{MODULE}:Arduino_UNO_R3", f"{MODULE}:Arduino_UNO_R2"},
            pins=_arduino(), feeds=((("3V3",), 3.3), (("IOREF",), 5.0)), **_BOARD,
        ),
        Variant(
            "Arduino Nano", {f"{MODULE}:Arduino_Nano_v3.x", f"{MODULE}:Arduino_Nano_v2.x"},
            pins=_arduino((("ADC6", "A6"), ("ADC7", "A7"))), feeds=((("3V3",), 3.3),), **_BOARD,
        ),
    )  # fmt: skip

    def supply_amps(self, params):
        return 10e-3  # running at 16 MHz and 5 V

    def cpu(self, variant, hertz):
        return avr.Avr(variant["core"], hertz, variant["analog"])

    def check(self, variant, image):
        avr.check(image, variant["flash"], variant["architecture"])


KIND = AvrFamily()
