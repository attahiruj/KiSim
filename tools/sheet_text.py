"""Keep the text of a schematic readable: each part's reference and value upright on screen, beside
the part, and clear of parts, wires, labels, other text, and what KiSim draws during a run.

    .venv/bin/python tools/sheet_text.py sheet.kicad_sch ...           say what is wrong
    .venv/bin/python tools/sheet_text.py --fix sheet.kicad_sch ...     and move that text

Only text with something wrong is moved, so an arrangement made by hand stays. make_examples.py
uses it on the sheets it builds, and a test on every example. Runs a headless KiCad 11.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from kipy.proto.common.types import enums_pb2 as enums
from kipy.proto.schematic import schematic_types_pb2 as sch

from kisim import library
from kisim.kicad import symbols

MM = 1e6
SIZE = 1.27  # mm, KiCad's default text size
PITCH = 2.54  # mm from one line of text to the next
GAP = 1.016  # mm between a part and its text
CLEAR = 0.6  # mm that text must keep from anything else
Box = tuple[float, float, float, float]  # left, top, right, bottom, in mm on the sheet


@dataclass
class Thing:
    """Something on the sheet that text must not cover."""

    what: str
    box: Box
    owner: str = ""  # the reference of the part it belongs to


@dataclass
class Sheet:
    parts: list = field(default_factory=list)  # symbol instance messages
    things: list[Thing] = field(default_factory=list)  # all but the parts' own text


def overlap(a: Box, b: Box, clear: float = 0.0) -> float:
    """The area in mm² where `b` comes within `clear` of `a`, or 0."""
    wide = min(a[2], b[2] + clear) - max(a[0], b[0] - clear)
    high = min(a[3], b[3] + clear) - max(a[1], b[1] - clear)
    return wide * high if wide > 1e-9 and high > 1e-9 else 0.0


def _around(points) -> Box:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _place(instance, points) -> list[tuple[float, float]]:
    """Points of a symbol's drawing, in mm on the sheet."""
    m = symbols._matrix(instance.transform)
    ox, oy = instance.position.x_nm, instance.position.y_nm
    return [((ox + x) / MM, (oy + y) / MM) for x, y in (symbols._apply(m, p) for p in points)]


def reference(instance) -> str:
    return instance.reference_field.text.text


def body(instance) -> Box:
    """The part's drawing, without its pins."""
    points = []
    for child in instance.definition.items:
        if symbols._is(child, "SchematicGraphicShape") and not symbols._is_control(child):
            shape = symbols._unpack(child, sch.SchematicGraphicShape).shape
            points += symbols._shape_points(shape)
    if not points:
        points = symbols._outline(instance.definition.items) or [(0, 0)]
    return _around(_place(instance, points))


def _pins(instance) -> list[list[tuple[float, float]]]:
    """Each pin's outer and inner end."""
    found = []
    for child in instance.definition.items:
        if symbols._is(child, "SchematicPin"):
            pin = symbols._unpack(child, sch.SchematicPin)
            ends = [(pin.position.x_nm, pin.position.y_nm), symbols._inner_end(pin)]
            found.append(_place(instance, ends))
    return found


def _pin_numbers(instance) -> list[Thing]:
    """Where KiCad writes the pins' numbers: over a pin lying down, to the left of one standing."""
    if not instance.definition.show_pin_numbers:
        return []
    name, found = reference(instance), []
    for child in instance.definition.items:
        if symbols._is(child, "SchematicPin"):
            pin = symbols._unpack(child, sch.SchematicPin)
            ends = [(pin.position.x_nm, pin.position.y_nm), symbols._inner_end(pin)]
            left, top, right, bottom = _around(_place(instance, ends))
            long = len(pin.number) * SIZE * symbols.GLYPH_WIDTH
            if right - left > bottom - top:
                x = (left + right) / 2
                box = (x - long / 2, top - SIZE * 1.3, x + long / 2, top)
            else:
                y = (top + bottom) / 2
                box = (left - SIZE * 1.3, y - long / 2, left, y + long / 2)
            found.append(Thing(f"the number of a pin of {name}", box, name))
    return found


def shown_fields(instance) -> list:
    """The part's visible text: its reference, its value, then other fields."""
    return [f for f in symbols.fields_of(instance) if f.visible and f.text.text.strip()]


def upright(instance, text) -> bool:
    """Whether a field reads from left to right on screen, as fields turn with their part."""
    turned = symbols._matrix(instance.transform)[0] == 0
    return (text.text.attributes.angle.value_degrees % 180 == 90) == turned


def _rightward(instance, angle: float) -> bool:
    """Whether left-aligned text runs to the right of its position on screen: KiCad turns and
    mirrors the box that a field fills along with the part."""
    m = symbols._matrix(instance.transform)
    x, y = symbols._apply(m, (0, -1) if angle % 180 == 90 else (1, 0))
    return x > 0 if abs(x) > abs(y) else y < 0


def _downward(instance, angle: float) -> bool:
    """The same for whether top-aligned text runs down from its position, or right if on its side."""
    m = symbols._matrix(instance.transform)
    x, y = symbols._apply(m, (1, 0) if angle % 180 == 90 else (0, 1))
    return x > 0 if abs(x) > abs(y) else y > 0


