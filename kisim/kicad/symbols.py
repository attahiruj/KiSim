"""Draw on symbols during a run: a library part's own drawing, and live readouts.

Only the drawing is swapped. The user's pins, fields, position, orientation and UUID stay, so
wires stay connected and fields keep their values. View makes the swap inside its unpushed
commit, so Stop brings the user's drawing back. Drawings are part of the symbol, so they move,
rotate and delete with it.

The shapes come from the part's kind in kisim.library, in body units; this module places them
on the symbol. Knows nothing about KiCad's connection, only its data types.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import NamedTuple

from kipy.proto.common.types import base_types_pb2 as base
from kipy.proto.common.types import enums_pb2 as enums
from kipy.proto.schematic import schematic_types_pb2 as sch

from kisim.library.kind import Kind
from kisim.library.sketch import Circle, Shape

MM = 1_000_000  # nanometres
LINE = round(0.254 * MM)  # the stroke width of KiCad's own LED body
READOUT_SIZE = round(1.27 * MM)  # KiCad's default text size
READOUT_GAP = round(0.635 * MM)  # between a readout and what it sits beside
READOUT_COLOR = (0, 150, 255)  # reads on light and dark themes
SPENT_COLOR = (150, 150, 150)  # a button that can go no further
# What tells the things KiSim adds to a symbol from the symbol's own: the opacity of a readout's text
# and of a button's outline, and the colour of a picture's outlines, which do not show. Both survive
# being saved. A custom property would be plainer, but KiCad 11.0 cannot open a file with one on a
# symbol's shape.
MARK = 0.997
BUTTON_MARK = 0.996  # for text of draw_controls()
UNSEEN_MARK = (1, 2, 3)
GLYPH_WIDTH = 0.8  # a generous average character width, in text sizes
CONTROL_PREFIX = "KiSim.Control."  # names the fields that are an adjustable part's buttons
CONTROL_ROLES = ("minus", "setting", "unit", "plus")
TITLE_PREFIX = "KiSim: "  # of a setting's name, where that is to be read: see with_controls()
BUTTON = round(2.54 * MM)  # a button's box
BUTTON_TEXT = round(1.778 * MM)
SETTING_CHARS = 6  # room kept for the setting, so the buttons stay put as it changes

_DRAWN = ("SchematicGraphicShape", "SchematicText", "SchematicTextBox")
_CCW = (0, 1, -1, 0)
_MIRROR_X = (1, 0, 0, -1)
_MIRROR_Y = (-1, 0, 0, 1)


def with_readout(
    instance: sch.SchematicSymbolInstance, definition: sch.SchematicSymbol, text: str
) -> sch.SchematicSymbol:
    """`definition` with `text` written beside the symbol, replacing any earlier readout.

    The readout goes below, above, right or left of the symbol, in that order of preference,
    on the first side no pin leaves from. A side without visible fields is preferred; on a side
    with fields, the readout sits beyond them. It is centred, so it reads the same however the
    symbol is turned or mirrored.
    """
    instance = getattr(instance, "proto", instance)  # kipy's wrapper, or the message itself
    result = sch.SchematicSymbol()
    result.CopyFrom(definition)
    kept = [child for child in definition.items if not _is_readout(child)]
    del result.items[:]
    for child in kept:
        result.items.add().CopyFrom(child)
    if not text:
        return result

    half_width = len(text) * READOUT_SIZE * GLYPH_WIDTH / 2
    matrix = _matrix(instance.transform)
    anchor = _spot(instance, kept, half_width, READOUT_SIZE / 2)

    # The matrix only turns and mirrors, so its transpose undoes it
    x, y = _apply((matrix[0], matrix[2], matrix[1], matrix[3]), anchor)
    item = sch.SchematicText()
    item.text.text = text
    item.text.position.x_nm, item.text.position.y_nm = round(x), round(y)
    attributes = item.text.attributes
    attributes.horizontal_alignment = enums.HorizontalAlignment.HA_CENTER
    attributes.vertical_alignment = enums.VerticalAlignment.VA_CENTER
    attributes.size.x_nm = attributes.size.y_nm = READOUT_SIZE
    attributes.line_spacing = 1
    attributes.visible = True
    # Text turns with the symbol. A quarter turn makes it upright again on screen.
    attributes.angle.value_degrees = 90.0 if matrix[0] == 0 else 0.0
    _set_color(attributes.color, READOUT_COLOR, MARK)
    result.items.add().item.Pack(item)
    return result


def _spot(
    instance, kept, half_width: float, half_height: float, taken=(), sizes=None
) -> tuple[float, float]:
    """Where to centre something this big beside the symbol, on screen and relative to the
    symbol's position: below, above, right or left of the symbol, in that order of preference,
    on the first side no pin that shows leaves from. A side without visible fields, or the boxes in `taken`,
    is preferred; on a side with them, it goes beyond them. `sizes`, if given, gives the half
    width and height for each side instead, for something laid out to suit the side."""
    matrix = _matrix(instance.transform)
    points = [_apply(matrix, point) for point in _outline(kept)] or [(0, 0)]
    box = [min(x for x, _ in points), min(y for _, y in points)]
    box += [max(x for x, _ in points), max(y for _, y in points)]

    pins = [_unpack(child, sch.SchematicPin) for child in kept if _is(child, "SchematicPin")]
    outward = [
        _apply(matrix, _inward(pin)) for pin in pins if pin.visible and _inward(pin) != (0, 0)
    ]
    pin_sides = {_side((-x, -y)) for x, y in outward}
    fields = _field_boxes(instance) + list(taken)
    field_sides = {_beside(box, field) for field in fields} - {None}

    allowed = [side for side in ("below", "above", "right", "left") if side not in pin_sides]
    free = [side for side in allowed if side not in field_sides]
    side = (free or allowed or ["below"])[0]

    # Move the edge past the bounding box and past any field already on that side
    left, top, right, bottom = box
    for field in fields:
        if _beside(box, field) == side:
            left, top = min(left, field[0]), min(top, field[1])
            right, bottom = max(right, field[2]), max(bottom, field[3])
    middle = ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
    if sizes is not None:
        half_width, half_height = sizes(side)
    return {
        "below": (middle[0], bottom + READOUT_GAP + half_height),
        "above": (middle[0], top - READOUT_GAP - half_height),
        "right": (right + READOUT_GAP + half_width, middle[1]),
        "left": (left - READOUT_GAP - half_width, middle[1]),
    }[side]


class Row(NamedTuple):
    """One of an adjustable part's settings, to show between its − and + buttons."""

    setting: str  # such as "9 V"
    room: int = 0  # the most characters it may need
    ends: tuple[bool, bool] = (False, False)  # whether it can go no lower, and no higher
    title: str = ""  # what the number is


