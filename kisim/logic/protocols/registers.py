"""Registers: what most I2C and SPI chips look like from the bus. The controller writes a register's
number, then reads or writes that register and, on most chips, the ones after it."""

from __future__ import annotations


class Registers:
    """A subclass gives read() and write(). Plug it into an I2cTarget, or an SpiTarget."""

    counts = True  # goes on to the next register after each, rather than staying at it
    pairs = False  # each written value has its register's number before it

    def __init__(self):
        self._register = 0
        self._numbered = False  # the next written byte is a value, not a register's number
        self._out: list[int] = []  # bytes left of the register being read
        self._in = bytearray()  # bytes so far of the one being written

    def read(self, register: int) -> int:
        """A register's value."""
        raise NotImplementedError

    def write(self, register: int, value: int) -> None:
        """Set a register. One that is read-only ignores this."""

    def size(self, register: int) -> int:
        """How many bytes a register has. They go highest first."""
        return 1

    def latch(self) -> None:
        """A read begins: values that belong together must stay together until it ends."""

    # --- I2C

    def begin(self, reading: bool) -> bool:
        self._numbered, self._out, self._in = False, [], bytearray()
        if reading:
            self.latch()
        return True

    def receive(self, byte: int) -> bool:
        if not self._numbered:
            self._register, self._numbered = byte, True
            return True
        self._in.append(byte)
        if len(self._in) == self.size(self._register):
            self.write(self._register, int.from_bytes(self._in, "big"))
            self._in = bytearray()
            if self.pairs:
                self._numbered = False
            else:
                self._advance()
        return True

    def send(self) -> int:
        if not self._out:
            size = self.size(self._register)
            self._out = list(self.read(self._register).to_bytes(size, "big"))
            self._advance()
        return self._out.pop(0)

    def end(self) -> None:
        pass

    def _advance(self) -> None:
        if self.counts:
            self._register = (self._register + 1) & 0xFF

    # --- SPI: the top bit of a register's number says to read it

    def select(self) -> int | None:
        self._reading: bool | None = None  # not known yet
        return None

    def exchange(self, byte: int) -> int | None:
        if self._reading is None:
            self._reading = bool(byte & 0x80)
            self.begin(self._reading)
            if self._reading:
                self._register = self.numbered(byte)
        if self._reading:
            return self.send()
        self.receive(byte if self._numbered else self.numbered(byte))
        return None

    def numbered(self, byte: int) -> int:
        """The register that a number sent over SPI means, whose top bit is used up."""
        return byte | 0x80

    def deselect(self) -> None:
        self.end()