def text_box(instance, text) -> Box:
    """About where a field's text is on the sheet."""
    size = (text.text.attributes.size.x_nm or SIZE * MM) / MM
    long, high = len(text.text.text) * size * symbols.GLYPH_WIDTH, size
    x, y = text.text.position.x_nm / MM, text.text.position.y_nm / MM
    H = enums.HorizontalAlignment
    align = text.text.attributes.horizontal_alignment
    before = {H.HA_LEFT: 0.0, H.HA_RIGHT: long}.get(align, long / 2)
    if not _rightward(instance, text.text.attributes.angle.value_degrees):
        before = long - before
    V = enums.VerticalAlignment
    over = {V.VA_TOP: 0.0, V.VA_BOTTOM: high}.get(text.text.attributes.vertical_alignment, high / 2)
    if not _downward(instance, text.text.attributes.angle.value_degrees):
        over = high - over
    if upright(instance, text):
        return x - before, y - over, x - before + long, y - over + high
    return x - over, y + before - long, x - over + high, y + before


def read(schematic) -> Sheet:
    sheet = Sheet()
    for symbol in schematic.get_symbols():
        instance = symbol.proto
        name = reference(instance)
        sheet.parts.append(instance)
        sheet.things.append(Thing(f"{name}'s drawing", body(instance), name))
        for ends in _pins(instance):
            sheet.things.append(Thing(f"a pin of {name}", _around(ends), name))
        sheet.things += _pin_numbers(instance)
    for line in schematic.get_lines():
        points = [(p.x / MM, p.y / MM) for p in (line.start, line.end)]
        sheet.things.append(Thing("a wire", _around(points)))
    for label in schematic.get_labels():
        x, y = label.position.x / MM, label.position.y / MM
        long = len(label.text.value) * SIZE * symbols.GLYPH_WIDTH
        sheet.things.append(Thing(f"label {label.text.value}", (x, y - SIZE * 1.3, x + long, y)))
    return sheet


def _kind(instance):
    role = next((f.text.text for f in instance.user_fields if f.name == "KiSim.Role"), "")
    return library.KINDS.get(role)


def during_a_run(instance) -> list[Thing]:
    """Where KiSim draws the part's buttons, setting and readout, given where its text is."""
    kind, name = _kind(instance), reference(instance)
    if kind is None:
        return []
    found, definition = [], instance.definition
    probe = next((f.text.text for f in instance.user_fields if f.name == "KiSim.Probe"), "")
    if probe or kind.default_probe:
        definition = symbols.with_readout(instance, definition, "-0.00 mV")
        m = symbols._matrix(instance.transform)
        for child in definition.items:
            if symbols._is_readout(child):
                text = symbols._unpack(child, sch.SchematicText)
                box = symbols._text_box(text, m)
                ox, oy = instance.position.x_nm, instance.position.y_nm
                box = tuple((v + o) / MM for v, o in zip(box, (ox, oy, ox, oy)))
                found.append(Thing(f"{name}'s readout", box, name))
    if kind.adjustable:
        _, fields = symbols.with_controls(instance, definition, "00.0 mA")
        for item in fields:
            x, y = item.text.position.x_nm / MM, item.text.position.y_nm / MM
            half = symbols.BUTTON / MM / 2
            wide = max(len(item.text.text) * SIZE * symbols.GLYPH_WIDTH / 2, half)
            high = SIZE / 2 if "setting" in item.name else half
            box = (x - wide, y - high, x + wide, y + high)
            found.append(Thing(f"{name}'s buttons", box, name))
    return found


def _clashes(instance, things: list[Thing]) -> list[tuple[float, str]]:
    """What the part's text, and what KiSim draws beside it, cover: how much, and in words."""
    name, found = reference(instance), []
    texts = shown_fields(instance)
    boxes = [(f"{name}'s \u201c{t.text.text}\u201d", text_box(instance, t)) for t in texts]
    for i, (what, box) in enumerate(boxes):
        if not upright(instance, texts[i]):
            found.append((100.0, f"{what} is on its side"))
        found += [
            (area, f"{what} covers {thing.what}")
            for thing in things
            if (area := overlap(box, thing.box, CLEAR))
        ]
        found += [
            (area, f"{what} covers {other}")
            for other, there in boxes[i + 1 :]
            if (area := overlap(box, there))
        ]
    if len(boxes) > 1 and texts[0] is instance.reference_field and texts[1] is instance.value_field:
        (_, first), (_, second) = boxes[:2]
        # Further off, the value may stand for several parts, such as a bridge's four diodes
        if second[3] <= first[1] and overlap(second, body(instance), PITCH):
            found.append((1.0, f"{name}'s value is above its reference"))
    own = [b for _, b in boxes]
    for drawn in during_a_run(instance):
        found += [(area, f"{drawn.what} cover {name}'s text") for b in own
                  if (area := overlap(drawn.box, b))]  # fmt: skip
        found += [
            (area, f"{drawn.what} cover {thing.what}")
            for thing in things
            if (thing.owner != name) and (area := overlap(drawn.box, thing.box))
        ]
    return found