def control_name(part: str, role: str, row: int = 0) -> str:
    """The name of a control field: role is one of CONTROL_ROLES; `part` is its UUID."""
    return f"{CONTROL_PREFIX}{role}{row or ''}:{part}"


def parse_control(name: str) -> tuple[str, str, int] | None:
    """The part's UUID, the role and the row of a control field's name, or None for any other."""
    if not name.startswith(CONTROL_PREFIX) or ":" not in name:
        return None
    role, part = name[len(CONTROL_PREFIX) :].split(":", 1)
    word = role.rstrip("0123456789")
    return (part, word, int(role[len(word) :] or 0)) if word in CONTROL_ROLES and part else None


def is_control(name: str) -> bool:
    """Whether a field of this name is one of KiSim's, whatever run it is from."""
    return parse_control(name) is not None or name.startswith(TITLE_PREFIX)


def with_controls(
    instance: sch.SchematicSymbolInstance,
    definition: sch.SchematicSymbol,
    rows: Sequence[Row],
) -> tuple[sch.SchematicSymbol, list[sch.SchematicField]]:
    """`definition` with boxes for − and + buttons, and the fields that are the buttons and the
    setting between them, beside the symbol where with_readout would put a readout: in a row,
    − on the left, above or below the symbol; in a column, + on top, to its left or right. Several
    settings are rows on any side, one below the other.

    There is room for the longest setting, so that the buttons stay under the pointer as it
    changes. A button that can go no further is grey.

    The setting, such as "9 V", is two fields, its number and its unit, so that KiCad's own editor
    has the number alone to change. That shows the field's name beside it, so its row's
    title says what the number is: its name is then TITLE_PREFIX and the title.

    The buttons are fields so that a click can tell them apart from the symbol: KiCad selects a
    field on its own, and names it. Their names, from control_name(), say whose they are. The
    boxes are drawn on the symbol, so they move and turn with it, and so do the fields.
    """
    instance = getattr(instance, "proto", instance)
    result = sch.SchematicSymbol()
    result.CopyFrom(definition)
    kept = [child for child in definition.items if not _is_control(child)]
    del result.items[:]
    for child in kept:
        result.items.add().CopyFrom(child)

    matrix = _matrix(instance.transform)
    readouts = [_text_box(_unpack(c, sch.SchematicText), matrix) for c in kept if _is_readout(c)]
    longest = max(max(len(row.setting), row.room) for row in rows)
    width = max(longest, SETTING_CHARS) * READOUT_SIZE * GLYPH_WIDTH
    pitch = BUTTON + READOUT_GAP  # from one button's centre to the setting's
    row = (width / 2 + pitch, BUTTON / 2 + pitch * (len(rows) - 1) / 2)
    column = (max(width, BUTTON) / 2, BUTTON / 2 + pitch)
    in_column = []

    def sizes(side):
        in_column.append(len(rows) == 1 and side in ("left", "right"))
        return column if in_column[-1] else row

    cx, cy = _spot(instance, kept, *row, taken=readouts, sizes=sizes)
    fields = []
    for i, shown in enumerate(rows):
        y = cy + (i - (len(rows) - 1) / 2) * pitch
        boxes, texts = _row(instance, matrix, shown, i, (cx, y), width, in_column[-1])
        for item in boxes:
            result.items.add().item.Pack(item)
        fields += texts
    return result, fields


