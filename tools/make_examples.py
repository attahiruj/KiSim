"""Build the example schematics in examples/, through a headless KiCad 11.

    .venv/bin/python tools/make_examples.py [name ...]

Each example is described below as stock library parts and where they sit, the wires between
them, where ground symbols go, and names to put on some of the wires. A point is a pin, such as
"R1.2" or "D1.K", or a place in grid steps. KiCad itself places everything, so the files are
exactly as KiCad writes them. Junction dots go where three or more wire ends and pins meet.

Each part also says which net each of its pins is on. Once the sheet is drawn, the nets KiCad sees
are checked against that, so a wire drawn wrong stops the build, and the circuit is checked to
build as Start would build it. Text goes beside the parts, by sheet_text.py.

ac_dc_blinker, scope_bench and dc_parts have been rearranged by hand since, so building one again
loses that: change their sheets in KiCad instead, then run sheet_text.py on them.

Needs KiCad 11's kicad-cli (KICAD_CLI if it is not the one on PATH), and KiSim's symbol library
in KiCad's global symbol libraries for the oscilloscope (as `KiSim` or `PCM_KiSim`).
"""

from __future__ import annotations

import json
import sys
import uuid
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import kipy.schematic_types as st
import sheet_text
from kipy.common_types import TitleBlockInfo
from kipy.geometry import Vector2
from kipy.proto.common.types import LibraryType
from kipy.proto.common.types.enums_pb2 import HorizontalAlignment
from kipy.proto.schematic.schematic_types_pb2 import SchematicLabelSpinStyle as Spin
from kipy.proto.schematic.schematic_types_pb2 import SchematicLineType
from kipy.proto.schematic.schematic_types_pb2 import SchematicSymbolOrientation as O
from support.kicad import open_kicad

from kisim.circuit import convert, model
from kisim.kicad import link
from kisim.kicad.symbols import _apply, _matrix

GRID = 2.54  # mm
GROUND = "GND"
TEMPLATE = ROOT / "examples" / "led_button" / "led_button.kicad_pro"
EMPTY = """(kicad_sch
\t(version 20261130)
\t(generator "eeschema")
\t(generator_version "11.0")
\t(uuid "{uuid}")
\t(paper "{paper}")
\t(lib_symbols)
\t(sheet_instances
\t\t(path "/"
\t\t\t(page "1")
\t\t)
\t)
\t(embedded_fonts no)
)
"""
TURNS = {0: O.SSO_0, 90: O.SSO_90, 180: O.SSO_180, 270: O.SSO_270}

Point = str | tuple[float, float]  # "R1.2", or grid steps


@dataclass
class P:
    """A part: library symbol, reference, place in grid steps, nets by pin name or number (None
    for a pin left unconnected), Value, rotation, and fields to set, such as Sim.Params."""

    symbol: str
    reference: str
    at: tuple[float, float]
    nets: dict[str, str | None]
    value: str = ""
    turn: int = 0
    fields: dict[str, str] = field(default_factory=dict)


@dataclass
class Example:
    name: str
    title: str
    notes: str  # shown on the sheet
    parts: list[P]
    wires: list[list[Point]]  # each a run of straight wires through its points
    grounds: list[Point]  # a ground symbol at each
    labels: list[tuple[str, Point]]  # a net name on a wire, read from the left
    notes_at: tuple[float, float] = (8, 66)
    revision: str = "2"  # raise it, with the date, when an example changes
    date: str = "2026-12-24"
    paper: str = "A4"


def _parallel_lcd(reference: str, symbol: str, x: float, enable: str, value: str):
    """One of display_stress's LCDs on shared data lines, with what it is wired to: its part, wires,
    grounds and labels. The symbols differ in their pins' names and places."""
    names, rows, light = {
        "WC1602A": (("E", "R/W", "RS", "D", "VO", "LED(+)", "LED(-)"), (14, 15, 16), (17, 18)),
        "HY1602E": (("E", "R/~{W}", "RS", "DB", "Vo", "LEDA", "LEDK"), (14, 16, 17), (20, 21)),
        "NHD-0420H1Z": (("E", "R/W", "RS", "DB", "VO", "A", "K"), (16, 15, 14), (23, 22)),
    }[symbol]
    e, rw, rs, data, vo, anode, cathode = names
    bus = {f"{data}{i}": f"DB{i}" for i in range(4, 8)}
    nets = {"VSS": GROUND, "VDD": "5V", rw: GROUND, rs: "RS", e: enable, **bus}
    nets |= {vo: "VO", anode: "5V", cathode: GROUND}
    part = P(f"Display_Character:{symbol}", reference, (x, 20), nets, value)
    pin = reference + "."
    far = x + (11 if symbol == "HY1602E" else 7)  # beyond the text beside it
    wires = [
        [pin + "VDD", (x, 9), (far, 9), (far, light[0]), pin + anode],
        [pin + cathode, (x + 5.5, light[1])],
        [pin + rw, (x - 11, rows[1]), (x - 11, 29)],
        [(x - 9, rows[0]), pin + e],
        [(x - 9, rows[2]), pin + rs],
        *([(x - 9, 23 + i), f"{pin}{data}{4 + i}"] for i in range(4)),
    ]
    labels = [("5V", (x + 2, 9)), (enable, (x - 8, rows[0])), ("RS", (x - 8, rows[2]))]
    labels += [(f"DB{4 + i}", (x - 8, 23 + i)) for i in range(4)]
    if symbol == "NHD-0420H1Z":  # its contrast pin is on top
        wires.append([pin + vo, (x + 1, 11), (x + 5, 11)])
        labels.append(("VO", (x + 2, 11)))
    else:
        wires.append([pin + vo, (x + 6, 14)])
        labels.append(("VO", (x + 4, 14)))
    return part, wires, [pin + "VSS", (x + 5.5, light[1]), (x - 11, 29)], labels


