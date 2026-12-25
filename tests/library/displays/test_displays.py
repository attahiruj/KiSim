"""Displays, driven as their datasheets say, by a bench alone."""

import pytest

from kisim import library
from kisim.circuit.errors import ModelError
from kisim.library.displays import character, font, oled
from kisim.library.displays.character import BLINK
from kisim.library.displays.display import Screen
from kisim.library.interfaces import expander
from kisim.library.picture import runs
from kisim.logic.bench import Bench, I2cMaster, SpiMaster
from kisim.logic.model import Pin

LCD, BACKPACK = character.KINDS
PANEL, MODULE = oled.KINDS
CODES = {dots: chr(code) for code, dots in reversed(font.SHAPES.items()) if code < 0x80}


class Bus:
    """Writes to and reads from an LCD's own pins, on 8 or 4 data lines."""

    def __init__(self, part="LCD 16x2", lines=8):
        self.bench = Bench(LCD, {"KiSim.Part": part})
        self.lines = [f"D{i}" for i in range(8 - lines, 8)]
        for pin in ("RS", "RW", "E", "VO", "K"):
            self.bench.drive(pin, False)
        self.bench.drive("A", True)
        self.bench.run(0.05)

    def pulse(self, value, wait=50e-6):
        for i, line in enumerate(self.lines):
            self.bench.drive(line, bool(value >> i & 1))
        self.bench.drive("E", True)
        self.bench.run(1e-6)
        self.bench.drive("E", False)
        self.bench.run(wait)

    def send(self, byte, data=False, wait=50e-6):
        self.bench.drive("RS", data)
        if len(self.lines) == 4:
            self.pulse(byte >> 4, 1e-6)
        self.pulse(byte, wait)

    def read(self, data=False):
        b = self.bench
        b.drive("RS", data)
        b.drive("RW", True)
        for line in self.lines:
            b.release(line)
        found = 0
        for _ in range(8 // len(self.lines)):
            b.drive("E", True)
            b.run(1e-6)
            found = found << len(self.lines) | sum(b.high(x) << i for i, x in enumerate(self.lines))
            b.drive("E", False)
            b.run(1e-6)
        b.drive("RW", False)
        b.run(50e-6)
        return found

    def begin(self):
        if len(self.lines) == 4:
            self.pulse(0x2)
        for command in (0x38 if len(self.lines) == 8 else 0x28, 0x0C, 0x06):
            self.send(command)
        self.send(0x01, wait=2e-3)

    def write(self, text):
        for letter in text:
            self.send(ord(letter), data=True)

    def rows(self):
        return rows(self.bench)


def rows(bench):
    """What is on the screen, as text."""
    bench.run(0.1)
    columns, _ = bench.params["size"]
    text = "".join(CODES.get(dots, "?") for dots in bench.params["screen"].frame.cells)
    return [text[i : i + columns] for i in range(0, len(text), columns)]


@pytest.mark.parametrize("lines", [8, 4])
def test_an_lcd_shows_what_is_written_on_eight_or_four_lines(lines):
    bus = Bus(lines=lines)
    bus.begin()
    bus.write("Hello")
    bus.send(0x80 | 0x43)
    bus.write("KiSim")
    assert bus.rows() == ["Hello           ", "   KiSim        "]


def test_an_lcd_reads_back_its_memory_address_and_busy_flag():
    for lines in (8, 4):
        bus = Bus(lines=lines)
        bus.begin()
        bus.write("AB")
        assert bus.read() == 0x02
        bus.send(0x80)
        assert [bus.read(data=True), bus.read(data=True)] == [ord("A"), ord("B")]
        bus.send(0x01, wait=100e-6)  # takes 1.52 ms
        assert bus.read() & 0x80
        bus.bench.run(2e-3)
        assert bus.read() == 0


def test_what_comes_while_an_lcd_is_busy_gets_lost():
    bus = Bus()
    bus.begin()
    bus.send(0x01, wait=100e-6)
    bus.write("A")
    bus.bench.run(2e-3)
    bus.write("B")
    assert bus.rows()[0] == "B" + " " * 15


def test_an_lcd_shifts_its_text_and_carries_a_line_on_after_forty_characters():
    bus = Bus()
    bus.begin()
    bus.write("abcdef")
    bus.send(0x18)
    assert bus.rows()[0].startswith("bcdef ")
    bus.send(0x1C)
    bus.send(0x1C)
    assert bus.rows()[0].startswith(" abcdef")
    bus.send(0x02, wait=2e-3)
    bus.write("." * 40 + "next")
    assert [row[:4] for row in bus.rows()] == ["....", "next"]
    bus.send(0x04)  # to the left from now on
    bus.send(0x80 | 0x02)
    bus.write("321")
    assert bus.rows()[0][:4] == "123."


def test_a_20x4_lcd_carries_its_first_two_lines_on_in_the_others():
    bus = Bus("LCD 20x4")
    bus.begin()
    bus.write("".join(chr(65 + i) * 20 for i in range(4)))
    assert [row[0] for row in bus.rows()] == ["A", "C", "B", "D"]


def test_an_lcds_own_characters_and_cursor():
    bus = Bus()
    bus.begin()
    bus.send(0x40 | 8)
    for row in range(8):
        bus.send(0x10 | row, data=True)
    bus.send(0x80)
    bus.write("\x01\x09")  # 8 to 15 are 0 to 7 again
    bus.send(0x0E)
    bus.rows()
    cells = bus.bench.params["screen"].frame.cells
    assert cells[0] == cells[1] == bytes(0x10 | row for row in range(8))
    assert cells[2] == bytes(7) + b"\x1f"
    bus.send(0x0D)
    seen = set()
    for _ in range(8):
        bus.bench.run(BLINK / 2)
        seen.add(bus.bench.params["screen"].frame.cells[2])
    assert seen == {b"\x1f" * 8, bytes(8)}


def test_contrast_and_backlight_follow_their_pins():
    bus = Bus()
    bus.begin()
    frame = bus.bench.params["screen"]
    bus.bench.run(0.5)
    assert frame.frame.contrast == 1 and frame.frame.light > 0.9
    bus.bench.drive("VO", True)
    bus.bench.drive("A", False)
    bus.bench.run(0.5)
    assert frame.frame.contrast == 0 and frame.frame.light == 0
    bus.bench.power(0)
    assert frame.frame is None


def test_an_lcd_with_a_backpack_is_the_same_lcd_over_i2c():
    bench = Bench(BACKPACK, {"KiSim.Part": "LCD 20x4 I2C"})
    bus = I2cMaster(bench)
    bench.run(0.05)
    light = 8

    def nibble(value, rs):
        port = (value & 0xF0) | light | rs
        assert bus.write(0x27, [port, port | 4, port])

    def send(byte, rs=0):
        nibble(byte, rs)
        nibble(byte << 4, rs)
        bench.run(2e-3 if byte < 4 else 50e-6)

    nibble(0x20, 0)
    for command in (0x28, 0x0C, 0x06, 0x01):
        send(command)
    for letter in "Over I2C":
        send(ord(letter), 1)
    assert rows(bench)[0] == "Over I2C".ljust(20)
    bench.run(0.5)
    assert bench.params["screen"].frame.light == 1
    send(0x80)
    # Read the first letter back: let the data pins go high, and look while E is
    assert bus.write(0x27, [0xF8 | 3])
    found = 0
    for _ in range(2):
        assert bus.write(0x27, [0xF8 | 7])
        found = found << 4 | bus.read(0x27, 1)[0] >> 4
        assert bus.write(0x27, [0xF8 | 3])
    assert found == ord("O")
    light = 0
    send(0x0C)
    bench.run(0.5)
    assert bench.params["screen"].frame.light == 0


INIT = [0xAE, 0x20, 0x00, 0x8D, 0x14, 0xA1, 0xC8]


def _pixels(bench):
    """The lit pixels, as (x, y) from the top left."""
    bench.run(0.05)
    columns, _ = bench.params["size"]
    lit = bench.params["screen"].frame.rows
    return {(x, y) for y, r in enumerate(lit) for x in range(columns) if r >> (columns - 1 - x) & 1}


def _module(part="SSD1306 128x64"):
    bench = Bench(MODULE, {"KiSim.Part": part}, supply=3.3)
    bus = I2cMaster(bench, hertz=400e3)
    height = bench.params["size"][1]
    assert bus.write(0x3C, [0x00, *INIT, 0xA8, height - 1])
    for start in range(0, 1024, 128):
        assert bus.write(0x3C, [0x40] + [0] * 128)
    return bench, bus


def test_an_oled_shows_its_memory_once_on_with_its_charge_pump():
    bench, bus = _module()
    bus.write(0x3C, [0x00, 0x21, 5, 127, 0x22, 1, 7])
    bus.write(0x3C, [0x40, 0b10000001])
    assert _pixels(bench) == set()
    bus.write(0x3C, [0x00, 0xAF])
    assert _pixels(bench) == {(5, 8), (5, 15)}
    bus.write(0x3C, [0x80, 0xA7])  # one command after a control byte of its own
    assert len(_pixels(bench)) == 128 * 64 - 2
    bus.write(0x3C, [0x00, 0xA6, 0x8D, 0x10])
    assert _pixels(bench) == set()
    assert not bus.write(0x3D, [0x00])


def test_an_oleds_addressing_modes():
    bench, bus = _module()
    bus.write(0x3C, [0x00, 0xAF, 0x21, 126, 127, 0x22, 0, 1])
    bus.write(0x3C, [0x40, 1, 2, 4, 8, 16])  # over the edges of the window, and around again
    assert _pixels(bench) == {(126, 4), (127, 1), (126, 10), (127, 11)}
    bus.write(0x3C, [0x00, 0x20, 0x01, 0x21, 0, 1, 0x22, 6, 7])
    bus.write(0x3C, [0x40, 1, 1, 1])
    assert {(0, 48), (0, 56), (1, 48)} <= _pixels(bench)
    bus.write(0x3C, [0x00, 0x20, 0x02, 0xB3, 0x02, 0x11])  # page 3, column 0x12
    bus.write(0x3C, [0x40, 1, 1])
    assert {(18, 24), (19, 24)} <= _pixels(bench)


def test_an_oled_turned_over_and_scrolled():
    bench, bus = _module("SSD1306 128x32")
    bus.write(0x3C, [0x40, 1])
    bus.write(0x3C, [0x00, 0xAF])
    assert _pixels(bench) == {(0, 0)}
    bus.write(0x3C, [0x00, 0xA0, 0xC0])
    assert _pixels(bench) == {(127, 31)}
    bus.write(0x3C, [0x00, 0xA1, 0xC8, 0x43])  # from line 3 on
    assert _pixels(bench) == set()
    bus.write(0x3C, [0x00, 0x40, 0x26, 0, 0, 7, 7, 0, 0xFF, 0x2F])
    bench.run(1.0)
    ((x, y),) = _pixels(bench)
    assert y == 0 and 45 <= x <= 60  # a column each second frame
    bus.write(0x3C, [0x00, 0x2E])
    assert _pixels(bench) == _pixels(bench)


def test_the_bare_panel_talks_spi_too_and_its_reset_turns_it_off():
    bench = Bench(PANEL, {"KiSim.Part": "SSD1306 128x64 panel"}, supply=3.3)
    bench.drive("BS1", False)
    bench.power(0)
    bench.power(3.3)
    bench.drive("RES", True)
    bus = SpiMaster(bench, clock="SCL", data_in="SDA", data_out="BS1", select="CS")
    bench.drive("DC", False)
    bus.transfer([*INIT, 0xAF])
    bench.drive("DC", True)
    bus.transfer([1, 3])
    assert _pixels(bench) == {(0, 0), (1, 0), (1, 1)}
    bench.drive("RES", False)
    assert _pixels(bench) == set()


def test_an_expander_holds_pins_low_reads_the_others_and_tells_of_changes():
    bench = Bench(expander.KIND, {"KiSim.Part": "PCF8574A"})
    bus = I2cMaster(bench)
    for pin, high in (("A0", True), ("A1", False), ("A2", False)):
        bench.drive(pin, high)
    bench.pull_up("INT")
    assert not bus.write(0x38, [0xFF])
    assert bus.write(0x39, [0xF0])
    assert [bench.high(f"P{i}") for i in range(8)] == [False] * 4 + [True] * 4
    assert bench.high("INT")
    bench.drive("P7", False)
    assert not bench.high("INT")
    assert bus.read(0x39, 1) == b"\x70" and bench.high("INT")


def test_a_color_that_does_not_exist_is_refused():
    with pytest.raises(ModelError, match="green, blue"):
        Bench(LCD, {"KiSim.Part": "LCD 16x2", "KiSim.Color": "pink"})
    assert Bench(LCD, {"KiSim.Part": "LCD 16x2", "KiSim.Color": "Blue"}).params["glass"] == "blue"


def test_runs_cover_each_lit_pixel_once():
    screen = [[c == "#" for c in row] for row in ("##.#", "##.#", ".###", "....")]
    boxes = runs(screen)
    covered = [(x + i, y + j) for x, y, w, h in boxes for i in range(w) for j in range(h)]
    lit = [(x, y) for y, row in enumerate(screen) for x, on in enumerate(row) if on]
    assert sorted(covered) == sorted(lit) and len(boxes) == 3


PICTURED = [
    (kind, variant.name)
    for kind in library.KINDS.values() if kind.pictured
    for variant in kind.variants
]  # fmt: skip


@pytest.mark.parametrize("kind, part", PICTURED, ids=[part for _, part in PICTURED])
def test_a_picture_keeps_its_size_and_within_it(kind, part):
    bench = Bench(kind, {"KiSim.Part": part})
    screen = bench.params["screen"]
    sizes = set()
    for frame in (screen.frame, None):
        screen.frame = frame
        picture = kind.picture(bench.params)
        sizes.add((picture.width, picture.height))
        for shape in picture.shapes:
            x, y = shape.x, shape.y
            if hasattr(shape, "radius"):
                r = shape.radius
                box = (x - r, y - r, x + r, y + r)
            else:
                box = (x, y, x + shape.width, y + shape.height)
            assert min(box[:2]) >= -1e-6, shape
            assert box[2] <= picture.width + 1e-6 and box[3] <= picture.height + 1e-6, shape
    assert len(sizes) == 1


def _drawn(kind, name, rows, contrast=0xCF):
    data = next(v for v in kind.variants if v.name == name).data
    screen = Screen()
    screen.frame = oled.Frame(tuple(rows), contrast)
    return kind.picture({**data, "color": "white", "screen": screen})


def test_an_oleds_pixels_are_parted_and_stay_few_enough_for_kicad():
    name, blank = "SSD1306 128x64", [0] * 64
    empty = _drawn(MODULE, name, blank).shapes
    two = _drawn(MODULE, name, [0b11 << 126, *blank[1:]]).shapes[len(empty) :]
    pixels, gap = two  # one box for both, and a darker line between them
    assert pixels.width == pytest.approx(2 * pixels.height) and sum(gap.fill) < sum(pixels.fill)
    assert gap.x + gap.width / 2 == pytest.approx(pixels.x + pixels.width / 2)

    full = _drawn(MODULE, name, [(1 << 128) - 1] * 64).shapes
    assert len(full) == len(empty) + 1 + 127 + 63
    checks = [int("01" * 64, 2) << (y % 2) & (1 << 128) - 1 for y in range(64)]
    assert len(_drawn(MODULE, name, checks).shapes) == len(empty) + 64 * 64  # nothing to part


@pytest.mark.parametrize("kind", oled.KINDS)
def test_an_oleds_screen_lies_within_its_glass_and_all_within_its_picture(kind):
    for variant in kind.variants:
        wide, high = variant["size"]
        picture = _drawn(kind, variant.name, [(1 << wide) - 1] * high)
        for shape in picture.shapes:
            if hasattr(shape, "width"):
                assert shape.x >= 0 and shape.x + shape.width <= picture.width + 1e-6
                assert shape.y >= 0 and shape.y + shape.height <= picture.height + 1e-6
        glass = next(s for s in picture.shapes if s.fill == oled.GLASS)
        lit = max(picture.shapes, key=lambda s: sum(s.fill) * getattr(s, "width", 0))
        assert glass.x < lit.x and lit.x + lit.width < glass.x + glass.width
        assert glass.y < lit.y and lit.y + lit.height < glass.y + glass.height


def test_the_bare_panel_strapped_for_i2c_answers_when_power_comes_with_the_strap():
    bench = Bench(PANEL, {"KiSim.Part": "SSD1306 128x64 panel"}, supply=0)
    bench.pull_up("SDA")
    bench.pull_up("SCL")
    bench.drive("BS1", True)
    bench.power(3.3)
    bench.drive("BS1", True)
    bench.drive("DC", False)
    bench.drive("RES", True)
    assert I2cMaster(bench).write(0x3C, [0x00, 0xAF])


def test_a_reset_stops_an_oled_from_scrolling():
    bench = Bench(PANEL, {"KiSim.Part": "SSD1306 128x64 panel"}, supply=3.3)
    bench.drive("BS1", False)
    bench.power(0)
    bench.power(3.3)
    bench.drive("RES", True)
    bench.drive("DC", False)
    bus = SpiMaster(bench, clock="SCL", data_in="SDA", data_out="BS1", select="CS")
    bus.transfer([0x26, 0, 0, 7, 7, 0, 0xFF, 0x2F])
    bench.drive("RES", False)
    bench.run(1.0)
    assert bench.params["screen"].frame is not None


def test_an_expander_reads_unconnected_pins_high_and_starts_without_an_interrupt():
    model = expander.ExpanderModel({"address": 0x20})
    model.latch = 0b11110111
    model.port = [Pin(f"P{i}", connected=i == 0) for i in range(8)]
    assert model.read() == 0b11110110
    bench = Bench(expander.KIND, {"KiSim.Part": "PCF8574"})
    bench.pull_up("INT")
    bench.run(1e-3)
    assert bench.high("INT")