def _row(instance, matrix, shown: Row, row: int, centre, width: float, in_column: bool):
    """The boxes of one row's buttons, and its fields. See with_controls()."""
    (cx, cy), (setting, _, ends, title) = centre, shown
    pitch = BUTTON + READOUT_GAP
    if in_column:
        centres = {"plus": (cx, cy - pitch), "setting": (cx, cy), "minus": (cx, cy + pitch)}
    else:
        dx = width / 2 + READOUT_GAP + BUTTON / 2
        centres = {"minus": (cx - dx, cy), "setting": (cx, cy), "plus": (cx + dx, cy)}

    number, _, unit = setting.partition(" ")
    (x, y), glyph = centres["setting"], READOUT_SIZE * GLYPH_WIDTH
    centres["setting"] = (x - (len(setting) - len(number)) * glyph / 2, y)
    centres["unit"] = (x + (len(setting) - len(unit)) * glyph / 2, y)

    undo = (matrix[0], matrix[2], matrix[1], matrix[3])  # the transpose undoes a turn or mirror
    colors = {
        "minus": SPENT_COLOR if ends[0] else READOUT_COLOR,
        "setting": READOUT_COLOR,
        "unit": READOUT_COLOR,
        "plus": SPENT_COLOR if ends[1] else READOUT_COLOR,
    }
    boxes = []
    for role in ("minus", "plus"):
        x, y = centres[role]
        corners = [
            _apply(undo, (x + dx * BUTTON / 2, y + dy * BUTTON / 2))
            for dx, dy in ((-1, -1), (1, 1))
        ]
        shape = base.GraphicShape()
        _stroke(shape.attributes.stroke, LINE, colors[role], MARK)
        shape.rectangle.top_left.x_nm = round(min(c[0] for c in corners))
        shape.rectangle.top_left.y_nm = round(min(c[1] for c in corners))
        shape.rectangle.bottom_right.x_nm = round(max(c[0] for c in corners))
        shape.rectangle.bottom_right.y_nm = round(max(c[1] for c in corners))
        _fill(shape.attributes.fill, colors[role], 0.15)
        item = sch.SchematicGraphicShape()
        item.shape.CopyFrom(shape)
        boxes.append(item)

    fields = []
    texts = {"minus": "\u2212", "setting": number, "unit": unit, "plus": "+"}
    for role, text in texts.items():
        if not text:
            continue  # a number without a unit
        x, y = centres[role]
        field = sch.SchematicField()
        field.name = control_name(instance.id.value, role, row)
        if title and role == "setting":
            field.name = TITLE_PREFIX + title
        field.visible = True
        field.show_name = False
        field.allow_auto_place = False
        field.text.text = text
        field.text.position.x_nm = round(instance.position.x_nm + x)
        field.text.position.y_nm = round(instance.position.y_nm + y)
        attributes = field.text.attributes
        attributes.horizontal_alignment = enums.HorizontalAlignment.HA_CENTER
        attributes.vertical_alignment = enums.VerticalAlignment.VA_CENTER
        is_button = role in ("minus", "plus")
        size = BUTTON_TEXT if is_button else READOUT_SIZE
        attributes.size.x_nm = attributes.size.y_nm = size
        attributes.bold = is_button
        attributes.line_spacing = 1
        attributes.visible = True
        # A field's angle turns with its symbol; a quarter turn makes it upright again
        attributes.angle.value_degrees = 90.0 if matrix[0] == 0 else 0.0
        _set_color(attributes.color, colors[role], 1.0)
        fields.append(field)
    return boxes, fields


