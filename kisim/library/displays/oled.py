"""Graphic OLED displays with a Solomon SSD1306, of 128x64 or 128x32 pixels: the bare panel on I2C or
4-wire SPI, chosen by its BS pins, and the small I2C module. KiSim draws them beside their symbol,
pixel by pixel. KiSim.Color is the pixels': white, blue or yellow.

As in life, the screen stays dark until the program turns its charge pump on, or the panel gets 7 V or
more on VCC. It scrolls sideways by itself, but not diagonally, and it cannot be read. The parallel
buses and 3-wire SPI are left out."""

from __future__ import annotations

from typing import NamedTuple

from kisim.library.displays.display import (
    HOLE,
    MODULE_PULL_UP,
    PAD,
    Display,
    Screen,
    board,
    color,
    scaled,
    text,
)
from kisim.library.picture import Box, Disc, blend, runs
from kisim.library.variant import Family, Variant
from kisim.logic.model import Model
from kisim.logic.protocols.i2c import I2cTarget
from kisim.logic.protocols.spi import SpiTarget

FRAME_RATE = 105.0  # a second, on the chip's own clock as set after a reset
SHOW = 0.02  # seconds between looks at the memory, while it changes
FRAMES = (5, 64, 128, 256, 3, 4, 25, 2)  # between scroll steps, by the program's choice
# Commands with more bytes to come, and how many
MORE = {0x20: 1, 0x21: 2, 0x22: 2, 0x26: 6, 0x27: 6, 0x29: 5, 0x2A: 5, 0x81: 1, 0x8D: 1, 0xA3: 2,
        0xA8: 1, 0xD3: 1, 0xD5: 1, 0xD9: 1, 0xDA: 1, 0xDB: 1}  # fmt: skip


class Frame(NamedTuple):
    rows: tuple[int, ...]  # each a number of as many bits as there are columns, the first on top
    contrast: int  # 0 to 255


