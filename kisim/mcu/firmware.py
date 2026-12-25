"""Read a compiled program: Intel HEX, as the Arduino IDE exports, ELF, or a raw binary."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

LARGEST_FILE = 32 * 1024 * 1024  # bytes; ELF files carry debugging data, but not this much
SUFFIXES = (".hex", ".ihex", ".elf", ".bin")
MACHINES = {83: "an AVR", 40: "an ARM", 243: "a RISC-V", 94: "an Xtensa (ESP32)", 105: "an MSP430"}
LOAD, EXECUTABLE = 1, 2  # an ELF segment's and file's types


class FirmwareError(ValueError):
    """Why a program cannot be used, in words for the user."""


@dataclass(frozen=True)
class Image:
    chunks: tuple[tuple[int, bytes], ...]  # address, and what goes there
    machine: int | None = None  # the processor an ELF file says it is for
    flags: int = 0  # and more about it

    @property
    def size(self) -> int:
        return sum(len(data) for _, data in self.chunks)

    def check(self, flash: int) -> None:
        """Raise FirmwareError unless it has something in it and fits in `flash` bytes."""
        if not self.size:
            raise FirmwareError("there is no program in it")
        end = max(address + len(data) for address, data in self.chunks)
        if end > flash:
            raise FirmwareError(
                f"it needs {end:,} bytes of program memory, and the chip has {flash:,}."
                " Was it built for another chip?"
            )


def read(path: Path) -> Image:
    try:
        if path.exists() and not path.is_file():
            raise FirmwareError("it is not a file")
        with path.open("rb") as file:
            data = file.read(LARGEST_FILE + 1)
        if len(data) > LARGEST_FILE:
            raise FirmwareError("it is far too large to be a program")
    except OSError as error:
        raise FirmwareError(error.strerror or str(error)) from None
    if data[:4] == b"\x7fELF":
        return read_elf(data)
    if path.suffix.lower() == ".bin":
        return Image(((0, data),) if data else ())
    if data.lstrip()[:1] == b":":
        return read_hex(data)
    if path.suffix.lower() in (".ino", ".c", ".cpp"):
        raise FirmwareError(
            "it is source code. Compile it first: in the Arduino IDE, Sketch > Export Compiled"
            " Binary, then choose the .hex file"
        )
    raise FirmwareError("it is not an Intel HEX, ELF or .bin file")


def read_hex(data: bytes) -> Image:
    base, chunks, ended = 0, [], False
    for number, line in enumerate(data.decode("ascii", "replace").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if ended:
            break
        try:
            if line[0] != ":":
                raise ValueError
            record = bytes.fromhex(line[1:])
            if len(record) < 5 or len(record) != record[0] + 5:
                raise ValueError
        except ValueError:
            raise FirmwareError(f"line {number} is not Intel HEX, or was cut short") from None
        if sum(record) & 0xFF:
            raise FirmwareError(f"line {number} has a wrong checksum: the file is damaged")
        address, kind, body = record[1] << 8 | record[2], record[3], record[4:-1]
        if kind == 0:
            start = base + address
            if chunks and chunks[-1][0] + len(chunks[-1][1]) == start:
                chunks[-1][1].extend(body)
            else:
                chunks.append((start, bytearray(body)))
        elif kind == 1:
            ended = True
        elif kind in (2, 4):
            if len(body) != 2:
                raise FirmwareError(f"line {number} has a wrong length")
            base = int.from_bytes(body, "big") << (4 if kind == 2 else 16)
    if not ended:
        raise FirmwareError("it has no end record: the file was cut short")
    return Image(tuple((address, bytes(body)) for address, body in chunks if body))


def read_elf(data: bytes) -> Image:
    try:
        if data[4] != 1 or data[5] != 1:
            raise FirmwareError("it is not a 32-bit little-endian ELF file")
        kind, machine = struct.unpack_from("<HH", data, 16)
        offset, _, flags = struct.unpack_from("<III", data, 28)
        entry_size, count = struct.unpack_from("<HH", data, 42)
        if kind != EXECUTABLE:
            raise FirmwareError("it is not a finished program: link it first")
        chunks, total = [], 0
        for i in range(count):
            segment, start, _, physical, size, _ = struct.unpack_from(
                "<IIIIII", data, offset + i * entry_size
            )
            # AVR files keep EEPROM, fuses and so on above 8 MB, which are not for the flash
            if segment != LOAD or not size or (machine == 83 and physical >= 0x800000):
                continue
            body = data[start : start + size]
            if len(body) != size:
                raise FirmwareError("the file was cut short")
            total += size
            if total > LARGEST_FILE:
                raise FirmwareError("it is far too large to be a program")
            chunks.append((physical, body))
    except (struct.error, IndexError):
        raise FirmwareError("the file is damaged or was cut short") from None
    return Image(tuple(chunks), machine, flags)