def draw_controls(instance: sch.SchematicSymbolInstance) -> None:
    """Turn the control fields of `instance`, a symbol instance message, into text drawn on its
    symbol, in place: it looks the same, but there is no field for a click to find."""
    m = _matrix(instance.transform)
    undo = (m[0], m[2], m[1], m[3])  # the transpose undoes a turn or mirror
    for field in instance.user_fields:
        if not is_control(field.name):
            continue
        item = sch.SchematicText()
        item.text.CopyFrom(field.text)
        at = field.text.position
        x, y = _apply(undo, (at.x_nm - instance.position.x_nm, at.y_nm - instance.position.y_nm))
        item.text.position.x_nm, item.text.position.y_nm = round(x), round(y)
        item.text.attributes.color.a = BUTTON_MARK
        instance.definition.items.add().item.Pack(item)
    without_controls(instance)


def without_controls(instance: sch.SchematicSymbolInstance) -> None:
    """Remove the control fields from `instance`, a symbol instance message, in place."""
    kept = []
    for field in instance.user_fields:
        if not is_control(field.name):
            copy = sch.SchematicField()
            copy.CopyFrom(field)
            kept.append(copy)
    if len(kept) == len(instance.user_fields):
        return
    del instance.user_fields[:]
    for field in kept:
        instance.user_fields.add().CopyFrom(field)


def fields_of(instance: sch.SchematicSymbolInstance) -> list[sch.SchematicField]:
    """All of a symbol instance message's fields: KiCad's own, such as Value, and the user's."""
    own = (
        "reference_field", "value_field", "footprint_field", "datasheet_field",
        "description_field",
    )  # fmt: skip
    return [getattr(instance, n) for n in own if instance.HasField(n)] + list(instance.user_fields)


def hide_fields(instance: sch.SchematicSymbolInstance) -> None:
    """Hide every field of `instance`, in place."""
    for field in fields_of(instance):
        field.visible = False


def without_kisim_marks(definition: sch.SchematicSymbol) -> sch.SchematicSymbol | None:
    """`definition` without the button boxes and readouts KiSim draws on it, or None if it has
    none."""
    kept = [c for c in definition.items if not (_is_control(c) or _is_readout(c))]
    if len(kept) == len(definition.items):
        return None
    result = sch.SchematicSymbol()
    result.CopyFrom(definition)
    del result.items[:]
    for child in kept:
        result.items.add().CopyFrom(child)
    return result