def _others(sheet: Sheet, instance) -> list[Thing]:
    """All that the part's text could cover, other parts' text included."""
    name = reference(instance)
    texts = [
        Thing(f"{reference(p)}'s \u201c{t.text.text}\u201d", text_box(p, t), reference(p))
        for p in sheet.parts
        if reference(p) != name
        for t in shown_fields(p)
    ]
    drawn = [thing for p in sheet.parts if reference(p) != name for thing in during_a_run(p)]
    return sheet.things + texts + drawn


def _is_power(instance) -> bool:
    return reference(instance).startswith("#")


def problems(schematic) -> list[str]:
    """What is hard to read on the sheet, in words."""
    sheet = read(schematic)
    return [
        what
        for part in sheet.parts
        if not _is_power(part)
        for _, what in _clashes(part, _others(sheet, part))
    ]


def _arrange(instance, side: str, shift: float) -> None:
    """Put the part's text on one side of it, one line under another."""
    texts = shown_fields(instance)
    left, top, right, bottom = body(instance)
    middle = ((left + right) / 2, (top + bottom) / 2 + shift)
    H = enums.HorizontalAlignment
    n = len(texts)
    if side in ("right", "left"):
        x = right + GAP if side == "right" else left - GAP
        places = [(x, middle[1] + (i - (n - 1) / 2) * PITCH) for i in range(n)]
        align = H.HA_LEFT if side == "right" else H.HA_RIGHT
    else:
        above = [top - GAP - SIZE / 2 - i * PITCH for i in range(n)][::-1]
        below = [bottom + GAP + SIZE / 2 + i * PITCH for i in range(n)]
        ys = {"above": above, "below": below}.get(side) or [top - GAP - SIZE / 2, *below[: n - 1]]
        x, align = (left, H.HA_LEFT) if side == "corner" else (middle[0] + shift, H.HA_CENTER)
        places = [(x, y) for y in ys]
    turned = symbols._matrix(instance.transform)[0] == 0
    for text, (x, y) in zip(texts, places):
        attributes = text.text.attributes
        attributes.angle.value_degrees = 90.0 if turned else 0.0
        attributes.vertical_alignment = enums.VerticalAlignment.VA_CENTER
        wanted = align
        if align != H.HA_CENTER and not _rightward(instance, attributes.angle.value_degrees):
            wanted = H.HA_RIGHT if align == H.HA_LEFT else H.HA_LEFT
        attributes.horizontal_alignment = wanted
        text.text.position.x_nm, text.text.position.y_nm = round(x * MM), round(y * MM)
        text.allow_auto_place = False


def _sides(instance) -> list[str]:
    """Where to try the part's text, best first: sides that no pin leaves from, then the rest."""
    left, top, right, bottom = body(instance)
    middle = ((left + right) / 2, (top + bottom) / 2)
    pinned = set()
    for (x, y), (inner_x, inner_y) in _pins(instance):
        if abs(x - inner_x) > abs(y - inner_y):
            pinned.add("right" if x > middle[0] else "left")
        else:
            pinned.add("below" if y > middle[1] else "above")
    free = [side for side in ("right", "above", "left", "below") if side not in pinned]
    split = ["split"] if not pinned & {"above", "below"} else []
    return free + split + ["right", "corner", "left", "above", "below"]


def fix(schematic) -> list[str]:
    """Move the text that has something wrong. Gives the references of the parts changed."""
    sheet = read(schematic)
    changed: dict[str, object] = {}
    for _ in range(3):  # as moving one part's text can make room for another's
        for part in sheet.parts:
            if _is_power(part):
                continue
            others = _others(sheet, part)
            if not _clashes(part, others):
                continue
            tries = []
            for rank, side in enumerate(_sides(part)):
                for shift in (0.0, 1.27, -1.27, 2.54, -2.54, 3.81, -3.81, 5.08, -5.08):
                    _arrange(part, side, shift)
                    cost = sum(area for area, _ in _clashes(part, others))
                    tries.append((round(cost, 3), rank + abs(shift) / 2, len(tries), side, shift))
            *_, side, shift = min(tries)
            _arrange(part, side, shift)
            changed[reference(part)] = part
    if changed:
        by_reference = {s.proto.reference_field.text.text: s for s in schematic.get_symbols()}
        updated = []
        for name, part in changed.items():
            symbol = by_reference[name]
            symbol.proto.CopyFrom(part)
            updated.append(symbol)
        schematic.update_items(updated)
    return sorted(changed)


def main(arguments: list[str]) -> int:
    from support.kicad import open_kicad

    fixing, wrong = "--fix" in arguments, 0
    for path in [Path(a).resolve() for a in arguments if a != "--fix"]:
        with open_kicad(path) as kicad:
            schematic = kicad.get_schematic()
            if fixing and (moved := fix(schematic)):
                schematic.save()
                print(f"{path.name}: moved the text of {', '.join(moved)}")
            left = problems(schematic)
        wrong += len(left)
        for what in left:
            print(f"{path.name}: {what}")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
