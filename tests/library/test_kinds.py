"""Every kind in the library keeps to the Kind contract. New kinds are checked automatically."""

import re
from pathlib import Path

import pytest

from kisim import library
from kisim.circuit.errors import ModelError
from kisim.circuit.schematic import Part
from kisim.library import checks
from kisim.library.chip import Chip
from kisim.library.kind import Kind
from kisim.library.sensor import Sensor
from kisim.library.sketch import Circle, Line
from kisim.library.sources.dc import DcSource

KINDS = list(library.KINDS.values())
IDS = [kind.role for kind in KINDS]


def _params(kind: Kind) -> dict:
    """Plausible params for kinds whose drawing or input reads them."""
    if isinstance(kind, (Sensor, DcSource)):
        return checks.example(kind, min(kind.stock))[1]
    return {
        "color": "red", "vf": 2.0, "latches": False, "ohms": 1.0, "volts": 1.0, "amps": 1.0,
        "position": 0.5, "zigzag": False, "step": 0.5,
    }  # fmt: skip


def _part(kind: Kind, fields: dict[str, str]) -> Part:
    return Part(uuid="uuid-X1", reference="X1", value="", fields=fields, pins=[])


def test_roles_and_stock_symbols_are_unique():
    assert len({kind.role for kind in KINDS}) == len(KINDS)
    symbols = [symbol for kind in KINDS for symbol in kind.stock]
    assert len(symbols) == len(set(symbols)), "two kinds adopt the same stock symbol"
    for kind in KINDS:
        assert all(re.fullmatch(r"[\w.-]+:[\w.-]+", symbol) for symbol in kind.stock), kind.role
        assert library.kind(kind.role) is kind
        assert all(library.by_symbol(symbol) is kind for symbol in kind.stock)


@pytest.mark.parametrize("kind", KINDS, ids=IDS)
def test_kind_is_complete(kind: Kind):
    assert checks.problems(kind) == []


@pytest.mark.parametrize("kind", [k for k in KINDS if k.body_mm > 0], ids=lambda k: k.role)
def test_drawing_is_shapes_in_body_units(kind: Kind):
    for facing in (1, -1):
        shapes = kind.draw({"v": 0.0, "i": 0.0, "glow": 0.5, "input": True}, _params(kind), facing)
        assert shapes and all(isinstance(shape, (Line, Circle)) for shape in shapes)
        points = [p for s in shapes for p in (s.points if isinstance(s, Line) else [s.center])]
        assert all(abs(x) <= 4 and abs(y) <= 4 for x, y in points), "far outside its body"


@pytest.mark.parametrize(
    "kind", [k for k in KINDS if k.initial_input(_params(k)) is not None], ids=lambda k: k.role
)
def test_inputs_change_on_click_or_buttons_and_reach_the_netlist(kind: Kind):
    params = _params(kind)
    state = kind.initial_input(params)
    assert kind.clickable or kind.adjustable, "an input nothing can change"
    to_netlist = not isinstance(kind, Chip)  # a chip's model gets its input instead
    if kind.clickable:
        assert kind.click(state) != state
        assert kind.apply_input("0", kind.click(state), params) or not to_netlist
    if kind.adjustable:
        assert kind.adjust(state, 1, params) != state
        assert kind.apply_input("0", kind.adjust(state, 1, params), params) or not to_netlist
        assert kind.setting(state, params)


@pytest.mark.parametrize(
    "role, fields, start, presses, setting",
    [
        ("vsource", {"KiSim.V": "9"}, 9.0, [1, 1], "11 V"),
        ("vsource", {"KiSim.V": "9"}, 9.0, [-1] * 12, "0 V"),  # never below 0
        ("vsource", {"KiSim.V": "5", "KiSim.Max": "6"}, 5.0, [1] * 9, "6 V"),
        ("vsource", {"KiSim.V": "5", "KiSim.Step": "0.1"}, 5.0, [-1, -1], "4.8 V"),
        ("vsource", {"KiSim.V": "3.3"}, 3.3, [1], "4.3 V"),
        ("vsource", {"KiSim.V": "-5"}, -5.0, [1] * 20, "0 V"),  # nor above it, if negative
        ("isource", {"KiSim.I": "1m"}, 1e-3, [1, 1], "3 mA"),
        ("vsource", {"KiSim.V": "500m"}, 0.5, [1], "501 mV"),
        ("vsource", {"KiSim.V": "2k"}, 2000.0, [1], "2.001 kV"),
        ("vsource", {"KiSim.V": "0"}, 0.0, [1], "1 V"),
        ("isource", {"KiSim.I": "10m", "KiSim.Step": "5mA"}, 10e-3, [-1], "5 mA"),
    ],
)
def test_source_buttons_step_the_setting(role, fields, start, presses, setting):
    kind = next(k for k in KINDS if k.role == role)
    params = kind.params(_part(kind, fields))
    state = kind.initial_input(params)
    assert state == start
    for steps in presses:
        state = kind.adjust(state, steps, params)
    assert kind.setting(state, params) == setting
    assert not kind.clickable  # clicking the body only probes it