def _is_control(child: sch.SchematicSymbolChild) -> bool:
    if _is(child, "SchematicText"):
        return _is_marked(_unpack(child, sch.SchematicText).text.attributes.color, BUTTON_MARK)
    if not _is(child, "SchematicGraphicShape"):
        return False
    shape = _unpack(child, sch.SchematicGraphicShape)
    color = shape.shape.attributes.stroke.color
    seen = tuple(round(channel * 255) for channel in (color.r, color.g, color.b))
    return _is_marked(color) or (color.a == 0 and seen == UNSEEN_MARK)


def _text_box(text: sch.SchematicText, matrix) -> tuple[float, float, float, float]:
    """A drawn text's rough screen box, relative to the symbol's position, as it reads upright."""
    x, y = _apply(matrix, (text.text.position.x_nm, text.text.position.y_nm))
    size = text.text.attributes.size.x_nm or READOUT_SIZE
    half_width, half_height = len(text.text.text) * size * GLYPH_WIDTH / 2, size / 2
    return (x - half_width, y - half_height, x + half_width, y + half_height)


def _is_readout(child: sch.SchematicSymbolChild) -> bool:
    if not _is(child, "SchematicText"):
        return False
    text = _unpack(child, sch.SchematicText)
    return _is_marked(text.text.attributes.color)


def _is_marked(color: base.Color, mark: float = MARK) -> bool:
    return abs(color.a - mark) < 1e-4


def _outline(children) -> list[tuple[float, float]]:
    """Points that bound the drawing and pins, in the symbol's own coordinates."""
    points = []
    for child in children:
        if _is(child, "SchematicPin"):
            pin = _unpack(child, sch.SchematicPin)
            points += [(pin.position.x_nm, pin.position.y_nm), _inner_end(pin)]
        elif _is(child, "SchematicGraphicShape") and not _is_control(child):
            points += _shape_points(_unpack(child, sch.SchematicGraphicShape).shape)
        elif _is(child, "SchematicText") and not (_is_readout(child) or _is_control(child)):
            position = _unpack(child, sch.SchematicText).text.position
            points.append((position.x_nm, position.y_nm))
    return points


def _shape_points(shape: base.GraphicShape) -> list[tuple[float, float]]:
    def xy(vector):
        return (vector.x_nm, vector.y_nm)

    kind = shape.WhichOneof("geometry")
    if kind == "segment":
        return [xy(shape.segment.start), xy(shape.segment.end)]
    if kind == "rectangle":
        return [xy(shape.rectangle.top_left), xy(shape.rectangle.bottom_right)]
    if kind == "arc":
        return [xy(shape.arc.start), xy(shape.arc.mid), xy(shape.arc.end)]
    if kind == "bezier":
        b = shape.bezier
        return [xy(b.start), xy(b.control1), xy(b.control2), xy(b.end)]
    if kind == "circle":
        (cx, cy), (px, py) = xy(shape.circle.center), xy(shape.circle.radius_point)
        r = math.hypot(px - cx, py - cy)
        return [(cx - r, cy - r), (cx + r, cy + r)]
    if kind == "ellipse":
        (cx, cy), r = xy(shape.ellipse.center), shape.ellipse.major_radius.value_nm
        return [(cx - r, cy - r), (cx + r, cy + r)]
    if kind == "polygon":
        return [
            xy(node.point)
            for polygon in shape.polygon.polygons
            for node in polygon.outline.nodes
            if node.HasField("point")
        ]
    return []


def is_upright(instance: sch.SchematicSymbolInstance, field: sch.SchematicField) -> bool:
    """Whether a field reads from left to right on screen. A field's angle turns with its symbol."""
    turned = _matrix(instance.transform)[0] == 0
    return (field.text.attributes.angle.value_degrees % 180 == 90) == turned