class Ssd1306Model(Model):
    def start(self):
        self.width, self.height = self.params["size"]
        self.memory = bytearray(1024)  # it keeps its contents through a reset
        self.scrolling = None
        self.reset()
        if "RES" in self.pins:
            self.pin("RES").watch(lambda high: high or self.reset())
        data, clock = self.pin("SDA"), self.pin("SCL")
        if self.params["pads"]:
            data.pull(up=MODULE_PULL_UP)
            clock.pull(up=MODULE_PULL_UP)
        self.after(1e-6, self.listen)  # its pins' levels are not known yet

    def listen(self):
        data, clock = self.pin("SDA"), self.pin("SCL")
        if "BS1" in self.pins and not self.pin("BS1").high:
            SpiTarget(self.pin("CS"), clock, data, _Nowhere(), _Spi(self))
        else:
            I2cTarget(self, data, clock, self.address, _I2c(self))

    def stop(self):
        self.params["screen"].frame = None

    def address(self):
        choice = self.pins.get("DC")
        return 0x3C + (choice is not None and choice.high)

    def reset(self):
        self.on = self.inverted = self.all_on = self.pump = self.flip_x = self.flip_y = False
        self.contrast, self.mode = 0x7F, 2
        self.column, self.page = 0, 0
        self.columns, self.pages = (0, 127), (0, 7)
        self.first_line = self.offset = 0
        self.multiplex = 64
        self.waiting: list[int] = []  # a command and what came of its other bytes
        self.scroll: tuple | None = None
        self.stop_scrolling()
        self.showing = False
        self.changed()

    def stop_scrolling(self):
        if self.scrolling is not None:
            self.scrolling.cancel()
            self.scrolling = None

    # --- What it is sent

    def store(self, byte):
        self.memory[self.page * 128 + self.column] = byte
        self.changed()
        first, last = self.columns
        if self.mode == 2:
            self.column = (self.column + 1) & 127
        elif self.mode == 0:
            self.column = first if self.column == last else (self.column + 1) & 127
            if self.column == first:
                self.page = self.pages[0] if self.page == self.pages[1] else (self.page + 1) & 7
        else:
            self.page = self.pages[0] if self.page == self.pages[1] else (self.page + 1) & 7
            if self.page == self.pages[0]:
                self.column = first if self.column == last else (self.column + 1) & 127

    def command(self, byte):
        self.waiting.append(byte)
        if len(self.waiting) <= MORE.get(self.waiting[0], 0):
            return
        (code, *values), self.waiting = self.waiting, []
        if code < 0x10:
            self.column = self.column & 0x70 | code
        elif code < 0x20:
            self.column = (code & 7) << 4 | self.column & 0x0F
        elif code == 0x20:
            self.mode = min(values[0] & 3, 2)
        elif code == 0x21:
            self.columns = (values[0] & 127, values[1] & 127)
            self.column = self.columns[0]
        elif code == 0x22:
            self.pages = (values[0] & 7, values[1] & 7)
            self.page = self.pages[0]
        elif code in (0x26, 0x27, 0x29, 0x2A):
            step = -1 if code in (0x27, 0x2A) else 1
            self.scroll = (step, values[1] & 7, values[3] & 7, FRAMES[values[2] & 7] / FRAME_RATE)
        elif code in (0x2E, 0x2F):
            self.stop_scrolling()
            if code == 0x2F and self.scroll:
                self.scrolling = self.after(self.scroll[3], self.scroll_on)
        elif 0x40 <= code < 0x80:
            self.first_line = code & 63
        elif code == 0x81:
            self.contrast = values[0]
        elif code == 0x8D:
            self.pump = bool(values[0] & 4)
        elif code in (0xA0, 0xA1):
            self.flip_x = bool(code & 1)
        elif code in (0xA4, 0xA5):
            self.all_on = bool(code & 1)
        elif code in (0xA6, 0xA7):
            self.inverted = bool(code & 1)
        elif code == 0xA8:
            self.multiplex = max((values[0] & 63) + 1, 16)
        elif code in (0xAE, 0xAF):
            self.on = bool(code & 1)
        elif 0xB0 <= code < 0xB8:
            self.page = code & 7
        elif 0xC0 <= code < 0xD0:
            self.flip_y = bool(code & 8)
        elif code == 0xD3:
            self.offset = values[0] & 63
        self.changed()

    def scroll_on(self):
        step, first, last, wait = self.scroll
        for page in range(first, last + 1):
            row = self.memory[page * 128 : page * 128 + 128]
            self.memory[page * 128 : page * 128 + 128] = row[-step:] + row[:-step]
        self.changed()
        self.scrolling = self.after(wait, self.scroll_on)

    # --- What shows

    def changed(self):
        if not self.showing:
            self.showing = True
            self.after(SHOW, self.show)

    def show(self):
        self.showing = False
        powered = self.pump or ("VCC" in self.pins and self.pin("VCC").volts >= 7)
        self.params["screen"].frame = Frame(
            tuple(self.rows()) if self.on and powered else (), self.contrast
        )
        if self.on and not powered:
            self.changed()  # until it is

    def rows(self):
        """As seen on a module, which is mounted so that a program's usual two flips put its
        first pixel at the top left."""
        full = (1 << self.width) - 1
        for y in range(self.height):
            line = y if self.flip_y else self.multiplex - 1 - y
            if not 0 <= line < self.multiplex:
                yield 0
                continue
            if self.all_on:
                yield full
                continue
            line = (line + self.first_line + self.offset) & 63
            start, bit = line // 8 * 128, line % 8
            row = 0
            for byte in self.memory[start : start + self.width]:
                row = row << 1 | (byte >> bit & 1)
            if not self.flip_x:
                row = int(f"{row:0{self.width}b}"[::-1], 2)
            yield row ^ full if self.inverted else row


