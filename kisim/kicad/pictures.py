"""Draw the picture of a part, such as a display's module, on the sheet beside its symbol.

The picture is part of the symbol's drawing, so it moves and is deleted with it, and Stop takes it
away with everything else. It stays upright on screen however the symbol is turned. KiCad 11 can
put a bitmap on a sheet, but not in a symbol: it crashes. So the picture is made of filled shapes,
which it takes a thousand of in some 20 ms.
"""

from __future__ import annotations

from kipy.proto.common.types import base_types_pb2 as base
from kipy.proto.schematic import schematic_types_pb2 as sch
from kipy.schematic_types import SchematicTextBox

from kisim.kicad import symbols
from kisim.kicad.symbols import MM
from kisim.library.picture import Box, Picture

GAP = round(2.54 * MM)  # between the picture and the symbol, at the least
FURTHER = 12  # times as far, at the most, where that covers less
SIDES = ("right", "left", "above", "below")  # the first of the best is taken
Area = tuple[float, float, float, float]  # left, top, right, bottom


def place(
    instance: sch.SchematicSymbolInstance, definition: sch.SchematicSymbol,
    width: float, height: float, taken: list[Area] = (),
) -> tuple[float, float]:  # fmt: skip
    """Where to put the top left corner of a picture this big, in mm, on screen relative to the
    symbol's position: beside the symbol, where it covers least of `taken`, which are on the sheet,
    in nanometres, and as near as that allows."""
    matrix = symbols._matrix(instance.transform)
    points = [symbols._apply(matrix, p) for p in symbols._outline(definition.items)] or [(0, 0)]
    left, right = min(x for x, _ in points), max(x for x, _ in points)
    top, bottom = min(y for _, y in points), max(y for _, y in points)
    wide, high = width * MM, height * MM
    middle = ((left + right - wide) / 2, (top + bottom - high) / 2)

    def corner(side, gap):
        return {
            "right": (right + gap, middle[1]),
            "left": (left - gap - wide, middle[1]),
            "above": (middle[0], top - gap - high),
            "below": (middle[0], bottom + gap),
        }[side]

    ox, oy = instance.position.x_nm, instance.position.y_nm

    def covered(at):
        x, y = at
        mine = (ox + x, oy + y, ox + x + wide, oy + y + high)
        return sum(_overlap(mine, other) for other in taken)

    corners = [corner(side, GAP * n) for n in range(1, FURTHER + 1) for side in SIDES]
    return min(corners, key=covered)


def with_picture(
    instance: sch.SchematicSymbolInstance, definition: sch.SchematicSymbol, picture: Picture,
    corner: tuple[float, float],
) -> sch.SchematicSymbol:  # fmt: skip
    """`definition` with the picture on it, its top left corner where place() said."""
    result = sch.SchematicSymbol()
    result.CopyFrom(definition)
    m = symbols._matrix(instance.transform)
    undo = (m[0], m[2], m[1], m[3])  # the transpose undoes a turn or mirror

    def point(x, y, target):
        px, py = symbols._apply(undo, (corner[0] + x * MM, corner[1] + y * MM))
        target.x_nm, target.y_nm = round(px), round(py)

    # Of shapes that overlap, KiCad's OpenGL canvas shows the first one and its Cairo canvas, which it
    # falls back to, the last. So they go in from the top down, and then back up
    for shape in [*reversed(picture.shapes), *picture.shapes[1:]]:
        item = sch.SchematicGraphicShape()
        drawn = item.shape
        # Any width it would show, at 0 as KiCad's default of 0.15 mm: most of a display's pixel
        symbols._stroke(drawn.attributes.stroke, 1, shape.fill, alpha=0.0)
        symbols._fill(drawn.attributes.fill, shape.fill, 1.0)
        if isinstance(shape, Box):
            a, b = base.Vector2(), base.Vector2()
            point(shape.x, shape.y, a)
            point(shape.x + shape.width, shape.y + shape.height, b)
            first, second = drawn.rectangle.top_left, drawn.rectangle.bottom_right
            first.x_nm, second.x_nm = sorted((a.x_nm, b.x_nm))
            first.y_nm, second.y_nm = sorted((a.y_nm, b.y_nm))
            if shape.corner:
                drawn.rectangle.corner_radius.value_nm = round(shape.corner * MM)
        else:
            point(shape.x, shape.y, drawn.circle.center)
            point(shape.x + shape.radius, shape.y, drawn.circle.radius_point)
        marker = item.custom_properties.add()
        marker.key, marker.value = symbols.CONTROL_KEY, "picture"
        result.items.add().item.Pack(item)
    return result


def areas(schematic, but: str) -> list[Area]:
    """What the sheet has on it that a picture should not cover, except the symbol with UUID
    `but`: other symbols, their text, wires and labels."""
    found = []
    for symbol in schematic.get_symbols():
        instance = symbol.proto
        if instance.id.value == but:
            continue
        m = symbols._matrix(instance.transform)
        ox, oy = instance.position.x_nm, instance.position.y_nm
        points = [symbols._apply(m, p) for p in symbols._outline(instance.definition.items)]
        boxes = symbols._field_boxes(instance) + ([_around(points)] if points else [])
        found += [(a + ox, b + oy, c + ox, d + oy) for a, b, c, d in boxes]
    size = symbols.READOUT_SIZE
    for line in schematic.get_lines():
        a, b, c, d = _around([(line.start.x, line.start.y), (line.end.x, line.end.y)])
        found.append((a - size / 2, b - size / 2, c + size / 2, d + size / 2))
    for label in schematic.get_labels():
        x, y = label.position.x, label.position.y
        found.append((x - size, y - size, x + size, y + size))
    for text in schematic.get_text():
        if isinstance(text, SchematicTextBox):
            corners = (text.textbox.top_left, text.textbox.bottom_right)
            found.append(_around([(p.x, p.y) for p in corners]))
            continue
        lines = text.text.value.splitlines()
        wide = max(map(len, lines), default=0) * size * symbols.GLYPH_WIDTH
        x, y, high = text.position.x, text.position.y, len(lines) * size * 1.62
        found.append((x, y - high / 2, x + wide, y + high / 2))
    return found


def _around(points) -> Area:
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _overlap(a: Area, b: Area) -> float:
    wide, high = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    return wide * high if wide > 0 and high > 0 else 0.0