def runs_right(instance: sch.SchematicSymbolInstance, angle: float) -> bool:
    """Whether left-aligned text of a field runs to the right of its position on screen, or up if
    on its side: KiCad turns and mirrors the box that the text fills along with the symbol."""
    x, y = _apply(_matrix(instance.transform), (0, -1) if angle % 180 == 90 else (1, 0))
    return x > 0 if abs(x) > abs(y) else y < 0


def _runs_down(instance: sch.SchematicSymbolInstance, angle: float) -> bool:
    """The same for whether top-aligned text runs down from its position, or right if on its
    side."""
    x, y = _apply(_matrix(instance.transform), (1, 0) if angle % 180 == 90 else (0, 1))
    return x > 0 if abs(x) > abs(y) else y > 0


def field_box(
    instance: sch.SchematicSymbolInstance, field: sch.SchematicField
) -> tuple[float, float, float, float]:
    """About where a field's text is on screen, relative to the symbol's position."""
    attributes = field.text.attributes
    angle = attributes.angle.value_degrees
    length = len(field.text.text) * (attributes.size.x_nm or READOUT_SIZE) * GLYPH_WIDTH
    height = attributes.size.y_nm or READOUT_SIZE
    x = field.text.position.x_nm - instance.position.x_nm
    y = field.text.position.y_nm - instance.position.y_nm
    before = {
        enums.HorizontalAlignment.HA_LEFT: 0.0, enums.HorizontalAlignment.HA_RIGHT: length,
    }.get(attributes.horizontal_alignment, length / 2)  # fmt: skip
    over = {
        enums.VerticalAlignment.VA_TOP: 0.0, enums.VerticalAlignment.VA_BOTTOM: height,
    }.get(attributes.vertical_alignment, height / 2)  # fmt: skip
    if not runs_right(instance, angle):
        before = length - before
    if not _runs_down(instance, angle):
        over = height - over
    if is_upright(instance, field):
        return (x - before, y - over, x - before + length, y - over + height)
    return (x - over, y + before - length, x - over + height, y + before)


def _field_boxes(instance: sch.SchematicSymbolInstance) -> list[tuple[float, float, float, float]]:
    """Rough screen boxes of the visible fields, relative to the symbol's position."""
    return [
        field_box(instance, field)
        for field in fields_of(instance)
        if field.visible and field.text.text and not is_control(field.name)
    ]


def _beside(box, field) -> str | None:
    """Which side of `box` the centre of `field` lies on, or None if over it."""
    x, y = (field[0] + field[2]) / 2, (field[1] + field[3]) / 2
    beyond = {
        "below": y - box[3],
        "above": box[1] - y,
        "right": x - box[2],
        "left": box[0] - x,
    }
    side = max(beyond, key=beyond.get)
    return side if beyond[side] > 0 else None


def _side(vector) -> str:
    """The screen side a direction points to. Screen y grows downwards."""
    x, y = vector
    if abs(x) >= abs(y):
        return "right" if x > 0 else "left"
    return "below" if y > 0 else "above"


def redraw(
    instance: sch.SchematicSymbolInstance, kind: Kind, values: dict, params: dict
) -> sch.SchematicSymbol | None:
    """The symbol's definition with `kind`'s drawing for `values`, keeping its pins and fields.

    None if it cannot have one: a kind without a drawing, or a symbol with more than one unit
    or whose pins do not match the kind's, keeps its own.
    """
    instance = getattr(instance, "proto", instance)  # kipy's wrapper, or the message itself
    if kind.body_mm <= 0:
        return None
    definition = instance.definition
    pins = [
        _unpack(child, sch.SchematicPin) for child in definition.items if _is(child, "SchematicPin")
    ]
    if definition.unit_count > 1 or len(pins) != len(kind.pins):
        return None
    ordered = _order(pins, kind.pins)
    if ordered is None:
        return None

    start, end = (_inner_end(ordered[i]) for i in kind.frame)
    toward = None if kind.side is None else _inner_end(ordered[kind.side])
    frame = _Frame(start, end, round(kind.body_mm * MM), _matrix(instance.transform), toward)
    if frame.half == 0:
        return None

    result = sch.SchematicSymbol()
    result.CopyFrom(definition)
    del result.items[:]
    for child in definition.items:
        if not any(_is(child, name) for name in _DRAWN):
            result.items.add().CopyFrom(child)

    for shape in kind.draw(values, params, frame.emission):
        frame.add(shape)
    for item in frame.items:
        result.items.add().item.Pack(item)
    return result