class _I2c:
    """After the address, a control byte says whether data or commands follow."""

    def __init__(self, model):
        self.model = model

    def begin(self, reading):
        self.control, self.data, self.single = True, False, False
        return not reading

    def receive(self, byte):
        if self.control:
            self.data, self.single, self.control = bool(byte & 0x40), bool(byte & 0x80), False
        else:
            (self.model.store if self.data else self.model.command)(byte)
            self.control = self.single
        return True

    def send(self):
        return 0xFF

    def end(self):
        pass


class _Spi:
    """The D/C pin says which."""

    def __init__(self, model):
        self.model = model

    def select(self):
        return None

    def exchange(self, byte):
        (self.model.store if self.model.pin("DC").high else self.model.command)(byte)

    def deselect(self):
        pass


class _Nowhere:
    """The output of a chip that has none."""

    device = None

    def release(self):
        pass

    def drive(self, high):
        pass


COLORS = {"white": (236, 246, 255), "blue": (74, 178, 255), "yellow": (255, 220, 50)}
BOARD, SILK = (18, 46, 112), (226, 232, 240)
EDGE, GLASS, OFF = (52, 57, 68), (17, 19, 25), (4, 5, 8)
CHIP = (27, 30, 38)  # the controller, under the glass below the screen
RIBBON, FOLD = (168, 98, 36), (120, 68, 24)
GAP = 0.16  # between pixels, of the distance from one to the next
PART = 0.5  # how bright it is between two that are on. Dark would dim a screen that is small on the sheet
MOST = 1200  # boxes of pixels to part. A screen of finer things than that shows them bare


class Oled(Display, Family):
    role = "oled"
    supply_pin = ("VDD",)
    ground_pin = ("VSS", "GND")
    signals = (
        ("SDA", "D1"), ("SCL", "D0"), ("BS1",), ("CS", "~{CS}"), ("RES", "~{RES}"),
        ("DC", "D/~{C}"), ("VCC",),
    )  # fmt: skip
    # size: in pixels. module: the size of all of it in mm, of its glass, and of a pixel.
    # pads: on its board, or none for a bare panel. scale: on the sheet
    variants = (
        Variant(
            "SSD1306 128x64 panel", {"Display_Graphic:OLED-128O064D"},
            size=(128, 64), module=(26.7, 27.0), glass=(26.7, 19.3), glass_at=(0, 0), dot=0.17, pads=(), scale=2.0,
        ),
    )  # fmt: skip

    def params(self, part):
        shade = color(part, "white", COLORS)
        return {
            **self.wired(part), **self.variant(part).data, "color": shade, "screen": Screen(),
        }  # fmt: skip

    def least_supply(self, params):
        return 1.65

    def supply_amps(self, params):
        return 10e-3

    def model(self, params):
        return Ssd1306Model(params)

    def picture(self, params):
        (wide, high), (glass_w, glass_h) = params["module"], params["glass"]
        (columns, rows), dot = params["size"], params["dot"]
        x, y = params["glass_at"]
        shapes = self.around(params)
        shapes += [
            Box(x, y, glass_w, glass_h, EDGE, 0.3),
            Box(x + 0.12, y + 0.12, glass_w - 0.24, glass_h - 0.24, GLASS, 0.2),
        ]
        if below := glass_h - rows * dot > 6:
            shapes.append(Box(x + glass_w / 2 - 6, y + glass_h - 3.6, 12, 1.3, CHIP, 0.1))
        x += (glass_w - columns * dot) / 2
        y += 2.1 if below else (glass_h - rows * dot) / 2
        shapes.append(Box(x - 0.4, y - 0.4, columns * dot + 0.8, rows * dot + 0.8, OFF))
        if frame := params["screen"].frame:
            shapes += _lit(frame, columns, x, y, dot, COLORS[params["color"]])
        return scaled(wide, high, shapes, params["scale"])

    def around(self, params):
        """What is behind the glass: here the panel's ribbon, with its contacts."""
        (wide, high), glass_h = params["module"], params["glass"][1]
        ribbon = Box(6, glass_h, wide - 12, high - glass_h, RIBBON)
        return [ribbon] + [
            Box(6.6 + i * 0.46, high - 2.6, 0.26, 2.6, (222, 196, 120)) for i in range(30)
        ]