def _display_stress() -> Example:
    """The LCDs are in a row, the OLEDs in one below it, and the processors at the bottom, so that a
    picture of the upper part has all displays on it."""
    parts, wires, grounds, labels = [], [], [], []

    def add(more_parts=(), more_wires=(), more_grounds=(), more_labels=()):
        parts.extend(more_parts)
        wires.extend(more_wires)
        grounds.extend(more_grounds)
        labels.extend(more_labels)

    for lcd in (
        ("DS1", "WC1602A", 18, "E1", "LCD 16x2"),
        ("DS2", "HY1602E", 54, "E2", "LCD 16x2 blue"),
        ("DS3", "NHD-0420H1Z", 90, "E3", "LCD 20x4"),
    ):
        part, *rest = _parallel_lcd(*lcd)
        add([part], *rest)

    # The displays on I2C, by the number of their bus
    def i2c(n):
        return {"GND": GROUND, "VCC": "5V", "SDA": f"SDA{n}", "SCL": f"SCL{n}"}

    for reference, symbol, value, n, x, y, order in (
        ("DS4", "LCD_16x2_I2C", "LCD 16x2 I2C", 1, 122, 15, ("VCC", "SDA", "SCL")),
        ("DS6", "LCD_20x4_I2C", "LCD 20x4 I2C", 2, 122, 37, ("VCC", "SDA", "SCL")),
        ("DS5", "OLED_128x64_I2C", "OLED 0.96in", 1, 20, 66, ("VCC", "SCL", "SDA")),
    ):
        nets, left = i2c(n), x - 11
        add(
            [P(f"KiSim:{symbol}", reference, (x, y), nets, value)],
            [
                [f"{reference}.GND", (left - 2, y - 1), (left - 2, y + 4)],
                *([(left, y + i), f"{reference}.{pin}"] for i, pin in enumerate(order)),
            ],
            [(left - 2, y + 4)],
            [(nets[pin], (left + 1, y + i)) for i, pin in enumerate(order)],
        )
    x, y = 128, 74  # its picture goes above it, level with the other two
    add(
        [P("Display_Graphic:ER_OLEDM0.91_1x-I2C", "DS7", (x, y), i2c(2), "OLED 0.91in")],
        [
            ["DS7.VCC", (x, y - 6), (x + 5, y - 6)],
            [(x - 10, y - 1), "DS7.SCL"],
            [(x - 10, y + 1), "DS7.SDA"],
        ],
        ["DS7.GND"],
        [("5V", (x + 2, y - 6)), ("SCL2", (x - 9, y - 1)), ("SDA2", (x - 9, y + 1))],
    )

    # The bare panel, at 3.3 V as its processor
    x, y = 72, 66
    low = {"BS0": -8, "BS1": -7, "BS2": -6, "R/~{W}": -1, "E/~{RD}": 0}
    bus = {"~{CS}": ("CS", -4), "~{RES}": ("RES", -3), "D/~{C}": ("DC", -2)}
    bus |= {"D0": ("SCK", 2), "D1": ("MOSI", 3)}
    nets = {**dict.fromkeys((*low, "1", "VSS", "VLSS"), GROUND), "VBAT": "3V3", "VDD": "3V3"}
    nets |= {pin: net for pin, (net, _) in bus.items()}
    add(
        [P("Display_Graphic:OLED-128O064D", "DS8", (x, y), nets, "OLED panel")],
        [
            ["DS8.BS0", (x - 14, y - 8), (x - 14, y + 7)],
            *([f"DS8.{pin}", (x - 14, y + row)] for pin, row in low.items() if pin != "BS0"),
            *([(x - 12, y + row), f"DS8.{pin}"] for pin, (_, row) in bus.items()),
            ["DS8.VBAT", (x - 1, y - 17), (x + 6, y - 17)],
            ["DS8.VDD", (x, y - 17)],
            ["DS8.1", "DS8.VLSS"],
        ],
        [(x - 14, y + 7), "DS8.VSS"],
        [("3V3", (x + 2, y - 17)), *((net, (x - 11, y + row)) for net, row in bus.values())],
    )

    # U1, for the LCDs on shared lines, and their contrast
    x, y = 17, 96
    lines = {"D2": "DB7", "D3": "DB6", "D4": "DB5", "D5": "DB4"}
    lines |= {"D9": "E3", "D10": "E2", "D11": "E1", "D12": "RS"}
    add(
        [
            P(
                "MCU_Module:Arduino_UNO_R3",
                "U1",
                (x, y),
                {"+5V": "5V", "3V3": "3V3", "6": GROUND, **lines},
                fields={"KiSim.Firmware": "parallel/parallel.ino.hex"},
            ),
            P(
                "Device:R_Potentiometer",
                "RV1",
                (x + 11, y - 6),
                {"1": "5V", "2": "VO", "3": GROUND},
                "10k",
                fields={"KiSim.Position": "0.1"},
            ),
        ],
        [
            ["U1.+5V", (x + 2, y - 11), (x + 11, y - 11), "RV1.1"],
            ["U1.3V3", (x + 1, y - 13), (x - 5, y - 13)],
            ["RV1.2", (x + 16, y - 6)],
            *([(x - 11, y - 6 + int(pin[1:])), f"U1.{pin}"] for pin in lines),
        ],
        ["U1.6", "RV1.3"],
        [
            *(("5V", (x + 4, y - 11)), ("3V3", (x - 4, y - 13)), ("VO", (x + 14, y - 6))),
            *((net, (x - 10, y - 6 + int(pin[1:]))) for pin, net in lines.items()),
        ],
    )

    # U2 and U3, with the same program
    for n, x in ((1, 48), (2, 76)):
        board, small = f"U{n + 1}", n == 2
        nets = {"+5V": "5V", "13": f"SDA{n}", "14": f"SCL{n}", "6": GROUND}
        add(
            [
                P(
                    "MCU_Module:Arduino_UNO_R3",
                    board,
                    (x, y),
                    {**nets, "D2": GROUND} if small else nets,
                    fields={"KiSim.Firmware": "i2c/i2c.ino.hex"},
                )
            ],
            [
                [f"{board}.+5V", (x + 2, y - 12), (x + 7, y - 12)],
                [f"{board}.13", (x + 11, y + 4)],
                [f"{board}.14", (x + 11, y + 5)],
                *([[f"{board}.D2", (x - 7, y - 4), (x - 7, y - 1)]] if small else []),
            ],
            [f"{board}.6", *([(x - 7, y - 1)] if small else [])],
            [("5V", (x + 4, y - 12)), (f"SDA{n}", (x + 7, y + 4)), (f"SCL{n}", (x + 7, y + 5))],
        )

    x, y = 101, 95
    spi = {"PB0": "RES", "PB1": "DC", "PB2": "CS", "PB3": "MOSI", "PB5": "SCK"}
    add(
        [
            P(
                "MCU_Microchip_ATmega:ATmega328P-P",
                "U4",
                (x, y),
                {"VCC": "3V3", "AVCC": "3V3", "8": GROUND, **spi},
                fields={"KiSim.Firmware": "spi/spi.ino.hex", "KiSim.Clock": "8MHz"},
            )
        ],
        [
            ["U4.VCC", (x, y - 17), (x + 6, y - 17)],
            ["U4.AVCC", (x + 1, y - 17)],
            *([f"U4.{pin}", (x + 12, y - 12 + int(pin[2]))] for pin in spi),
        ],
        ["U4.8"],
        [
            ("3V3", (x + 2, y - 17)),
            *((net, (x + 8, y - 12 + int(pin[2]))) for pin, net in spi.items()),
        ],
    )
    return Example(
        "display_stress",
        "Every display at once: a stress test",
        "KiSim example: a stress test with every display KiSim has, at once\n"
        "\n"
        "Each processor goes through tests of 3 seconds: every character, all dots on\n"
        "and off, checkerboards, noise, text, lines, a cube, and scrolling.\n"
        "\n"
        "U1 writes to DS1, DS2 and DS3, which share their data lines.\n"
        "U2 (DS4, DS5) and U3 (DS6, DS7) run the same program, each on its own I2C\n"
        "bus. Pin 2 on ground tells U3 that it has the 20x4 and the small OLED.\n"
        "U4 draws on the bare panel DS8 over SPI, at 3.3 V.\n"
        "\n"
        "Press Start. RV1 is the contrast of DS1 to DS3. Click a processor for its serial\n"
        "monitor: it tells how often each test drew. This is more than KiSim can run in\n"
        "real time.",
        parts,
        wires,
        grounds,
        labels,
        notes_at=(118, 89),
        revision="2",
        date="2026-12-25",
        paper="A3",
    )