class _Frame:
    """Draws in units of the body's half-length, with the body centred between the pins.

    x runs from the minus pin to the plus pin. y runs along `v`: towards `toward` if given, else
    towards the LED's arrows, above the body on screen when the pins lie side by side, or to its
    right when they lie one above the other.
    """

    def __init__(self, start, end, largest, matrix, toward=None):
        self.start, self.end = start, end
        dx, dy = end[0] - start[0], end[1] - start[1]
        self.half = math.hypot(dx, dy) / 2
        self.items: list[sch.SchematicGraphicShape | sch.SchematicText] = []
        if self.half == 0:
            return
        self.centre = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
        self.u = (dx / (2 * self.half), dy / (2 * self.half))
        self.scale = min(self.half, largest)
        self.matrix = matrix

        side = (-self.u[1], self.u[0])
        screen_axis, screen_side = _apply(matrix, self.u), _apply(matrix, side)
        horizontal = abs(screen_axis[0]) > abs(screen_axis[1])
        if horizontal:
            towards_arrows = screen_side[1] < 0  # up on screen
            # The direction along `u` that goes right on screen
            self.emission = 1 if screen_axis[0] > 0 else -1
        else:
            towards_arrows = screen_side[0] > 0  # right on screen
            # The direction along `u` that goes up on screen
            self.emission = 1 if screen_axis[1] < 0 else -1
        if toward is not None:
            offset = (toward[0] - self.centre[0]) * side[0] + (toward[1] - self.centre[1]) * side[1]
            towards_arrows = offset >= 0
        self.v = side if towards_arrows else (-side[0], -side[1])

    def point(self, x: float, y: float) -> tuple[int, int]:
        cx, cy = self.centre
        s = self.scale
        return (
            round(cx + (self.u[0] * x + self.v[0] * y) * s),
            round(cy + (self.u[1] * x + self.v[1] * y) * s),
        )

    def line(self, points, color=None, width=LINE, closed=False, fill=None, alpha=1.0):
        shape = base.GraphicShape()
        _stroke(shape.attributes.stroke, width, color)
        outline = shape.polygon.polygons.add().outline
        for x, y in points:
            px, py = self.point(x, y)
            node = outline.nodes.add()
            node.point.x_nm, node.point.y_nm = px, py
        outline.closed = closed
        _fill(shape.attributes.fill, fill, alpha)
        self._add(shape)

    def circle(self, x, y, radius, color=None, width=0, fill=None, alpha=1.0):
        shape = base.GraphicShape()
        _stroke(shape.attributes.stroke, width, color, alpha)
        shape.circle.center.x_nm, shape.circle.center.y_nm = self.point(x, y)
        shape.circle.radius_point.x_nm, shape.circle.radius_point.y_nm = self.point(x + radius, y)
        _fill(shape.attributes.fill, fill, alpha)
        self._add(shape)

    def add(self, shape: Shape) -> None:
        if isinstance(shape, Circle):
            width = LINE if shape.outline else 0
            x, y = shape.center
            self.circle(
                x, y, shape.radius, color=shape.color, width=width, fill=shape.fill,
                alpha=shape.alpha,
            )  # fmt: skip
        else:
            self.line(
                shape.points, color=shape.color, closed=shape.closed, fill=shape.fill,
                alpha=shape.alpha,
            )  # fmt: skip

    def _add(self, shape: base.GraphicShape) -> None:
        item = sch.SchematicGraphicShape()
        item.shape.CopyFrom(shape)
        self.items.append(item)


