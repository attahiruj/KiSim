"""Character LCDs with a Hitachi HD44780 or one like it, of 16x2 or 20x4 characters, on 4 or 8 data
lines. KiSim draws the module beside its symbol, dot by dot.

As in life, VO sets the contrast: near ground for full, and nothing shows near the supply. Left
unconnected it is just right, which a real one would not be. The backlight shines by the current
through its LED pins, which need a resistor to limit it unless the module has one: here it has.
Commands take their real time, and what is sent before the last one is done gets lost.
KiSim.Color is the glass: green, or blue with white letters.

The modules with an I2C "backpack" are the same display, whose pins a PCF8574 on the module sets: P0
to P7 are RS, R/W, E, the backlight, and D4 to D7. Its trimmer for the contrast is set just right."""

from __future__ import annotations

from typing import NamedTuple

from kisim.library.displays import font
from kisim.library.displays.display import MODULE_PULL_UP, Display, Screen, board, color, scaled
from kisim.library.picture import Box, blend
from kisim.library.variant import Family, Variant
from kisim.logic.model import Model
from kisim.logic.protocols.i2c import I2cTarget

QUICK, SLOW, WAKING = 37e-6, 1.52e-3, 10e-3  # seconds that commands, clearing and power-up take
DATA_DELAY = 160e-9  # from E rising to data on the pins
BLINK = 0.4096
LOOK = 7e-3  # seconds between looks at the contrast and the backlight, out of step with PWM
SMOOTH = 0.15  # of each look in the running average
LEVELS = 12  # steps of contrast and light, so that small ripples do not redraw it
LED_VOLTS, LED_OHMS = 2.9, 100.0
LED_FULL = 18e-3  # amps

DATA = tuple((f"D{i}", f"DB{i}") for i in range(8))


class Frame(NamedTuple):
    cells: tuple[bytes, ...]  # each character's eight rows of dots, row by row of the screen
    contrast: float  # of the dots that are on, 0 to 1
    ghost: float  # of those that are off, when there is too much contrast
    light: float  # of the backlight, 0 to 1