EXAMPLES = [
    _display_stress(),
    Example(
        "ac_dc_blinker",
        "AC to DC, with a blinking LED pair",
        "KiSim example: AC to DC, then two LEDs that blink in turn\n"
        "\n"
        "Left to right: V1 is 12 V AC at 50 Hz, through the switch SW1 and the fuse F1.\n"
        "The bridge D1, D2, D4, D5 rectifies it, C1 smooths it to about 10.4 V (DCP), and R1 with\n"
        "the zener D3 holds VREG near 9.1 V. Q1 and Q2 form an astable multivibrator:\n"
        "C2 and C3 cross-couple them, so D6 and D7 light in turn, about once a second.\n"
        "\n"
        "SC1's inputs are left unwired, so it shows the probes instead: VM1 across the AC,\n"
        "TP1 on DCP with its ripple, TP2 on VREG, TP3 on Q1's collector.\n"
        "\n"
        "Press Start: the scope opens on its own. Click SW1 to switch the AC on, and watch\n"
        "C1 charge and the LEDs start. Click SW1 again: C1 discharges and the blinking stops.\n"
        "Click F1, the fuse, to blow it, and again to replace it.\n"
        "\n"
        "F1 may also blow by itself as you switch on: the empty C1 draws a surge of several\n"
        "amps for a few milliseconds, far above F1's 500 mA. KiSim checks the fuse only about 20\n"
        "times a second, so whether it sees the surge is chance. Once C1 has charged, F1 carries\n"
        "about 0.2 A at its peaks. If it blows, click F1 to replace it.",
        [
            P(
                "Simulation_SPICE:VSIN",
                "V1",
                (10, 27.5),
                {"+": "AC_IN", "-": "AC2"},
                "12 V, 50 Hz",
                fields={"Sim.Params": "dc=0 ampl=12 f=50"},
            ),
            P("Switch:SW_SPST", "SW1", (15, 21), {"1": "AC_IN", "2": "AC_SW"}, "Power"),
            P("Device:Fuse", "F1", (21, 21), {"1": "AC_SW", "2": "AC1"}, "500mA", turn=90),
            P(
                "Simulation_SPICE:VOLTMETER_DIFF",
                "VM1",
                (28, 27),
                {"+": "AC1", "-": "AC2", "out": None},
                "AC",
            ),
            P("Device:D", "D1", (34, 17), {"A": "AC1", "K": "DCP"}, "1N4007", turn=270),
            P("Device:D", "D4", (34, 25), {"A": GROUND, "K": "AC1"}, "1N4007", turn=270),
            P("Device:D", "D2", (41, 17), {"A": "AC2", "K": "DCP"}, "1N4007", turn=270),
            P("Device:D", "D5", (41, 25), {"A": GROUND, "K": "AC2"}, "1N4007", turn=270),
            P("Connector:TestPoint", "TP1", (47, 10), {"1": "DCP"}, "DCP"),
            P("Device:C_Polarized", "C1", (50, 16.5), {"1": "DCP", "2": GROUND}, "470u"),
            P("Device:R", "R1", (54.5, 12), {"1": "DCP", "2": "VREG"}, "100", turn=90),
            P("Device:D_Zener", "D3", (60, 16.5), {"K": "VREG", "A": GROUND}, "9V1", turn=270),
            P("Connector:TestPoint", "TP2", (64, 10), {"1": "VREG"}, "VREG"),
            P("Device:R", "R2", (70, 15.5), {"1": "VREG", "2": "Q1B"}, "68k"),
            P("Device:R", "R3", (75, 15.5), {"1": "VREG", "2": "LA1"}, "470"),
            P("Device:LED", "D6", (75, 21.5), {"A": "LA1", "K": "Q1C"}, "LED red", turn=90),
            P(
                "Transistor_BJT:BC547",
                "Q1",
                (74, 33),
                {"C": "Q1C", "B": "Q1B", "E": GROUND},
                "BC547",
            ),
            P("Connector:TestPoint", "TP3", (78, 25), {"1": "Q1C"}, "Q1C", turn=270),
            P("Device:C", "C3", (80.5, 28.5), {"1": "Q1C", "2": "Q2B"}, "10u", turn=90),
            P("Device:R", "R4", (86, 15.5), {"1": "VREG", "2": "Q2B"}, "47k"),
            P("Device:R", "R5", (91, 15.5), {"1": "VREG", "2": "LA2"}, "470"),
            P("Device:LED", "D7", (91, 21.5), {"A": "LA2", "K": "Q2C"}, "LED green", turn=90),
            P(
                "Transistor_BJT:BC547",
                "Q2",
                (90, 33),
                {"C": "Q2C", "B": "Q2B", "E": GROUND},
                "BC547",
            ),
            P("Device:C", "C2", (82.5, 40), {"1": "Q1B", "2": "Q2C"}, "10u", turn=90),
            P(
                "KiSim:Oscilloscope",
                "SC1",
                (14, 50),
                {"A": None, "B": None, "C": None, "D": None},
                "Oscilloscope",
            ),
        ],
        wires=[
            # The AC side: V1, the switch, the fuse, into the bridge; and back from it
            ["V1.+", (10, 21), "SW1.1"],
            ["SW1.2", "F1.1"],
            ["F1.2", (34, 21)],
            [(28, 21), "VM1.+"],
            ["VM1.-", (28, 36)],
            ["V1.-", (10, 36), (45, 36), (45, 21), (41, 21)],
            # The bridge's two legs
            ["D1.A", "D4.K"],
            ["D2.A", "D5.K"],
            # DCP, then VREG along the top
            ["D1.K", (34, 12), "R1.1"],
            ["D2.K", (41, 12)],
            ["TP1.1", (47, 12)],
            [(50, 12), "C1.1"],
            ["R1.2", (91, 12), "R5.1"],
            [(60, 12), "D3.K"],
            ["TP2.1", (64, 12)],
            [(70, 12), "R2.1"],
            [(75, 12), "R3.1"],
            [(86, 12), "R4.1"],
            # Q1: its LED and base resistor
            ["R3.2", "D6.A"],
            ["D6.K", "Q1.C"],
            ["R2.2", (70, 33), "Q1.B"],
            [(75, 25), "TP3.1"],
            # Q2
            ["R5.2", "D7.A"],
            ["D7.K", "Q2.C"],
            ["R4.2", (86, 33), "Q2.B"],
            # The cross-coupling: Q1's collector to Q2's base, Q2's collector to Q1's base
            [(75, 28.5), "C3.1"],
            ["C3.2", (86, 28.5)],
            [(91, 27), (95, 27), (95, 40), "C2.2"],
            ["C2.1", (70, 40), (70, 33)],
        ],
        grounds=["D4.A", "D5.A", "C1.2", "D3.A", "Q1.E", "Q2.E"],
        labels=[("AC1", (30, 21)), ("AC2", (20, 36)), ("DCP", (35, 12)), ("VREG", (66, 12))],
        notes_at=(24, 46),
    ),
    Example(
        "scope_bench",
        "Oscilloscope bench: pulse, RC, RL and a sine",
        "KiSim example: the oscilloscope with its inputs wired\n"
        "\n"
        "V1 is a 1 kHz, 0 to 5 V pulse.\n"
        "A shows it; B the RC filter R1 C1; C the RL circuit R2 L1, whose inductor kicks back at each edge.\n"
        "V2 is a 3 kHz sine, and RV1 sets how much of it reaches D.\n"
        "\n"
        "Press Start, then try: Autoset;\n"
        "Math A-B; Cursors; XY; Single.\n"
        "Click RV1 to turn it a tenth at a time, or - and + for 1 %: D grows and shrinks.\n"
        "Click SW1 to load the RC filter with R3: B shrinks.",
        [
            P(
                "Simulation_SPICE:VPULSE",
                "V1",
                (8, 16),
                {"+": "PULSE", "-": GROUND},
                "5 V, 1 kHz",
                fields={"Sim.Params": "y1=0 y2=5 td=0 tr=1u tf=1u tw=0.5m per=1m"},
            ),
            P("Device:R", "R1", (18.5, 20), {"1": "PULSE", "2": "RC"}, "1k", turn=90),
            P("Device:C", "C1", (24, 23.5), {"1": "RC", "2": GROUND}, "100n"),
            P("Switch:SW_SPST", "SW1", (32, 24), {"1": "RC", "2": "LOAD"}, "Load", turn=270),
            P("Device:R", "R3", (32, 29.5), {"1": "LOAD", "2": GROUND}, "470"),
            P("Device:R", "R2", (18.5, 36), {"1": "PULSE", "2": "RL"}, "100", turn=90),
            P("Device:L", "L1", (24, 39.5), {"1": "RL", "2": GROUND}, "10m"),
            P(
                "Simulation_SPICE:VSIN",
                "V2",
                (8, 52),
                {"+": "SINE", "-": GROUND},
                "2 V, 3 kHz",
                fields={"Sim.Params": "dc=0 ampl=2 f=3k"},
            ),
            P(
                "Device:R_Potentiometer",
                "RV1",
                (20, 50),
                {"1": "SINE", "2": "WIPER", "3": GROUND},
                "10k",
            ),
            P(
                "KiSim:Oscilloscope",
                "SC1",
                (60, 30),
                {"A": "PULSE", "B": "RC", "C": "RL", "D": "WIPER"},
                "Oscilloscope",
            ),
        ],
        wires=[
            ["V1.+", (8, 10), (48, 10), (48, 28.5), "SC1.A"],
            [(14, 10), (14, 36), "R2.1"],
            [(14, 20), "R1.1"],
            ["R1.2", (46, 20), (46, 29.5), "SC1.B"],
            [(24, 20), "C1.1"],
            [(32, 20), "SW1.1"],
            ["SW1.2", "R3.1"],
            ["R2.2", (46, 36), (46, 30.5), "SC1.C"],
            [(24, 36), "L1.1"],
            ["V2.+", (8, 48), (20, 48), "RV1.1"],
            ["RV1.2", (48, 50), (48, 31.5), "SC1.D"],
        ],
        grounds=["V1.-", "C1.2", "R3.2", "L1.2", "V2.-", "RV1.3"],
        labels=[
            ("PULSE", (30, 10)),
            ("RC", (37, 20)),
            ("RL", (30, 36)),
            ("SINE", (11, 48)),
            ("WIPER", (30, 50)),
        ],
        notes_at=(70, 14),
    ),
    Example(
        "dc_parts",
        "Clickable parts at DC",
        "KiSim example: Various parts, solved as DC steady states.\n"
        "\n"
        "SW1 switches the 9 V battery on to the RAIL along the top; the fuse F1 (250 mA)\n"
        "protects it. BT1's - and + buttons change the battery's voltage; double-click the value\n"
        "between them to type one.\n"
        "Left to right:\n"
        "- Click SW2 to overload the battery through R1: F1 blows. Click F1 to replace it.\n"
        "- Click RV1 to turn it a tenth at a time, or - and + for 1 %: past halfway, Q1 lights LP1,\n"
        "  brighter at each click. R2 keeps Q1's gate between 0 and 2.8 V.\n"
        "- Click SW3 to send current to the red LED D2 or the green D1.\n"
        "- Click SW4 to sound the buzzer BZ1. To hold it, click, then press again and hold.\n"
        "- The zener D3 holds TP1 at 5.1 V.\n"
        "- I1, on its own, pushes 1 mA through R5, so TP2 reads 2.2 V. Step it with I1's - and +.\n"
        "Click any part or wire to read its voltage and current in KiSim's window.",
        [
            P("Device:Battery", "BT1", (8, 18), {"+": "BAT", "-": GROUND}, "9V"),
            P("Switch:SW_SPST", "SW1", (13, 10), {"1": "BAT", "2": "SW"}, "Power"),
            P("Device:Fuse", "F1", (19, 10), {"1": "SW", "2": "RAIL"}, "250mA", turn=90),
            P("Device:C_Polarized", "C1", (24, 14.5), {"1": "RAIL", "2": GROUND}, "100u"),
            P(
                "Switch:SW_Push",
                "SW2",
                (30, 15),
                {"1": "RAIL", "2": "SHORT"},
                "Overload",
                turn=270,
            ),
            P("Device:R", "R1", (30, 20.5), {"1": "SHORT", "2": GROUND}, "22"),
            P("Device:R", "R2", (38, 13.5), {"1": "RAIL", "2": "POT"}, "22k"),
            P(
                "Device:R_Potentiometer",
                "RV1",
                (38, 19),
                {"1": "POT", "2": "GATE", "3": GROUND},
                "10k",
            ),
            P("Device:Lamp", "LP1", (47, 13), {"1": "RAIL", "2": "LAMP"}, "9V 100mA", turn=180),
            P(
                "Transistor_FET:2N7000",
                "Q1",
                (46, 19),
                {"D": "LAMP", "G": "GATE", "S": GROUND},
                "2N7000",
            ),
            P("Device:R", "R3", (60, 13.5), {"1": "RAIL", "2": "COM"}, "680"),
            P(
                "Switch:SW_SPDT",
                "SW3",
                (60, 19),
                {"B": "COM", "A": "RED", "C": "GREEN"},
                "Colour",
                turn=270,
            ),
            P("Device:LED", "D1", (56, 26), {"A": "GREEN", "K": GROUND}, "LED green", turn=90),
            P("Device:LED", "D2", (64, 26), {"A": "RED", "K": GROUND}, "LED red", turn=90),
            P("Switch:SW_Push", "SW4", (72, 15), {"1": "RAIL", "2": "BUZZ"}, "Buzz", turn=270),
            P("Device:Buzzer", "BZ1", (73, 20), {"+": "BUZZ", "-": GROUND}, "9V 30mA"),
            P("Device:R", "R4", (80, 13.5), {"1": "RAIL", "2": "ZEN"}, "1k"),
            P("Device:D_Zener", "D3", (80, 19.5), {"K": "ZEN", "A": GROUND}, "5V1", turn=270),
            P("Connector:TestPoint", "TP1", (86, 16.5), {"1": "ZEN"}, "5V1", turn=270),
            # A current source drives current out of its pin 2, as in SPICE and KiCad
            P(
                "Simulation_SPICE:IDC",
                "I1",
                (92, 20),
                {"2": "ISRC", "1": GROUND},
                "1mA",
                turn=180,
                fields={"Sim.Params": "dc=1m"},
            ),
            P("Device:R", "R5", (98, 20), {"1": "ISRC", "2": GROUND}, "2.2k"),
            P("Connector:TestPoint", "TP2", (95, 13), {"1": "ISRC"}, "2V2"),
        ],
        wires=[
            ["BT1.+", (8, 10), "SW1.1"],
            ["SW1.2", "F1.1"],
            ["F1.2", (80, 10), "R4.1"],
            [(24, 10), "C1.1"],
            [(30, 10), "SW2.1"],
            ["SW2.2", "R1.1"],
            [(38, 10), "R2.1"],
            ["R2.2", "RV1.1"],
            ["RV1.2", "Q1.G"],
            [(47, 10), "LP1.1"],
            ["LP1.2", "Q1.D"],
            [(60, 10), "R3.1"],
            ["R3.2", "SW3.B"],
            ["SW3.A", (61, 23), (64, 23), "D2.A"],
            ["SW3.C", (59, 23), (56, 23), "D1.A"],
            [(72, 10), "SW4.1"],
            ["SW4.2", "BZ1.+"],
            ["R4.2", "D3.K"],
            [(80, 16.5), "TP1.1"],
            ["I1.2", (92, 15), (98, 15), "R5.1"],
            ["TP2.1", (95, 15)],
        ],
        grounds=[
            "BT1.-",
            "C1.2",
            "R1.2",
            "RV1.3",
            "Q1.S",
            "D1.K",
            "D2.K",
            "BZ1.-",
            "D3.A",
            "I1.1",
            "R5.2",
        ],
        labels=[("RAIL", (51, 10)), ("ZEN", (81, 16.5)), ("ISRC", (96, 15))],
        notes_at=(8, 34),
    ),
    Example(
        "sensors",
        "Sensors: light, temperature and humidity",
        "KiSim example: sensors. Each has - and + buttons for what it senses; double-click the\n"
        "value between them to type one.\n"
        "\n"
        "Left to right:\n"
        "- A night light. Double-click the light on R2 and type 5 to make it darker: below 20 lx its\n"
        "  resistance is high enough for Q1 to light D1.\n"
        "- The LM35, U1, gives 10 mV per degree: 250 mV at 25 \u00b0C, on the scope's input B.\n"
        "- The thermistor TH1 falls as it warms: TP1 is at 2.5 V at 25 \u00b0C, and lower above.\n"
        "- The DHT11, U2, answers in bits on its DATA wire, on the scope's input A. A chip asks\n"
        "  by holding the wire low; here SW1 does. In the scope, press Autoset, click the\n"
        "  trigger's Level and type 2.5, then press Single. Click SW1: once it is back up, 40 bits\n"
        "  follow. Click U2 to choose whether its buttons change the temperature or the humidity.",
        [
            P(
                "Simulation_SPICE:VDC",
                "V1",
                (8, 16),
                {"+": "RAIL", "-": GROUND},
                "5V",
                fields={"Sim.Params": "dc=5"},
            ),
            P("Device:R", "R1", (18, 17.5), {"1": "RAIL", "2": "LIGHT"}, "47k"),
            P("Device:R_Photo", "R2", (18, 25.5), {"1": "LIGHT", "2": GROUND}, "GL5528"),
            P("Device:R", "R3", (25, 12.5), {"1": "RAIL", "2": "LED"}, "330"),
            P("Device:LED", "D1", (25, 16.5), {"A": "LED", "K": "Q1C"}, "LED white", turn=90),
            P(
                "Transistor_BJT:2N3904",
                "Q1",
                (24, 22),
                {"C": "Q1C", "B": "LIGHT", "E": GROUND},
                "2N3904",
            ),
            P(
                "Sensor_Temperature:LM35-LP",
                "U1",
                (36, 16),
                {"+V_{S}": "RAIL", "V_{OUT}": "LM35", "GND": GROUND},
                "LM35-LP",
            ),
            P("Device:R", "R4", (50, 13.5), {"1": "RAIL", "2": "NTC"}, "10k"),
            P("Device:Thermistor_NTC", "TH1", (50, 19.5), {"1": "NTC", "2": GROUND}, "10k"),
            P("Connector:TestPoint", "TP1", (57, 16.5), {"1": "NTC"}, "NTC", turn=270),
            P(
                "Sensor:DHT11",
                "U2",
                (62, 20),
                {"VDD": "RAIL", "DATA": "DATA", "NC": None, "GND": GROUND},
                "DHT11",
            ),
            P("Device:R", "R5", (67, 14.5), {"1": "RAIL", "2": "DATA"}, "4k7"),
            P("Switch:SW_Push", "SW1", (67, 24.5), {"1": "DATA", "2": GROUND}, "Ask", turn=270),
            P(
                "KiSim:Oscilloscope",
                "SC1",
                (80, 21.5),
                {"A": "DATA", "B": "LM35", "C": None, "D": None},
                "Oscilloscope",
            ),
        ],
        wires=[
            ["V1.+", (8, 10), (67, 10), "R5.1"],
            [(18, 10), "R1.1"],
            ["R1.2", "R2.1"],
            [(18, 22), "Q1.B"],
            [(25, 10), "R3.1"],
            ["R3.2", "D1.A"],
            ["D1.K", "Q1.C"],
            [(36, 10), "U1.+V_{S}"],
            ["U1.V_{OUT}", (44, 16), (44, 30), (72, 30), (72, 21), "SC1.B"],
            [(50, 10), "R4.1"],
            ["R4.2", "TH1.1"],
            [(50, 16.5), "TP1.1"],
            [(62, 10), "U2.VDD"],
            ["R5.2", (67, 20)],
            [(67, 20), "SW1.1"],
            ["U2.DATA", "SC1.A"],
            ["U2.GND", (62, 26)],
        ],
        grounds=["V1.-", "R2.2", "Q1.E", "U1.GND", "TH1.2", (62, 26), "SW1.2"],
        labels=[("RAIL", (10, 10)), ("DATA", (70, 20)), ("LM35", (46, 30))],
        notes_at=(8, 39),
    ),
    Example(
        "arduino_nightlight",
        "Arduino Uno: a night light with a serial port",
        "KiSim example: a night light, run by an Arduino Uno with a real sketch\n"
        "\n"
        "U1 runs nightlight/nightlight.ino, compiled to the .hex file beside it. The board has\n"
        "its own supply, as from USB, and gives 5 V to the light sensor.\n"
        "\n"
        "Press Start, then:\n"
        "- Double-click the light on R2, 100 lx, and type 10: D1 lights. Type 1: it is brighter.\n"
        "- The scope shows how: TP1 is the pin's PWM, wider the darker it is. TP2 is the sensor.\n"
        "- Click SW1, the button: the light goes off. Click it again, and the light is back on.\n"
        "- Click U1 for its window: its serial port reports twice a second. Type - and press\n"
        "  Enter for off, + for on. Load program... runs another .hex, .elf or .bin file.\n"
        "\n"
        "To change the sketch: edit it in the Arduino IDE, then Sketch > Export Compiled Binary,\n"
        "and choose the .hex file that makes. From then on KiSim loads it at each export.",
        [
            P(
                "MCU_Module:Arduino_UNO_R3",
                "U1",
                (44, 26),
                {"+5V": "5V", "A0": "SENSOR", "D9": "LIGHT", "D2": "BUTTON", "6": GROUND},
                fields={"KiSim.Firmware": "nightlight/nightlight.ino.hex"},
            ),
            P("Device:R", "R1", (62, 14.5), {"1": "5V", "2": "SENSOR"}, "10k"),
            P("Device:R_Photo", "R2", (62, 23), {"1": "SENSOR", "2": GROUND}, "GL5528"),
            P("Connector:TestPoint", "TP2", (57, 16), {"1": "SENSOR"}, "SENSOR"),
            P("Switch:SW_Push", "SW1", (22, 24.5), {"1": "BUTTON", "2": GROUND}, "Light", turn=270),
            P("Device:R", "R3", (30, 31.5), {"1": "LIGHT", "2": "LED"}, "330"),
            P("Device:LED", "D1", (30, 35.5), {"A": "LED", "K": GROUND}, "LED white", turn=90),
            P("Connector:TestPoint", "TP1", (34, 27), {"1": "LIGHT"}, "LIGHT"),
            P(
                "KiSim:Oscilloscope",
                "SC1",
                (80, 21.5),
                {"A": None, "B": None, "C": None, "D": None},
                "Oscilloscope",
            ),
        ],
        wires=[
            ["U1.+5V", (46, 12), (62, 12), "R1.1"],
            ["R1.2", "R2.1"],
            ["U1.A0", (54, 26), (54, 18), (62, 18)],
            ["TP2.1", (57, 18)],
            ["U1.D2", (22, 22), "SW1.1"],
            ["U1.D9", (30, 29), "R3.1"],
            ["TP1.1", (34, 29)],
            ["R3.2", "D1.A"],
        ],
        grounds=["U1.6", "R2.2", "SW1.2", "D1.K"],
        labels=[("5V", (50, 12)), ("BUTTON", (28, 22)), ("SENSOR", (58, 18)), ("LIGHT", (35, 29))],
        notes_at=(8, 52),
    ),
    Example(
        "arduino_weather",
        "Arduino Uno: a weather station on I2C",
        "KiSim example: a weather station, an Arduino Uno and a BME280 sensor on its I2C bus\n"
        "\n"
        "U1 runs weather/weather.ino, compiled to the .hex file beside it. U2 senses temperature,\n"
        "pressure and humidity. R1 and R2 are the bus's pull-ups, which I2C needs.\n"
        "\n"
        "Press Start, then:\n"
        "- Click U1 for its window: its serial port tells the weather each second.\n"
        "- Click U2 to choose what its - and + change. Double-click the value to type one.\n"
        "- At 3 °C or below, D1 warns of frost.\n"
        "- SC1 shows the bus at each reading: TP1 is the data, TP2 the clock. To catch one, set\n"
        "  Edge to Falling and Level to 1 V and press Single. Then zoom in with the wheel.",
        [
            P(
                "MCU_Module:Arduino_UNO_R3",
                "U1",
                (40, 26),
                {"3V3": "3V3", "13": "SDA", "14": "SCL", "D9": "FROST", "6": GROUND},
                fields={"KiSim.Firmware": "weather/weather.ino.hex"},
            ),
            P(
                "Sensor:BME280",
                "U2",
                (62, 30),
                {
                    "VDD": "3V3",
                    "VDDIO": "3V3",
                    "CSB": "3V3",
                    "SDO": GROUND,
                    "1": GROUND,
                    "7": GROUND,
                    "SDI": "SDA",
                    "SCK": "SCL",
                },
                "BME280",
            ),
            P("Device:R", "R1", (54, 21.5), {"1": "3V3", "2": "SDA"}, "4k7"),
            P("Device:R", "R2", (50, 21.5), {"1": "3V3", "2": "SCL"}, "4k7"),
            P("Device:R", "R3", (26, 31.5), {"1": "FROST", "2": "LED"}, "330"),
            P("Device:LED", "D1", (26, 35.5), {"A": "LED", "K": GROUND}, "LED blue", turn=90),
            P("Connector:TestPoint", "TP1", (62, 42), {"1": "SDA"}, "SDA"),
            P("Connector:TestPoint", "TP2", (66, 44), {"1": "SCL"}, "SCL", turn=180),
            P(
                "KiSim:Oscilloscope",
                "SC1",
                (90, 24),
                {"A": None, "B": None, "C": None, "D": None},
                "Oscilloscope",
            ),
        ],
        wires=[
            ["U1.3V3", (41, 12), (63, 12), "U2.VDD"],
            [(61, 12), "U2.VDDIO"],
            [(54, 12), "R1.1"],
            [(50, 12), "R2.1"],
            ["U1.13", (54, 30), (54, 42), (72, 42), (72, 31), "U2.SDI"],
            ["R1.2", (54, 30)],
            ["U1.14", (50, 31), (50, 44), (76, 44), (76, 29), "U2.SCK"],
            ["R2.2", (50, 31)],
            ["U2.CSB", (71, 33)],
            ["U2.SDO", (70, 27), (70, 24), (73, 24)],
            ["U1.D9", (26, 29), "R3.1"],
            ["R3.2", "D1.A"],
        ],
        grounds=["U1.6", "U2.1", "U2.7", (73, 24), "D1.K"],
        labels=[
            ("3V3", (44, 12)),
            ("3V3", (69, 33)),
            ("SDA", (56, 42)),
            ("SCL", (56, 44)),
            ("FROST", (28, 29)),
        ],
        notes_at=(8, 52),
        revision="1",
        date="2026-12-25",
    ),
    Example(
        "arduino_lcd",
        "Arduino Uno: a thermometer with a character LCD",
        "KiSim example: a thermometer, an Arduino Uno with an LM35 sensor and a 16x2 LCD\n"
        "\n"
        "U1 runs thermometer/thermometer.ino, compiled to the .hex file beside it. It writes to the\n"
        "LCD over four data lines, with the LiquidCrystal library.\n"
        "\n"
        "Press Start, and DS1's module appears beside its symbol, with what is on its screen. Then:\n"
        "- Click U2's - and + for another temperature, or double-click the value to type one.\n"
        "- Turn RV1, the contrast: too high a voltage, and nothing shows. That is the usual reason\n"
        "  for a blank LCD.",
        [
            P(
                "MCU_Module:Arduino_UNO_R3",
                "U1",
                (30, 28),
                {
                    "+5V": "5V",
                    "A0": "SENSOR",
                    "D12": "RS",
                    "D11": "E",
                    "D5": "DB4",
                    "D4": "DB5",
                    "D3": "DB6",
                    "D2": "DB7",
                    "6": GROUND,
                },
                fields={"KiSim.Firmware": "thermometer/thermometer.ino.hex"},
            ),
            P(
                "Display_Character:WC1602A",
                "DS1",
                (58, 30),
                {
                    "VSS": GROUND,
                    "VDD": "5V",
                    "VO": "CONTRAST",
                    "RS": "RS",
                    "R/W": GROUND,
                    "E": "E",
                    "D4": "DB4",
                    "D5": "DB5",
                    "D6": "DB6",
                    "D7": "DB7",
                    "LED(+)": "5V",
                    "LED(-)": GROUND,
                },
                "LCD 16x2",
            ),
            P(
                "Device:R_Potentiometer",
                "RV1",
                (68, 19),
                {"1": "5V", "2": "CONTRAST", "3": GROUND},
                "10k",
                fields={"KiSim.Position": "0.1"},
            ),
            P(
                "Sensor_Temperature:LM35-LP",
                "U2",
                (18, 44),
                {"1": "5V", "2": "SENSOR", "3": GROUND},
                "LM35",
            ),
        ],
        wires=[
            ["U1.+5V", (32, 15), (73, 15), (73, 27), "DS1.LED(+)"],
            [(58, 15), "DS1.VDD"],
            [(68, 15), "RV1.1"],
            ["RV1.2", (71, 19), (71, 24), "DS1.VO"],
            ["DS1.LED(-)", (65, 28)],
            ["DS1.R/W", (46, 25), (46, 38)],
            [(18, 39), "U2.1"],
            ["U2.2", (43, 44), (43, 28), "U1.A0"],
            *(
                [(19, y), f"U1.{pin}"]
                for y, pin in (
                    (24, "D2"),
                    (25, "D3"),
                    (26, "D4"),
                    (27, "D5"),
                    (33, "D11"),
                    (34, "D12"),
                )
            ),
            *(
                [(42, y), f"DS1.{pin}"]
                for y, pin in (
                    (24, "E"),
                    (26, "RS"),
                    (33, "D4"),
                    (34, "D5"),
                    (35, "D6"),
                    (36, "D7"),
                )
            ),
        ],
        grounds=["U1.6", "DS1.VSS", "RV1.3", "U2.3", (65, 28), (46, 38)],
        labels=[
            ("5V", (36, 15)),
            ("5V", (18, 39)),
            ("SENSOR", (24, 44)),
            ("CONTRAST", (64, 24)),
            ("DB7", (19, 24)),
            ("DB6", (19, 25)),
            ("DB5", (19, 26)),
            ("DB4", (19, 27)),
            ("E", (19, 33)),
            ("RS", (19, 34)),
            ("E", (48, 24)),
            ("RS", (48, 26)),
            ("DB4", (48, 33)),
            ("DB5", (48, 34)),
            ("DB6", (48, 35)),
            ("DB7", (48, 36)),
        ],
        notes_at=(8, 56),
        revision="1",
        date="2026-12-25",
    ),
    Example(
        "arduino_oled",
        "Arduino Uno: a voltmeter that draws on an OLED",
        "KiSim example: a voltmeter, an Arduino Uno with an OLED display on its I2C bus\n"
        "\n"
        "U1 runs gauge/gauge.ino, compiled to the .hex file beside it, with Adafruit's SSD1306 and\n"
        "GFX libraries, just as on a real board. DS1's module has the pull-ups that I2C needs.\n"
        "\n"
        "Press Start, and DS1's module appears beside its symbol, with every pixel of its screen.\n"
        "Turn RV1 with - and +, or double-click its value and type one: the number, the bar and the\n"
        "graph follow.\n"
        "\n"
        "Set DS1's KiSim.Color to blue or yellow for a display of that colour.",
        [
            P(
                "MCU_Module:Arduino_UNO_R3",
                "U1",
                (30, 28),
                {"+5V": "5V", "A0": "WIPER", "13": "SDA", "14": "SCL", "6": GROUND},
                fields={"KiSim.Firmware": "gauge/gauge.ino.hex"},
            ),
            P(
                "Device:R_Potentiometer",
                "RV1",
                (42, 21),
                {"1": "5V", "2": "WIPER", "3": GROUND},
                "10k",
            ),
            P(
                "KiSim:OLED_128x64_I2C",
                "DS1",
                (62, 26),
                {"GND": GROUND, "VCC": "5V", "SCL": "SCL", "SDA": "SDA"},
                "OLED 0.96in",
            ),
        ],
        wires=[
            ["U1.+5V", (32, 15), (52, 15), (52, 26), "DS1.VCC"],
            [(42, 15), "RV1.1"],
            ["RV1.2", (46, 21), (46, 28), "U1.A0"],
            ["U1.13", (52, 32), (52, 28), "DS1.SDA"],
            ["U1.14", (54, 33), (54, 27), "DS1.SCL"],
            ["DS1.GND", (55, 25), (55, 20), (69, 20), (69, 30)],
        ],
        grounds=["U1.6", "RV1.3", (69, 30)],
        labels=[("5V", (36, 15)), ("WIPER", (38, 28)), ("SDA", (38, 32)), ("SCL", (38, 33))],
        notes_at=(8, 52),
        revision="1",
        date="2026-12-25",
    ),
]