def _order(pins: list[sch.SchematicPin], names) -> list[sch.SchematicPin] | None:
    """The pins in the order of the kind's pin names or numbers, as kind.net() matches them.

    Two pins that match nothing are taken as plus then minus by number, the higher first. None
    if the pins cannot be matched.
    """
    ordered = []
    for wanted in names:
        found = [pin for pin in pins if pin.name in wanted] or [
            pin for pin in pins if pin.number in wanted
        ]
        if not found or found[0] in ordered:
            break
        ordered.append(found[0])
    else:
        return ordered
    if len(pins) != 2:
        return None
    # One known pin is enough to place the other
    for i, wanted in enumerate(names):
        if any(pin.name in wanted or pin.number in wanted for pin in pins):
            known = next(pin for pin in pins if pin.name in wanted or pin.number in wanted)
            other = next(pin for pin in pins if pin is not known)
            return [known, other] if i == 0 else [other, known]
    return sorted(pins, key=lambda pin: pin.number, reverse=True)


def _inner_end(pin: sch.SchematicPin) -> tuple[int, int]:
    """Where the pin meets the body."""
    x, y = pin.position.x_nm, pin.position.y_nm
    length = pin.length.value_nm
    dx, dy = _inward(pin)
    return x + dx * length, y + dy * length


def _inward(pin: sch.SchematicPin) -> tuple[int, int]:
    """The direction from where a wire connects to the pin towards the body."""
    return {
        sch.SchematicPinOrientation.SPO_RIGHT: (1, 0),
        sch.SchematicPinOrientation.SPO_LEFT: (-1, 0),
        sch.SchematicPinOrientation.SPO_UP: (0, -1),
        sch.SchematicPinOrientation.SPO_DOWN: (0, 1),
    }.get(pin.orientation, (0, 0))


def _matrix(transform: sch.SchematicSymbolTransform) -> tuple[int, int, int, int]:
    """KiCad's symbol transform (x1, y1, x2, y2), built the way SCH_SYMBOL::SetOrientation does."""
    turns = {
        sch.SchematicSymbolOrientation.SSO_90: 1,
        sch.SchematicSymbolOrientation.SSO_180: 2,
        sch.SchematicSymbolOrientation.SSO_270: 3,
    }.get(transform.orientation, 0)
    steps = [_CCW] * turns
    if transform.mirror_x:
        steps.append(_MIRROR_X)
    if transform.mirror_y:
        steps.append(_MIRROR_Y)

    m = (1, 0, 0, 1)
    for t in steps:
        m = (
            m[0] * t[0] + m[2] * t[1],
            m[1] * t[0] + m[3] * t[1],
            m[0] * t[2] + m[2] * t[3],
            m[1] * t[2] + m[3] * t[3],
        )
    return m


def _apply(m, vector) -> tuple[float, float]:
    x, y = vector
    return m[0] * x + m[1] * y, m[2] * x + m[3] * y


def _stroke(stroke: base.StrokeAttributes, width: int, color, alpha: float = 1.0) -> None:
    stroke.width.value_nm = width
    stroke.style = enums.StrokeLineStyle.SLS_SOLID
    if color:
        _set_color(stroke.color, color, alpha)


def _fill(fill: base.GraphicFillAttributes, color, alpha: float) -> None:
    if color is None or alpha <= 0:
        fill.fill_type = base.GraphicFillType.GFT_UNFILLED
    else:
        fill.fill_type = base.GraphicFillType.GFT_FILLED_WITH_COLOR
        _set_color(fill.color, color, alpha)


def _set_color(target: base.Color, rgb, alpha: float) -> None:
    target.r, target.g, target.b = (channel / 255 for channel in rgb)
    target.a = alpha


def _is(child: sch.SchematicSymbolChild, name: str) -> bool:
    return child.item.type_url.endswith(f".{name}")


def _unpack(child: sch.SchematicSymbolChild, kind):
    item = kind()
    child.item.Unpack(item)
    return item
