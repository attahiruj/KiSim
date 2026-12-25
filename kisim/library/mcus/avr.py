"""Microchip's AVR microcontrollers, and the Arduino boards with one: the Uno and the Nano.

The boards run from their own USB supply, so their 5V and 3V3 pins give power. VIN does nothing.
The serial port works both in KiSim's window for the part and on its pins.
"""

from __future__ import annotations

from kisim.library.mcus.mcu import Mcu
from kisim.library.variant import Variant
from kisim.mcu import avr, sketch

LIB = "MCU_Microchip_ATmega"
MODULE = "MCU_Module"

# The ATmega328P's own pins. The analog channel of each is below
_PORTS = tuple(
    (f"P{port}{bit}",) for port, bits in (("B", 6), ("C", 6), ("D", 8)) for bit in range(bits)
)
MEGA328 = {
    "core": "atmega328p", "flash": 32 * 1024, "architecture": 5, "hertz": 16e6,
    "analog": {**{f"PC{i}": i for i in range(6)}, "ADC6": 6, "ADC7": 7},
    "jobs": {"SDA": "PC4", "SCL": "PC5", "SCK": "PB5", "MOSI": "PB3", "MISO": "PB4",
             "RXD0": "PD0", "TXD0": "PD1"},
    "board": "arduino:avr:uno",  # what the Arduino IDE compiles a sketch for
}  # fmt: skip

# The ATtiny85 has no I2C, SPI or serial port as such. Programs move its pins themselves, or with
# its USI, which simavr does. The Arduino IDE knows it only with someone else's boards added
TINY85 = {
    "core": "attiny85", "flash": 8 * 1024, "architecture": 25, "hertz": 8e6,
    "analog": {"PB2": 1, "PB4": 2, "PB3": 3}, "jobs": {}, "board": None,
}  # fmt: skip
MEGA2560 = {
    "core": "atmega2560", "flash": 256 * 1024, "architecture": 6, "hertz": 16e6,
    "analog": {**{f"PF{i}": i for i in range(8)}, **{f"PK{i}": 8 + i for i in range(8)}},
    "jobs": {"SDA": "PD1", "SCL": "PD0", "SCK": "PB1", "MOSI": "PB2", "MISO": "PB3",
             "RXD0": "PE0", "TXD0": "PE1", "RXD1": "PD2", "TXD1": "PD3",
             "RXD2": "PH0", "TXD2": "PH1", "RXD3": "PJ0", "TXD3": "PJ1"},
    "board": "arduino:avr:mega",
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
    thresholds = (0.3, 0.6)  # so that a 5 V chip hears a 3.3 V one, as real ones do
    variants = (
        Variant(
            "ATmega328P",
            {f"{LIB}:ATmega328{p}-{package}" for p in ("P", "") for package in ("P", "A", "M", "MM")},
            pins=(*_PORTS, ("PB6", "XTAL1/PB6"), ("PB7", "XTAL2/PB7"),
                  ("RESET", "~{RESET}/PC6"), ("AREF",)),
            maybe=(("ADC6",), ("ADC7",)), supply=None, feeds=(), **MEGA328,
        ),
        Variant(
            "ATtiny85",
            {f"MCU_Microchip_ATtiny:ATtiny85{s}" for s in
             ("-20M", "-20P", "-20S", "V-10M", "V-10P", "V-10S")},
            pins=(("PB0", "AREF/PB0"), ("PB1",), ("PB2",), ("PB3", "XTAL1/PB3"),
                  ("PB4", "XTAL2/PB4"), ("RESET", "~{RESET}/PB5")),
            maybe=(), supply=None, feeds=(), **TINY85,
        ),
        Variant(
            "ATmega2560", {f"{LIB}:ATmega2560{s}" for s in ("-16A", "-16C", "V-8A", "V-8C")},
            pins=(*((f"P{port}{bit}",) for port in "ABCDEFGHJKL"
                    for bit in range(6 if port == "G" else 8)),
                  ("RESET", "~{RESET}"), ("AREF",)),
            maybe=(), supply=None, feeds=(), **MEGA2560,
        ),
        Variant(
            "Arduino Uno", {f"{MODULE}:Arduino_UNO_R3", f"{MODULE}:Arduino_UNO_R2"},
            pins=_arduino(), feeds=((("3V3",), 3.3), (("IOREF",), 5.0)), **_BOARD,
        ),
        Variant(
            "Arduino Nano", {f"{MODULE}:Arduino_Nano_v3.x", f"{MODULE}:Arduino_Nano_v2.x"},
            pins=_arduino((("ADC6", "A6"), ("ADC7", "A7"))), feeds=((("3V3",), 3.3),),
            **{**_BOARD, "board": "arduino:avr:nano"},
        ),
    )  # fmt: skip

    def supply_amps(self, params):
        return 10e-3  # running at 16 MHz and 5 V

    def cpu(self, variant, hertz):
        return avr.Avr(variant["core"], hertz, variant["analog"], variant["jobs"])

    def compiler(self, variant, hertz, path):
        if variant["board"] is None:
            return super().compiler(variant, hertz, path)
        clock = {} if hertz == variant["hertz"] else {"build.f_cpu": f"{round(hertz)}L"}
        return sketch.Build(path, variant["board"], clock)

    def check(self, variant, image):
        avr.check(image, variant["flash"], variant["architecture"])


KIND = AvrFamily()