def g(x: float, y: float) -> tuple[int, int]:
    """Grid steps to nm."""
    return round(x * GRID * 1e6), round(y * GRID * 1e6)


def _pins(instance) -> list[tuple[object, tuple[int, int]]]:
    """Each pin, and where its wire end is on the sheet in nm."""
    m = _matrix(instance.transform)
    ox, oy = instance.position.x, instance.position.y
    found = []
    for pin in instance.definition.pins:
        x, y = _apply(m, (pin.position.x, pin.position.y))
        found.append((pin, (round(ox + x), round(oy + y))))
    return found


def _mm(point: tuple[int, int]) -> Vector2:
    return Vector2.from_xy_mm(point[0] / 1e6, point[1] / 1e6)


def _pick(pins, key: str, reference: str):
    """A pin by name, else by number; + and - are pins 1 and 2 on symbols without names."""
    for candidate in (key, {"+": "1", "-": "2"}.get(key)):
        for pin, at in pins:
            if pin.name == candidate:
                return pin, at
        for pin, at in pins:
            if pin.number == candidate:
                return pin, at
    names = [(pin.number, pin.name) for pin, _ in pins]
    raise SystemExit(f"{reference} has no pin {key!r}; its pins are {names}")


def _inside(point, start, end) -> bool:
    """Whether `point` lies on the straight wire from `start` to `end`, short of its ends."""
    (x, y), (x1, y1), (x2, y2) = point, start, end
    if x1 == x2 == x:
        return min(y1, y2) < y < max(y1, y2)
    if y1 == y2 == y:
        return min(x1, x2) < x < max(x1, x2)
    return False