class Hd44780Model(Model):
    def start(self):
        self.columns, self.lines = self.params["size"]
        self.data = [self.pin(f"D{i}") for i in range(8)]
        self.text = bytearray(b" " * 0x80)  # by address: 0x00-0x27, and 0x40-0x67 with two lines
        self.shapes = bytearray(64)  # the program's own eight characters
        self.address, self.in_shapes = 0, False
        self.step, self.shifts = 1, False
        self.on = self.cursor = self.blinks = False
        self.wide, self.two_lines = True, False  # eight data lines; two lines of text
        self.shift = 0
        self.half: int | None = None  # the first half of a byte, on four data lines
        self.reading_half = False
        self.busy_until = self.now + WAKING
        self.blink_off = False
        self.contrast, self.ghost, self.light = 0.0, 0.0, 0.0
        self.drawing = False
        self.pin("E").watch(self.on_enable)
        self.look()
        self.blink()

    def stop(self):
        self.params["screen"].frame = None

    # --- The bus

    def on_enable(self, high):
        reading = self.pin("RW").high
        if high and reading:
            self.after(DATA_DELAY, self.answer)
        elif reading:
            for pin in self.data:
                pin.release()
            if not self.wide:
                self.reading_half = not self.reading_half
            if not self.reading_half and self.pin("RS").high:
                self.move()
        elif not high:
            self.take(sum(pin.high << i for i, pin in enumerate(self.data)))

    def answer(self):
        if not (self.pin("E").high and self.pin("RW").high):
            return
        if self.pin("RS").high:
            byte = self.shapes[self.address & 63] if self.in_shapes else self.text[self.address]
        else:
            byte = (self.now < self.busy_until) << 7 | self.address
        if not self.wide and self.reading_half:
            byte <<= 4
        for i, pin in enumerate(self.data):
            if self.wide or i >= 4:
                pin.drive(bool(byte >> i & 1))

    def take(self, byte):
        if not self.wide:
            if self.half is None:
                self.half = byte & 0xF0
                return
            byte, self.half = self.half | byte >> 4, None
        if self.now < self.busy_until:
            return  # it is not listening yet
        self.busy_until = self.now + QUICK
        if self.pin("RS").high:
            self.write(byte)
        else:
            self.command(byte)
        self.draw_soon()

    # --- What they mean

    def write(self, byte):
        if self.in_shapes:
            self.shapes[self.address & 63] = byte & 0x1F
        else:
            self.text[self.address] = byte
            if self.shifts:
                self.shift += self.step
        self.move()

    def move(self, step=None):
        """On to the next address, or the last one."""
        step = self.step if step is None else step
        if self.in_shapes:
            self.address = (self.address + step) & 63
            return
        address = self.address + step
        if self.two_lines:
            line, column = self.address >= 0x40, (self.address & 0x3F) + step
            if not 0 <= column < 40:
                line, column = not line, column % 40
            address = 0x40 * line + column
        self.address = address % (0x68 if self.two_lines else 80)

    def command(self, byte):
        if byte & 0x80:
            self.in_shapes, self.address = False, self.valid(byte & 0x7F)
        elif byte & 0x40:
            self.in_shapes, self.address = True, byte & 0x3F
        elif byte & 0x20:
            self.wide, self.two_lines = bool(byte & 0x10), bool(byte & 0x08)
            self.half, self.reading_half = None, False
        elif byte & 0x10:
            step = 1 if byte & 0x04 else -1
            if byte & 0x08:
                self.shift -= step
            else:
                self.move(step)
        elif byte & 0x08:
            self.on, self.cursor, self.blinks = (bool(byte & bit) for bit in (4, 2, 1))
        elif byte & 0x04:
            self.step, self.shifts = 1 if byte & 0x02 else -1, bool(byte & 0x01)
        elif byte:
            if byte == 0x01:
                self.text[:] = b" " * len(self.text)
                self.step = 1
            self.in_shapes, self.address, self.shift = False, 0, 0
            self.busy_until = self.now + SLOW

    def valid(self, address):
        if self.two_lines:
            return address & 0x40 | (address & 0x3F) % 40
        return address % 80

    # --- What shows

    def look(self):
        """How the contrast and the backlight are now."""
        nominal = self.params["volts"] / 5
        contrast, ghost = 1.0, 0.0
        if self.pin("VO").connected:
            across = (self.supply - self.pin("VO").volts) / nominal
            contrast = min(max((across - 2.6) / 1.2, 0.0), 1.0)
            ghost = min(max((across - 4.7) / 3, 0.0), 0.5)
        self.contrast += (contrast - self.contrast) * SMOOTH
        self.ghost += (ghost - self.ghost) * SMOOTH
        self.light += (self.backlight() - self.light) * SMOOTH
        self.draw()
        self.after(LOOK, self.look)

    def backlight(self):
        volts = self.pin("A").volts - self.pin("K").volts
        volts -= LED_VOLTS * self.params["volts"] / 5
        return min(max(volts / LED_OHMS / LED_FULL, 0.0), 1.0)

    def blink(self):
        self.blink_off = not self.blink_off
        self.after(BLINK, self.blink)

    def draw_soon(self):
        """Once for all that is written at about this time."""
        if not self.drawing:
            self.drawing = True
            self.after(1e-3, self.draw)

    def draw(self):
        self.drawing = False
        cells = tuple(self.cells()) if self.on else ()
        levels = (round(v * LEVELS) / LEVELS for v in (self.contrast, self.ghost, self.light))
        frame = Frame(cells, *levels)
        if frame != self.params["screen"].frame:
            self.params["screen"].frame = frame

    def cells(self):
        for line in range(self.lines):
            if line % 2 and not self.two_lines:
                yield from [bytes(8)] * self.columns
                continue
            for column in range(self.columns):
                # A third and fourth line are the first two carried on
                place = column + self.columns * (line // 2) + self.shift
                address = 0x40 * (line % 2) + place % 40 if self.two_lines else place % 80
                code = self.text[address]
                dots = font.shape(code)
                if code < 0x10:
                    dots = bytes(self.shapes[8 * (code & 7) : 8 * (code & 7) + 8])
                if address == self.address and not self.in_shapes:
                    if self.blinks and self.blink_off:
                        dots = b"\x1f" * 8
                    elif self.cursor:
                        dots = dots[:7] + b"\x1f"
                yield dots


class Wire:
    """A pin of the display that only the backpack's chip is on. That holds it low, or lets it
    be high, and what the display drives counts then."""

    def __init__(self):
        self.held = self.high = True
        self.driven: bool | None = None
        self.volts, self.connected = 0.0, False
        self.watch = lambda action: setattr(self, "watcher", action)
        self.watcher = lambda high: None

    def drive(self, high):
        self.driven = high
        self.settle()

    def release(self):
        self.drive(None)

    def settle(self):
        high = self.held and self.driven is not False
        if high != self.high:
            self.high = high
            self.watcher(high)


class BackpackModel(Hd44780Model):
    WIRES = ("RS", "RW", "E", "light", "D4", "D5", "D6", "D7")

    def start(self):
        self.wires = {name: Wire() for name in (*self.WIRES, "D0", "D1", "D2", "D3", "VO")}
        super().start()
        for name in ("SDA", "SCL"):
            self.pin(name).pull(up=MODULE_PULL_UP)
        I2cTarget(self, self.pin("SDA"), self.pin("SCL"), lambda: self.params["address"], self)

    def pin(self, name):
        return self.wires.get(name) or super().pin(name)

    def backlight(self):
        return float(self.wires["light"].high)

    # --- What I2cTarget asks for

    def begin(self, reading):
        return True

    def receive(self, byte):
        # The enable pin last if it rises, and first if it falls, so that it finds the others set
        order = sorted(range(8), key=lambda i: (i == 2) == bool(byte & 4))
        for i in order:
            wire = self.wires[self.WIRES[i]]
            wire.held = bool(byte >> i & 1)
            wire.settle()
        return True

    def send(self):
        return sum(self.wires[name].high << i for i, name in enumerate(self.WIRES))

    def end(self):
        pass


# Glass without and with its light, and its dots without and with it
GLASS = {
    "green": ((92, 106, 60), (172, 206, 38), (34, 44, 30), (30, 42, 24)),
    "blue": ((22, 32, 74), (24, 70, 214), (70, 84, 130), (236, 244, 255)),
}


class Module(NamedTuple):
    """A module's sizes in life, in mm, its screen centred on it."""

    board: tuple[float, float]
    bezel: tuple[float, float]
    window: tuple[float, float]
    pitch: tuple[float, float]  # from one character to the next
    dot: tuple[float, float]  # from one dot to the next


class CharacterDisplay(Display, Family):
    role = "characterlcd"
    signals = (
        ("RS",), ("RW", "R/W", "R/~{W}"), ("E",), *DATA, ("VO", "Vo"),
        ("A", "LED(+)", "LEDA", "A/VEE"), ("K", "LED(-)", "LEDK"),
    )  # fmt: skip
    # size: columns and lines. volts: its supply. glass: the usual colour. scale: on the sheet
    _TWO = {
        "size": (16, 2), "scale": 0.6,
        "module": Module((80, 36), (71.3, 26), (64.5, 16), (3.55, 5.95), (0.6, 0.7)),
    }  # fmt: skip
    variants = (
        Variant(
            "LCD 16x2", {f"Display_Character:{s}" for s in ("WC1602A", "RC1602A", "LCD-016N002L")},
            volts=5.0, glass="green", **_TWO,
        ),
        Variant("LCD 16x2 blue", {"Display_Character:HY1602E"}, volts=5.0, glass="blue", **_TWO),
        Variant(
            "LCD 20x4", {"Display_Character:NHD-0420H1Z"}, volts=5.0, glass="blue",
            size=(20, 4), scale=0.6,
            module=Module((98, 60), (96.8, 39.3), (77, 26.5), (3.55, 5.35), (0.6, 0.6)),
        ),
    )  # fmt: skip

    def params(self, part):
        variant = self.variant(part)
        glass = color(part, variant["glass"], GLASS)
        return {**self.wired(part), **variant.data, "glass": glass, "screen": Screen()}

    def least_supply(self, params):
        return 2.7

    def model(self, params):
        return Hd44780Model(params)

    def spice(self, name, nodes, params):
        lines, at = super().spice(name, nodes, params), dict(zip(params["wired"], nodes))
        if "A" in at and "K" in at:  # the backlight: LEDs with their resistor
            volts = LED_VOLTS * params["volts"] / 5
            across = f"v({at['A']},{at['K']})"
            lines.append(
                f"bl{name} {at['A']} {at['K']} i = max({across} - {volts:g}, 0) / {LED_OHMS:g}"
            )
        return lines

    def picture(self, params):
        frame, module = params["screen"].frame, params["module"]
        columns, rows = params["size"]
        dark, lit, dark_dot, lit_dot = GLASS[params["glass"]]
        light = frame.light if frame else 0.0
        glass, dot = blend(dark, lit, light), blend(dark_dot, lit_dot, light)
        (wide, high), (bezel_w, bezel_h), (window_w, window_h) = module[:3]
        shapes = board(wide, high, 16, left=8.0)
        x, y = (wide - bezel_w) / 2, (high - bezel_h) / 2 + 1.2
        for tab in (0.14, 0.38, 0.62, 0.86):  # bent through the board to hold the bezel
            for edge in (y - 0.9, y + bezel_h - 0.3):
                shapes.append(Box(x + bezel_w * tab - 1.5, edge, 3, 1.2, (54, 57, 60)))
        shapes.append(Box(x, y, bezel_w, bezel_h, (24, 25, 27), 0.8))
        shapes.append(Box(x + 0.5, y + 0.5, bezel_w - 1, bezel_h - 1, (40, 42, 45), 0.6))
        x, y = x + (bezel_w - window_w) / 2, y + (bezel_h - window_h) / 2
        shapes.append(Box(x - 0.6, y - 0.6, window_w + 1.2, window_h + 1.2, (12, 13, 14), 0.8))
        shapes.append(Box(x, y, window_w, window_h, glass, 0.5))

        (pitch_x, pitch_y), (dot_x, dot_y) = module.pitch, module.dot
        x += (window_w - pitch_x * (columns - 1) - 5 * dot_x) / 2
        y += (window_h - pitch_y * (rows - 1) - 8 * dot_y) / 2
        cells = frame.cells if frame else ()
        # Unlit dots show as faint boxes, more so with too much contrast
        faint = blend(glass, dot, max(frame.ghost, 0.05) if frame else 0.03)
        ink = blend(glass, dot, frame.contrast if frame else 0.0)
        for i in range(columns * rows):
            left, top = x + pitch_x * (i % columns), y + pitch_y * (i // columns)
            shapes.append(Box(left, top, 5 * dot_x - 0.05, 8 * dot_y - 0.05, faint))
        if ink != glass:
            for i, dots in enumerate(cells):
                left, top = x + pitch_x * (i % columns), y + pitch_y * (i // columns)
                for row, bits in enumerate(dots):
                    for column in range(5):
                        if bits >> (4 - column) & 1:
                            at = (left + column * dot_x, top + row * dot_y)
                            shapes.append(Box(*at, dot_x - 0.05, dot_y - 0.05, ink))
        return scaled(wide, high, shapes, params["scale"])


class BackpackDisplay(CharacterDisplay):
    """With a PCF8574 on the module, so only its supply and I2C are brought out."""

    role = "backpacklcd"
    signals = (("SDA",), ("SCL",))
    variants = tuple(
        Variant(f"{v.name} I2C", {f"KiSim:{v.name.replace(' ', '_')}_I2C"}, address=0x27, **v.data)
        for v in CharacterDisplay.variants
        if v.name in ("LCD 16x2", "LCD 20x4")
    )

    def supply_amps(self, params):
        return 20e-3  # most of it the backlight

    def model(self, params):
        return BackpackModel(params)


KINDS = (CharacterDisplay(), BackpackDisplay())
