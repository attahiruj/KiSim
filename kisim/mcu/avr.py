"""AVR microcontrollers, such as the Arduino Uno's ATmega328P, on simavr. See native/avr.c."""

from __future__ import annotations

import ctypes

from kisim import native
from kisim.mcu.cpu import Cpu, CpuError
from kisim.mcu.firmware import MACHINES, FirmwareError, Image

PORTS, ANALOG = 12, 16  # as in native/avr.c
UARTS = 4
# What a pin may do besides being a pin, in the order native/avr.h numbers them
JOBS = ("SDA", "SCL", "SCK", "MOSI", "MISO",
        *(f"{side}{i}" for i in range(UARTS) for side in ("RXD", "TXD")))  # fmt: skip
WHOLE_I2C, WHOLE_SPI = 1, 2  # as in native/avr.h
ELF_AVR = 83
DATA, STATUS = 0x800000, 0x80005D  # where GDB has data memory, and in it SPL, SPH and SREG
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
    lib.kisim_avr_job.argtypes = [pointer, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    lib.kisim_avr_alone.argtypes = [pointer, ctypes.c_char_p]
    lib.kisim_avr_edge.argtypes = [
        pointer, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint64,
    ]  # fmt: skip
    lib.kisim_avr_whole.argtypes = [pointer, ctypes.c_int]
    lib.kisim_avr_byte.argtypes = [pointer]
    lib.kisim_avr_answer.argtypes = [pointer, ctypes.c_uint8]
    lib.kisim_avr_cycle.restype = ctypes.c_uint64
    lib.kisim_avr_cycle.argtypes = lib.kisim_avr_pc.argtypes = [pointer]
    lib.kisim_avr_pc.restype = ctypes.c_uint32
    lib.kisim_avr_pins.restype = ctypes.POINTER(ctypes.c_uint8 * (PORTS * 2))
    lib.kisim_avr_pins.argtypes = [pointer]
    lib.kisim_avr_serial_in.argtypes = [pointer, ctypes.c_char_p, ctypes.c_uint]
    lib.kisim_avr_serial_out.argtypes = [pointer, ctypes.c_char_p, ctypes.c_uint]
    lib.kisim_avr_breaks.argtypes = [pointer, ctypes.c_void_p, ctypes.c_uint]
    lib.kisim_avr_stop.argtypes = lib.kisim_avr_stopped.argtypes = [pointer]
    lib.kisim_avr_go.argtypes = [pointer, ctypes.c_int]
    lib.kisim_avr_jump.argtypes = [pointer, ctypes.c_uint32]
    lib.kisim_avr_peek.argtypes = [pointer, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint]
    lib.kisim_avr_peek.restype = ctypes.c_uint
    lib.kisim_avr_poke.argtypes = [pointer, ctypes.c_uint32, ctypes.c_uint8]
    lib.kisim_avr_run.argtypes = [
        pointer, ctypes.c_uint64, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint,
    ]  # fmt: skip
    return lib


def _place(pin: str) -> tuple[int, int]:
    """The port, from 0, and bit of a pin such as PB5."""
    return ord(pin[1]) - 65, int(pin[2])


class Avr(Cpu):
    def __init__(self, core: str, hertz: float, analog: dict[str, int], jobs: dict[str, str]):
        """`core` is simavr's name for the chip, `analog` the ADC channel of each pin that has
        one, and `jobs` the pin that has each job, of those the chip has, such as {"SDA": "PC4"}.
        Pins are named as in datasheets, such as PB5."""
        self._chip = None
        self._lib = _library()
        self.hertz = hertz
        self._analog = analog
        self.timed_pins = frozenset(pin for job, pin in jobs.items() if job.startswith("RXD"))
        self._chip = self._lib.kisim_avr_new(core.encode(), round(hertz))
        if not self._chip:
            raise CpuError(f"KiSim's compiled code has no {core}")
        for job, pin in jobs.items():
            port, bit = _place(pin)
            self._lib.kisim_avr_job(self._chip, JOBS.index(job), port, bit)
        self.i2c_pins, self.spi_pins = (
            tuple(jobs[job] for job in wanted) if set(wanted) <= set(jobs) else None
            for wanted in (("SDA", "SCL"), ("SCK", "MOSI", "MISO"))
        )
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

    def leave_alone(self, pins):
        alone = bytearray(PORTS)
        for pin in pins:
            if pin not in self._analog:  # whose voltage it may want to measure
                port, bit = _place(pin)
                alone[port] |= 1 << bit
        self._lib.kisim_avr_alone(self._chip, bytes(alone))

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

    def send_whole(self, i2c, spi):
        self._lib.kisim_avr_whole(self._chip, WHOLE_I2C * i2c | WHOLE_SPI * spi)

    def whole_byte(self):
        found = self._lib.kisim_avr_byte(self._chip)
        return found >> 8 == WHOLE_SPI, found & 0xFF

    def answer(self, byte):
        self._lib.kisim_avr_answer(self._chip, byte)

    def changed_pins(self):
        now, before = bytes(self._pins), self._told
        self._told = now
        for port in range(PORTS):
            if now[2 * port : 2 * port + 2] == before[2 * port : 2 * port + 2]:
                continue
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
            port, bit = _place(pin)
            mask = 1 << bit
            self._levels[port] = self._levels[port] & ~mask | (mask if high else 0)

    def edge(self, pin, high, cycle):
        self._lib.kisim_avr_edge(self._chip, *_place(pin), high, max(cycle, 0))

    def power(self, supply, reference):
        self._supply, self._reference = round(supply * 1000), max(round(reference * 1000), 0)

    def receive(self, data):
        return self._lib.kisim_avr_serial_in(self._chip, data, len(data))

    def sent(self):
        size = self._lib.kisim_avr_serial_out(self._chip, self._buffer, len(self._buffer))
        return self._buffer.raw[:size] if size else b""

    def where(self):
        return f"0x{self._lib.kisim_avr_pc(self._chip):04x}"

    # --- For a debugger. GDB's registers are r0 to r31, SREG, SP in 2 bytes and PC in 4

    def break_at(self, addresses):
        wanted = tuple(addresses)
        array = (ctypes.c_uint32 * len(wanted))(*wanted)
        return self._lib.kisim_avr_breaks(self._chip, array, len(wanted)) == 0

    def halt(self):
        self._lib.kisim_avr_stop(self._chip)

    @property
    def halted(self):
        return bool(self._lib.kisim_avr_stopped(self._chip))

    def go(self, step=False):
        self._lib.kisim_avr_go(self._chip, step)

    def registers(self):
        low, high, status = self.peek(STATUS, 3)
        pc = self._lib.kisim_avr_pc(self._chip)
        return self.peek(DATA, 32) + bytes((status, low, high)) + pc.to_bytes(4, "little")

    def set_registers(self, data):
        self.poke(DATA, data[:32])
        self.poke(STATUS, bytes((data[33], data[34], data[32])))
        self._lib.kisim_avr_jump(self._chip, int.from_bytes(data[35:39], "little"))

    def peek(self, address, size):
        size = max(0, min(size, len(self._buffer)))
        found = self._lib.kisim_avr_peek(self._chip, address, self._buffer, size)
        return self._buffer.raw[:found]

    def poke(self, address, data):
        return all(
            self._lib.kisim_avr_poke(self._chip, address + i, byte) == 0
            for i, byte in enumerate(data)
        )
