"""Reading program files, good and bad, and following one as it is built again."""

import struct
from pathlib import Path

import pytest

from kisim.mcu import avr, firmware
from kisim.mcu.firmware import FirmwareError
from kisim.mcu.program import SETTLED, Program

CHECK = Path(__file__).parents[1] / "support" / "firmware" / "check.hex"


def record(address, kind, data):
    body = bytes([len(data), address >> 8, address & 255, kind, *data])
    return f":{(body + bytes([-sum(body) & 255])).hex().upper()}\n"


END = record(0, 1, b"")


def elf(machine=83, flags=5, segments=((0, b"\x0c\x94"),), kind=2):
    head = 52 + 32 * len(segments)
    table, body = b"", b""
    for address, data in segments:
        table += struct.pack(
            "<IIIIIIII", 1, head + len(body), 0, address, len(data), len(data), 5, 1
        )
        body += data
    ident = b"\x7fELF\x01\x01\x01".ljust(16, b"\0")
    rest = struct.pack(
        "<HHIIIIIHHHHHH", kind, machine, 1, 0, 52, 0, flags, 52, 32, len(segments), 0, 0, 0
    )
    return ident + rest + table + body


@pytest.fixture
def write(tmp_path):
    def write(name, content):
        path = tmp_path / name
        path.write_bytes(content.encode() if isinstance(content, str) else content)
        return path

    return write


def for_uno(image):
    avr.check(image, 32768, 5)


def test_a_real_sketch_is_read_whole():
    image = firmware.read(CHECK)
    for_uno(image)
    ((address, data),) = image.chunks
    assert address == 0 and len(data) == image.size > 2000
    assert data[:2] == b"\x0c\x94"  # jmp, the reset vector


def test_hex_records_join_and_addresses_extend(write):
    text = (
        record(0, 0, b"ab") + record(2, 0, b"cd") + "\n" + record(0, 4, b"\x00\x01")
        + record(4, 0, b"ef") + record(0, 2, b"\x10\x00") + record(1, 0, b"g") + END
    )  # fmt: skip
    image = firmware.read(write("a.hex", text.replace("\n", "\r\n")))
    assert image.chunks == ((0, b"abcd"), (0x10004, b"ef"), (0x10001, b"g"))


@pytest.mark.parametrize(
    ("name", "content", "says"),
    [
        ("cut.hex", record(0, 0, b"ab"), "cut short"),
        ("cut2.hex", record(0, 0, b"abcd")[:-5] + "\n" + END, "line 1"),
        ("sum.hex", record(0, 0, b"ab").replace("6162", "6163") + END, "checksum"),
        ("empty.hex", END, "no program"),
        ("big.hex", record(0x8000, 0, b"ab") + END, "32,770 bytes"),
        ("a.ino", "void setup() {}", "Export Compiled"),
        ("a.txt", "hello", "not an Intel HEX"),
        ("a.elf", elf()[:60], "damaged|cut short"),
        ("b.elf", elf()[:-1], "cut short"),
        ("arm.elf", elf(machine=40), "an ARM"),
        ("mega.elf", elf(flags=6), "another AVR"),
        ("object.elf", elf(kind=1), "link it"),
        ("none.bin", b"", "no program"),
    ],
)
def test_what_is_wrong_is_said(write, name, content, says):
    with pytest.raises(FirmwareError, match=says):
        for_uno(firmware.read(write(name, content)))


def test_a_missing_file_is_said(tmp_path):
    with pytest.raises(FirmwareError, match="No such file"):
        firmware.read(tmp_path / "gone.hex")


def test_elf_and_raw_files(write):
    parts = ((0, b"code"), (0x100, b"data"), (0x810000, b"eeprom"))
    image = firmware.read(write("a.elf", elf(flags=0x85, segments=parts)))
    for_uno(image)
    assert image.chunks == ((0, b"code"), (0x100, b"data"))
    assert firmware.read(write("a.bin", b"code")).chunks == ((0, b"code"),)


def test_a_file_built_again_is_loaded_once_it_is_whole(write):
    path = write("a.hex", record(0, 0, b"old") + END)
    program = Program(for_uno)
    program.load(path)
    loads = program.loads
    assert not program.refresh(0.0)

    write("a.hex", record(0, 0, b"newer")[:8])  # the compiler is part way through
    assert not program.refresh(1.0)
    write("a.hex", record(0, 0, b"newer") + END)
    assert not program.refresh(1.0 + SETTLED)  # it has only just changed
    assert program.image.chunks == ((0, b"old"),)
    assert program.refresh(1.1 + 2 * SETTLED)
    assert program.image.chunks == ((0, b"newer"),) and program.loads == loads + 1
    assert not program.refresh(9.0)


def test_a_bad_or_missing_file_leaves_the_program_until_put_right(write):
    path = write("a.hex", record(0, 0, b"old") + END)
    program = Program(for_uno)
    program.load(path)
    path.unlink()
    assert not program.refresh(1.0) and not program.refresh(5.0)
    write("a.hex", "rubbish")
    program.refresh(6.0)
    assert program.refresh(7.0)
    assert "not an Intel HEX" in program.error and program.image.chunks == ((0, b"old"),)
    assert not program.refresh(8.0)  # said once
    write("a.hex", record(0, 0, b"good") + END)
    program.refresh(9.0)
    assert program.refresh(10.0) and not program.error
    assert program.image.chunks == ((0, b"good"),)


def test_a_file_that_was_not_there_is_waited_for(tmp_path, write):
    program = Program(for_uno)
    program.expect(tmp_path / "a.hex", "No such file")
    assert not program.refresh(0.0)
    write("a.hex", record(0, 0, b"new") + END)
    program.refresh(1.0)
    assert program.refresh(2.0) and program.image and not program.error


def test_a_file_made_to_fill_the_memory_is_refused(write):
    data = bytearray(elf(segments=((0, b"x" * 60000),)))
    struct.pack_into("<HH", data, 42, 0, 65535)  # the same segment, over and over
    with pytest.raises(FirmwareError, match="far too large"):
        firmware.read(write("a.elf", bytes(data)))


def test_only_a_file_is_read(tmp_path):
    with pytest.raises(FirmwareError, match="not a file"):
        firmware.read(tmp_path)