def _segments(runs, stops) -> list[tuple[tuple[int, int], tuple[int, int]]]:
    """The wires of each run, split wherever a pin, a label or another wire's end touches one
    part way along, as KiCad keeps them."""
    pieces = []
    for run in runs:
        for start, end in pairwise(run):
            if start[0] != end[0] and start[1] != end[1]:
                raise SystemExit(f"wire from {start} to {end} is not straight across or down")
            cuts = sorted(
                (p for p in stops if _inside(p, start, end)),
                key=lambda p, s=start: abs(p[0] - s[0]) + abs(p[1] - s[1]),
            )
            points = [start, *cuts, end]
            pieces += list(pairwise(points))
    return pieces


def build(example: Example, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    sheet = folder / f"{example.name}.kicad_sch"
    sheet.write_text(EMPTY.format(uuid=uuid.uuid4(), paper=example.paper))
    project = json.loads(TEMPLATE.read_text())
    project.setdefault("meta", {})["filename"] = f"{example.name}.kicad_pro"
    (folder / f"{example.name}.kicad_pro").write_text(json.dumps(project, indent=2) + "\n")

    with open_kicad(sheet) as kicad:
        kicad.load_all_libraries(LibraryType.LT_SYMBOL)
        kicad.wait_for_libraries(LibraryType.LT_SYMBOL, timeout_s=180)
        schematic = kicad.get_schematic()
        scope_library = _scope_library(kicad)
        items, expected, pin_ends, by_point = [], {}, [], {}
        for part in example.parts:
            symbol = part.symbol.replace("KiSim:", f"{scope_library}:")
            instance = schematic.place_symbol_from_library(
                symbol, _mm(g(*part.at)), TURNS[part.turn], reference=part.reference
            )
            pins = _pins(instance)
            pin_ends += [at for _, at in pins]
            for key, net in part.nets.items():
                pin, at = _pick(pins, key, part.reference)
                expected[(part.reference, pin.number)] = net
                by_point[f"{part.reference}.{key}"] = at
                if net is None:
                    marker = st.NoConnectMarker()
                    marker.position = _mm(at)
                    items.append(marker)

        def point(where: Point) -> tuple[int, int]:
            if isinstance(where, str):
                if where not in by_point:
                    raise SystemExit(f"{example.name}: no pin {where} among the parts' nets")
                return by_point[where]
            return g(*where)

        runs = [[point(p) for p in run] for run in example.wires]
        grounds = [point(p) for p in example.grounds]
        labels = [(text, point(p)) for text, p in example.labels]
        ends = {p for run in runs for p in (run[0], run[-1])}
        pieces = _segments(runs, set(pin_ends) | set(grounds) | ends | {p for _, p in labels})
        for start, end in pieces:
            wire = st.SchematicLine()
            wire.type = SchematicLineType.SLT_WIRE
            wire.start, wire.end = _mm(start), _mm(end)
            items.append(wire)
        # A dot where three or more meet: wire ends, once split, and pins
        meeting: dict[tuple[int, int], int] = {}
        for p in [p for piece in pieces for p in piece] + pin_ends:
            meeting[p] = meeting.get(p, 0) + 1
        for p, count in meeting.items():
            if count >= 3:
                junction = st.Junction()
                junction.position = _mm(p)
                items.append(junction)
        for text, at in labels:
            if not any(at in piece for piece in pieces):
                raise SystemExit(f"{example.name}: label {text} is not on a wire")
            label = st.LocalLabel()
            label.text.value = text
            label.position = _mm(at)
            label.spin_style = Spin.SLSS_RIGHT
            items.append(label)
        notes = st.SchematicText()
        notes.text.value = example.notes
        attributes = notes.text.attributes  # all of them, or the text has no size
        attributes.horizontal_alignment = HorizontalAlignment.HA_LEFT
        attributes.size = Vector2.from_xy_mm(1.524, 1.524)
        attributes.line_spacing = 1
        notes.position = _mm(g(*example.notes_at))
        items.append(notes)
        schematic.create_items(items)
        for n, at in enumerate(grounds, start=1):
            schematic.place_symbol_from_library(
                "power:GND", _mm(at), O.SSO_0, reference=f"#PWR{n:02d}"
            )
        title = TitleBlockInfo()
        title.title = example.title
        title.date = example.date
        title.revision = example.revision
        title.company = "KiSim examples"
        schematic.set_title_block(title)
        # Values and fields last: changing a placed symbol before the next of its kind is placed
        # makes KiCad place that one as a copy apart from the library, such as ":R_1"
        by_reference = {part.reference: part for part in example.parts}
        changed = []
        for instance in schematic.get_symbols():
            part = by_reference.get(instance.reference)
            if part is None:
                continue
            if part.value:
                instance.value_field.text.value = part.value
            for name, text in part.fields.items():
                for user_field in instance.user_fields:
                    if user_field.name == name:
                        user_field.text.value = text
                        user_field.visible = False  # the Value says it for people
            changed.append(instance)
        schematic.update_items(changed)

        snapshot = link.read(schematic)
        additions = convert.missing_fields(snapshot.parts)
        link.add_fields(schematic, additions)
        ours = {
            symbol.id.value: {k: v for k, v in part.fields.items() if k.startswith("KiSim.")}
            for symbol in schematic.get_symbols()
            if (part := by_reference.get(symbol.reference))
        }
        link.set_fields(schematic, {u: f for u, f in ours.items() if f}, "Set KiSim's fields")
        snapshot = link.read(schematic)
        _check(example, snapshot, expected, {text for text, _ in labels} | {GROUND})
        model.build(snapshot.parts)  # raises with what to fix
        sheet_text.fix(schematic)
        for what in sheet_text.problems(schematic):
            print(f"{example.name}: {what}", file=sys.stderr)
        schematic.save()
    print(f"{sheet.relative_to(ROOT)}: {len(example.parts)} parts, nets checked, circuit builds")


def _scope_library(kicad) -> str:
    """KiSim's library's nickname in this KiCad: KiSim, or PCM_KiSim from a package."""
    nicknames = {status.nickname for status in kicad.get_library_statuses(LibraryType.LT_SYMBOL)}
    for nickname in ("KiSim", "PCM_KiSim"):
        if nickname in nicknames:
            return nickname
    raise SystemExit("KiSim's symbol library is not in KiCad's global symbol libraries")


def _check(example: Example, snapshot, expected, named: set[str]) -> None:
    """Each net described is one net in KiCad, apart from the others, and named as described
    where a label or ground names it; each pin described as unconnected is."""
    by_reference = {part.reference: part for part in snapshot.parts}
    wrong = []
    found: dict[str, set[str]] = {}
    for (reference, number), net in expected.items():
        pin = next(p for p in by_reference[reference].pins if p.number == number)
        actual = pin.net or ""
        if net is None:
            if actual and not actual.startswith("unconnected-"):
                wrong.append(f"{reference} pin {number}: on {actual}, not unconnected")
            continue
        if not actual or actual.startswith("unconnected-"):
            wrong.append(f"{reference} pin {number}: not wired, should be on {net}")
            continue
        found.setdefault(net, set()).add(actual)
        if net in named and actual.lstrip("/") != net:
            wrong.append(f"{reference} pin {number}: on {actual}, not {net}")
    for net, actual in found.items():
        if len(actual) != 1:
            wrong.append(f"{net} is split across {sorted(actual)}")
    owners: dict[str, list[str]] = {}
    for net, actual in found.items():
        for name in actual:
            owners.setdefault(name, []).append(net)
    wrong += [f"{name} joins {nets}" for name, nets in owners.items() if len(nets) > 1]
    if wrong:
        raise SystemExit(f"{example.name}: wrong nets:\n" + "\n".join(wrong))


def main(names: list[str]) -> int:
    chosen = [e for e in EXAMPLES if not names or e.name in names]
    for example in chosen:
        build(example, ROOT / "examples" / example.name)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