def _lit(frame: Frame, columns: int, x: float, y: float, dot: float, color) -> list[Box]:
    """The pixels that are on. Neighbours are one box, with lines over it that part them, as a box
    for each pixel would be too many for KiCad."""
    lit = [[bool(row >> (columns - 1 - i) & 1) for i in range(columns)] for row in frame.rows]
    found = runs(lit)
    shade = blend(OFF, color, 0.75 + 0.25 * frame.contrast / 255)
    lines = []
    if len(found) <= MOST:
        lines += [(a - GAP / 2, b, GAP, n) for a, b, n in _between(list(zip(*lit)))]
        lines += [(b, a - GAP / 2, n, GAP) for a, b, n in _between(lit)]
    return [
        Box(x + a * dot, y + b * dot, c * dot, d * dot, fill)
        for cells, fill in ((found, shade), (lines, blend(OFF, shade, PART)))
        for a, b, c, d in cells
    ]


def _between(lines) -> list[tuple[int, int, int]]:
    """Where a line of pixels and the one before are both on: which line, from where, how many."""
    found = []
    for i in range(1, len(lines)):
        both = [a and b for a, b in zip(lines[i - 1], lines[i])]
        found += [(i, start, wide) for start, _, wide, _ in runs([both])]
    return found


class OledModule(Oled):
    """On a board with only its supply and I2C brought out, and pull-ups for that."""

    role = "oledmodule"
    supply_pin = ("VCC", "VDD")
    ground_pin = ("GND",)
    signals = (("SDA",), ("SCL",))
    variants = (
        Variant(
            "SSD1306 128x32", {"Display_Graphic:ER_OLEDM0.91_1x-I2C"},
            size=(128, 32), module=(38.0, 12.0), glass=(32.0, 11.5), glass_at=(4.8, 0.25),
            dot=0.175, pads=("GND", "VCC", "SCL", "SDA"), pads_at="left", scale=1.8,
        ),
        Variant(
            "SSD1306 128x64", {"KiSim:OLED_128x64_I2C"},
            size=(128, 64), module=(27.3, 27.8), glass=(26.7, 19.3), glass_at=(0.3, 4.4), dot=0.17,
            pads=("GND", "VCC", "SCL", "SDA"), pads_at="top", scale=2.0,
        ),
    )  # fmt: skip

    def around(self, params):
        (wide, high), names = params["module"], params["pads"]
        if params["pads_at"] == "left":
            shapes = [Box(0, 0, wide, high, BOARD, 0.8)]
            for i, name in enumerate(names):
                y = high / 2 + (i - (len(names) - 1) / 2) * 2.54
                shapes += [Disc(1.3, y, 0.85, PAD), Disc(1.3, y, 0.45, HOLE)]
                shapes += text(name, 2.4, y - 0.42, 0.12, SILK)
            return shapes
        left = (wide - 2.54 * (len(names) - 1)) / 2
        shapes = board(wide, high, len(names), left, BOARD, 1.3, 1.0, 2.0)
        for i, name in enumerate(names):
            shapes += text(name, left + 2.54 * i - 8.5 * 0.12, 2.75, 0.12, SILK)
        # Its ribbon goes round the board's lower edge
        bottom = params["glass_at"][1] + params["glass"][1]
        shapes.append(Box(wide / 2 - 6, bottom - 0.5, 12, high - bottom + 0.5, RIBBON))
        shapes.append(Box(wide / 2 - 6, high - 0.7, 12, 0.7, FOLD))
        return shapes


KINDS = (Oled(), OledModule())