def test_potentiometer_buttons_move_the_wiper_and_stop_at_the_ends():
    kind = next(k for k in KINDS if k.role == "potentiometer")
    params = {"ohms": 10e3, "position": 0.5, "zigzag": False}
    state = kind.initial_input(params)
    assert kind.setting(state, params) == "50 %"
    state = kind.adjust(state, 1, params)
    assert kind.setting(state, params) == "51 %"
    for _ in range(60):
        state = kind.adjust(state, 1, params)
    assert kind.setting(state, params) == "100 %"
    state = kind.adjust(state, -1, params)
    assert kind.setting(state, params) == "99 %"
    assert kind.clickable  # clicking its body still walks it back and forth


def test_a_bad_step_says_what_to_fix():
    kind = next(k for k in KINDS if k.role == "vsource")
    with pytest.raises(ModelError, match="KiSim.Step"):
        kind.params(_part(kind, {"KiSim.V": "9", "KiSim.Step": "lots"}))


def test_only_the_library_names_roles():
    """So that adding a kind never means editing the rest of KiSim."""
    root = Path(__file__).parents[2] / "kisim"
    roles = "|".join(re.escape(kind.role) for kind in KINDS)
    pattern = re.compile(rf"""["']({roles})["']""")
    offenders = [
        f"{path.relative_to(root)}:{n}: {line.strip()}"
        for path in root.rglob("*.py")
        if "library" not in path.relative_to(root).parts
        for n, line in enumerate(path.read_text().splitlines(), 1)
        if pattern.search(line)
    ]
    assert not offenders, "\n".join(offenders)


def test_kisims_own_library_is_found_under_the_names_kicad_gives_it():
    scope = library.by_symbol("KiSim:Oscilloscope")
    assert scope is not None
    assert library.by_symbol("PCM_KiSim:Oscilloscope") is scope  # installed through the PCM
    assert library.by_symbol("KiSim_1:Oscilloscope") is scope
    assert library.by_symbol("KiSimulation:Oscilloscope") is None
    assert library.by_symbol("Device:Oscilloscope") is None
    assert library.by_symbol("PCM_KiSim:Nothing") is None


def test_a_symbol_kicad_names_after_its_own_copy_is_found_by_name():
    assert library.stock_symbol(":R_1") == "Device:R"
    assert library.stock_symbol(":LED_12") == "Device:LED"
    assert library.stock_symbol(":BC547_1") == "Transistor_BJT:BC547"
    assert library.by_symbol(":R_1") is library.by_symbol("Device:R")
    assert library.stock_symbol(":D_3") == "Device:D"  # also Simulation_SPICE:D
    assert library.stock_symbol(":Nothing_1") == ":Nothing_1"
    assert library.by_symbol("Other:R") is None  # another library's R is not Device's


def test_a_push_button_springs_back_unless_it_latches():
    from kisim.library.inputs.button import KIND

    for mode in ("", "momentary", "toggle"):  # "toggle" is what KiSim 0.3.5 gave every button
        assert KIND.springs_back(KIND.params(_part(KIND, {"KiSim.Mode": mode})))
    latch = _part(KIND, {"KiSim.Mode": "latch"})
    assert not KIND.springs_back(KIND.params(latch))


def test_a_dim_light_still_shows():
    from kisim.library.light import seen

    assert (seen(None), seen(-1), seen(0.0), seen(1.0), seen(2.0)) == (0, 0, 0, 1, 1)
    assert seen(0.25) == 0.5
    assert seen(1e-6) == 0.0  # leakage is dark


def test_a_light_is_drawn_from_the_middle_out_and_solid_at_full_brightness():
    """KiCad shows the first of overlapping fills, mixed with the sheet's colour alone."""
    from kisim.library.light import shine

    color = (255, 10, 10)
    full, dim = shine(color, 1.0, 2.0), shine(color, 0.1, 2.0)
    for rings in (full, dim):
        assert [r.radius for r in rings] == sorted(r.radius for r in rings)
        assert all(r.color == r.fill for r in rings)  # no grey outlines
    disc, faint = (next(r for r in rings if r.radius == 2.0) for rings in (full, dim))
    assert (disc.fill, disc.alpha) == (color, 1.0) and faint.fill == color
    assert 0.4 < faint.alpha < 0.7
