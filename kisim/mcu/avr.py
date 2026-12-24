"""AVR microcontrollers, such as the Arduino Uno's ATmega328P, on simavr. See native/avr.c."""

from __future__ import annotations

import ctypes

from kisim import native
from kisim.mcu.cpu import Cpu, CpuError
from kisim.mcu.firmware import MACHINES, FirmwareError, Image

PORTS, ANALOG = 12, 16  # as in native/avr.c
ELF_AVR = 83
ELF_ARCHITECTURE = 0x7F  # the bits of an ELF file's flags that say which AVR instructions it uses


def check(image: Image, flash: int, architecture: int) -> None:
    if image.machine not in (None, ELF_AVR):
        made_for = MACHINES.get(image.machine, "another")
        raise FirmwareError(f"it was built for {made_for} processor, and this is an AVR")
    if image.machine and image.flags & ELF_ARCHITECTURE != architecture:
        raise FirmwareError("it was built for another AVR chip")
    image.check(flash)


def _library() -> ctypes.CDLL:
    lib = native.library()
    if lib is None:
        raise CpuError(
            "KiSim has no compiled code for this computer, which microcontrollers need."
            " See docs/microcontrollers.md"
        )
    pointer = ctypes.c_void_p
    lib.kisim_avr_new.restype = pointer
    lib.kisim_avr_new.argtypes = [ctypes.c_char_p, ctypes.c_uint32]
    lib.kisim_avr_free.argtypes = lib.kisim_avr_reset.argtypes = [pointer]
    lib.kisim_avr_load.argtypes = [pointer, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32]
    lib.kisim_avr_cycle.restype = ctypes.c_uint64
    lib.kisim_avr_cycle.argtypes = lib.kisim_avr_pc.argtypes = [pointer]
    lib.kisim_avr_pc.restype = ctypes.c_uint32
    lib.kisim_avr_pins.restype = ctypes.POINTER(ctypes.c_uint8 * (PORTS * 2))
    lib.kisim_avr_pins.argtypes = [pointer]
    lib.kisim_avr_serial_in.argtypes = [pointer, ctypes.c_char_p, ctypes.c_uint]
    lib.kisim_avr_serial_out.argtypes = [pointer, ctypes.c_char_p, ctypes.c_uint]
    lib.kisim_avr_run.argtypes = [
        pointer, ctypes.c_uint64, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint,
    ]  # fmt: skip
    return lib


class Avr(Cpu):
    def __init__(self, core: str, hertz: float, analog: dict[str, int]):
        """`core` is simavr's name for the chip, and `analog` the ADC channel of each pin that
        has one. Pins are named as in datasheets, such as PB5."""
        self._chip = None
        self._lib = _library()
        self.hertz = hertz
        self._analog = analog
        self._chip = self._lib.kisim_avr_new(core.encode(), round(hertz))
        if not self._chip:
            raise CpuError(f"KiSim's compiled code has no {core}")
        self._pins = self._lib.kisim_avr_pins(self._chip).contents
        self._told = bytes(PORTS * 2)
        self._levels = bytearray(PORTS)
        self._millivolts = (ctypes.c_uint16 * ANALOG)()
        self._supply = self._reference = 5000
        self._buffer = ctypes.create_string_buffer(65536)

    def load(self, image):
        for address, data in image.chunks:
            if self._lib.kisim_avr_load(self._chip, data, len(data), address):
                raise CpuError("the program does not fit")

    def reset(self):
        self._lib.kisim_avr_reset(self._chip)

    def close(self):
        chip, self._chip = self._chip, None
        if chip:
            self._lib.kisim_avr_free(chip)

    __del__ = close

    @property
    def cycles(self):
        return self._lib.kisim_avr_cycle(self._chip)

    def run(self, until):
        return self._lib.kisim_avr_run(
            self._chip, until, bytes(self._levels), self._millivolts,
            self._supply, self._reference,
        )  # fmt: skip

    def changed_pins(self):
        now, before = bytes(self._pins), self._told
        self._told = now
        for port in range(PORTS):
            outputs, values = now[2 * port], now[2 * port + 1]
            changed = (outputs ^ before[2 * port]) | (values ^ before[2 * port + 1])
            for bit in range(8):
                mask = 1 << bit
                if changed & mask:
                    name, high = f"P{chr(65 + port)}{bit}", bool(values & mask)
                    yield (name, high, False) if outputs & mask else (name, None, high)

    def sense(self, pin, high, volts):
        channel = self._analog.get(pin)
        if channel is not None:
            self._millivolts[channel] = min(max(round(volts * 1000), 0), 65535)
        if pin[0] == "P":  # not ADC6 or ADC7, which only measure
            port, mask = ord(pin[1]) - 65, 1 << int(pin[2])
            self._levels[port] = self._levels[port] & ~mask | (mask if high else 0)

    def power(self, supply, reference):
        self._supply, self._reference = round(supply * 1000), max(round(reference * 1000), 0)

    def receive(self, data):
        return self._lib.kisim_avr_serial_in(self._chip, data, len(data))

    def sent(self):
        size = self._lib.kisim_avr_serial_out(self._chip, self._buffer, len(self._buffer))
        return self._buffer.raw[:size] if size else b""

    def where(self):
        return f"0x{self._lib.kisim_avr_pc(self._chip):04x}"
