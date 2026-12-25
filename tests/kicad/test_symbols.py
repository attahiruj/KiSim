"""Where symbols.with_readout puts a readout, with hand-made symbols instead of KiCad."""

import itertools

import pytest
from kipy.proto.schematic import schematic_types_pb2 as sch

from kisim.kicad import symbols
from kisim.kicad.symbols import MM, _apply, _matrix

O = sch.SchematicSymbolOrientation
P = sch.SchematicPinOrientation


def _instance(pins, circle, fields=(), orientation=O.SSO_0, mirror_x=False, mirror_y=False):
    """`pins` are (number, name, x, y, orientation, length) in mm; `circle` is (x, y, r)."""
    instance = sch.SchematicSymbolInstance()
    instance.position.x_nm, instance.position.y_nm = 100 * MM, 100 * MM
    instance.transform.orientation = orientation
    instance.transform.mirror_x, instance.transform.mirror_y = mirror_x, mirror_y
    for number, name, x, y, direction, length in pins:
        pin = sch.SchematicPin()
        pin.number, pin.name, pin.visible = number, name, name != "NC"
        pin.position.x_nm, pin.position.y_nm = round(x * MM), round(y * MM)
        pin.orientation, pin.length.value_nm = direction, round(length * MM)
        instance.definition.items.add().item.Pack(pin)
    shape = sch.SchematicGraphicShape()
    x, y, r = circle
    shape.shape.circle.center.x_nm, shape.shape.circle.center.y_nm = round(x * MM), round(y * MM)
    shape.shape.circle.radius_point.x_nm = round((x + r) * MM)
    shape.shape.circle.radius_point.y_nm = round(y * MM)
    instance.definition.items.add().item.Pack(shape)
    for i, (text, dx, dy) in enumerate(fields):
        field = instance.reference_field if i == 0 else instance.value_field
        field.visible, field.text.text = True, text
        field.text.position.x_nm = instance.position.x_nm + round(dx * MM)
        field.text.position.y_nm = instance.position.y_nm + round(dy * MM)
        field.text.attributes.size.x_nm = field.text.attributes.size.y_nm = round(1.27 * MM)
    return instance


# Shaped like the stock symbols, in KiCad's internal coordinates (y grows downwards)
TEST_POINT = ([("1", "1", 0, 0, P.SPO_UP, 2.54)], (0, -3.302, 0.762))
VOLTMETER = (
    [
        ("1", "+", 0, -5.08, P.SPO_DOWN, 2.54),
        ("2", "-", 0, 5.08, P.SPO_UP, 2.54),
        ("3", "out", 5.08, 0, P.SPO_LEFT, 2.54),
    ],
    (0, 0, 2.54),
)


def _readout(instance, text="2.98 V"):
    result = symbols.with_readout(instance, instance.definition, text)
    found = []
    for child in result.items:
        if child.item.type_url.endswith(".SchematicText"):
            item = sch.SchematicText()
            child.item.Unpack(item)
            found.append(item)
    return result, found


def _screen(instance, vector):
    return _apply(_matrix(instance.transform), vector)


@pytest.mark.parametrize("shape", [TEST_POINT, VOLTMETER], ids=["test point", "voltmeter"])
@pytest.mark.parametrize(
    "orientation, mirror_x, mirror_y",
    list(itertools.product([O.SSO_0, O.SSO_90, O.SSO_180, O.SSO_270], [False, True], [False])),
)
def test_readout_sits_clear_of_the_body_and_off_the_pin_sides(
    shape, orientation, mirror_x, mirror_y
):
    instance = _instance(*shape, orientation=orientation, mirror_x=mirror_x, mirror_y=mirror_y)
    _, [text] = _readout(instance)
    x, y = _screen(instance, (text.text.position.x_nm, text.text.position.y_nm))

    for _, _, px, py, _, _ in shape[0]:  # where wires connect, on screen
        sx, sy = _screen(instance, (px * MM, py * MM))
        # The readout is not out along any pin: not in the same direction from the centre
        assert not (abs(sx) > abs(sy) and sx * x > 0 and abs(x) > abs(y)), (sx, sy, x, y)
        assert not (abs(sy) > abs(sx) and sy * y > 0 and abs(y) > abs(x)), (sx, sy, x, y)
    # Upright on screen: a quarter-turned symbol gets a quarter-turned text
    turned = _matrix(instance.transform)[0] == 0
    assert text.text.attributes.angle.value_degrees == (90.0 if turned else 0.0)


def test_readout_prefers_a_side_without_fields_and_is_replaced_not_added():
    pins = [
        ("1", "1", -3.81, 0, P.SPO_RIGHT, 1.27),
        ("2", "2", 3.81, 0, P.SPO_LEFT, 1.27),
    ]
    # A horizontal part with its reference below: the readout should go above
    instance = _instance(pins, (0, 0, 1.0), fields=[("R1", 0, 2.54)])
    result, [text] = _readout(instance)
    assert text.text.position.y_nm < -1.0 * MM

    instance.definition.CopyFrom(result)
    result, found = _readout(instance, "3.05 mA")
    assert [t.text.text for t in found] == ["3.05 mA"]
    _, found = _readout(instance, "")
    assert found == []


def test_with_fields_on_every_free_side_the_readout_goes_past_them():
    pins = [
        ("1", "1", -3.81, 0, P.SPO_RIGHT, 1.27),
        ("2", "2", 3.81, 0, P.SPO_LEFT, 1.27),
    ]
    instance = _instance(pins, (0, 0, 1.0), fields=[("R1", 0, 2.54), ("330", 0, -2.54)])
    _, [text] = _readout(instance)
    assert text.text.position.y_nm > 2.54 * MM + 0.635 * MM  # below the reference


def _shapes(result):
    """The circles' centres and the polylines' points of a redrawn definition, in mm."""
    circles, lines = [], []
    for child in result.items:
        if child.item.type_url.endswith(".SchematicGraphicShape"):
            item = sch.SchematicGraphicShape()
            child.item.Unpack(item)
            shape = item.shape
            if shape.WhichOneof("geometry") == "circle":
                c = shape.circle.center
                circles.append((c.x_nm / MM, c.y_nm / MM))
            else:
                nodes = shape.polygon.polygons[0].outline.nodes
                lines.append([(n.point.x_nm / MM, n.point.y_nm / MM) for n in nodes])
    return circles, lines


# The stock Switch:SW_SPDT, in KiCad's internal coordinates (y grows downwards)
SPDT = [
    ("1", "A", 5.08, -2.54, P.SPO_LEFT, 2.54),
    ("2", "B", -5.08, 0, P.SPO_RIGHT, 2.54),
    ("3", "C", 5.08, 2.54, P.SPO_LEFT, 2.54),
]


@pytest.mark.parametrize("state, throw", [("A", (2.032, -2.54)), ("C", (2.032, 2.54))])
def test_changeover_drawing_sits_on_the_stock_contacts_and_points_to_the_throw(state, throw):
    from kisim.library.inputs.changeover import KIND

    instance = _instance(SPDT, (0, 0, 0.5))
    circles, [lever] = _shapes(symbols.redraw(instance, KIND, {"input": state}, {}))
    expected = [(-2.032, 0), (2.032, -2.54), (2.032, 2.54)]
    for point in expected:
        assert any(abs(x - point[0]) < 0.01 and abs(y - point[1]) < 0.01 for x, y in circles)
    end = lever[-1]
    assert abs(end[0] - throw[0]) < 0.5 and abs(end[1] - throw[1]) < 0.5, lever


# The stock Device:R_Potentiometer: pin 1 on top, the wiper (2) on the right, pin 3 below
POT = [
    ("1", "1", 0, -3.81, P.SPO_DOWN, 1.27),
    ("2", "2", 3.81, 0, P.SPO_LEFT, 1.27),
    ("3", "3", 0, 3.81, P.SPO_UP, 1.27),
]


@pytest.mark.parametrize("position, tip_y", [(0.5, 0.0), (1.0, -2.54), (0.0, 2.54)])
def test_potentiometer_wiper_points_at_its_position_from_the_wiper_side(position, tip_y):
    from kisim.library.inputs.potentiometer import KIND

    instance = _instance(POT, (0, 0, 0.5))
    params = {"position": position, "zigzag": False}
    _, lines = _shapes(symbols.redraw(instance, KIND, {"input": (position, 0.1)}, params))
    arrow = lines[-1]
    tip = arrow[0]
    assert tip == pytest.approx((0.45 * 2.54, tip_y), abs=0.01)  # stock tip is at x = 1.143
    lead = lines[-2]
    assert lead[0] == pytest.approx((2.54, 0), abs=0.01)  # starts where the wiper pin ends


BATTERY = (
    [("1", "+", 0, -5.08, P.SPO_DOWN, 2.54), ("2", "-", 0, 5.08, P.SPO_UP, 2.54)],
    (0, 0, 2.0),
)
RESISTOR = (
    [("1", "1", -3.81, 0, P.SPO_RIGHT, 1.27), ("2", "2", 3.81, 0, P.SPO_LEFT, 1.27)],
    (0, 0, 1.0),
)


def _controls(instance, setting="9 V"):
    instance.id.value = "uuid-V1"
    result, fields = symbols.with_controls(instance, instance.definition, [symbols.Row(setting)])
    boxes = []
    for child in result.items:
        if child.item.type_url.endswith(".SchematicGraphicShape"):
            shape = sch.SchematicGraphicShape()
            child.item.Unpack(shape)
            if symbols._is_control(child):
                boxes.append(shape)
    return result, {symbols.parse_control(f.name)[1]: f for f in fields}, boxes


def _relative(instance, field):
    return (
        field.text.position.x_nm - instance.position.x_nm,
        field.text.position.y_nm - instance.position.y_nm,
    )


@pytest.mark.parametrize("orientation", [O.SSO_0, O.SSO_90, O.SSO_180, O.SSO_270])
def test_beside_an_upright_part_the_buttons_stack_with_plus_on_top(orientation):
    instance = _instance(*BATTERY, fields=[("BT1", 3.81, 0)], orientation=orientation)
    _, fields, boxes = _controls(instance)
    texts = {role: field.text.text for role, field in fields.items()}
    assert texts == {"minus": "\u2212", "setting": "9", "unit": "V", "plus": "+"}
    assert all(symbols.parse_control(f.name)[0] == "uuid-V1" for f in fields.values())
    assert len(boxes) == 2
    minus, setting, plus = (_relative(instance, fields[r]) for r in ("minus", "setting", "plus"))
    turned = _matrix(instance.transform)[0] == 0
    if turned:  # now lying across the screen: a row below or above, minus on the left
        assert minus[1] == setting[1] == plus[1] and minus[0] < setting[0] < plus[0]
    else:  # a column on the side away from its reference
        assert minus[0] == plus[0] and plus[1] < setting[1] < minus[1]
        assert setting[0] < plus[0] < _relative(instance, fields["unit"])[0]
        assert setting[0] < -2.0 * MM
    # Upright on screen, like readouts
    for field in fields.values():
        assert field.text.attributes.angle.value_degrees == (90.0 if turned else 0.0)


def test_a_hidden_pin_does_not_keep_the_buttons_from_a_side():
    """The DHT11 has pins on every side, but the one on its left is hidden."""
    dht = [
        ("1", "VDD", 0, -7.62, P.SPO_DOWN, 2.54), ("2", "DATA", 7.62, 0, P.SPO_LEFT, 2.54),
        ("3", "NC", -5.08, 0, P.SPO_RIGHT, 2.54), ("4", "GND", 0, 7.62, P.SPO_UP, 2.54),
    ]  # fmt: skip
    instance = _instance(dht, (0, 0, 5.08))
    _, fields, _ = _controls(instance, "25 \u00b0C")
    assert all(_relative(instance, field)[0] < -5.08 * MM for field in fields.values())


def test_buttons_are_replaced_not_added_and_skip_their_own_fields_when_placed():
    instance = _instance(*RESISTOR, fields=[("R1", 0, -2.54)])
    result, fields, _ = _controls(instance)
    assert fields["setting"].text.position.y_nm > instance.position.y_nm  # below: free
    instance.definition.CopyFrom(result)
    for field in fields.values():
        instance.user_fields.add().CopyFrom(field)
    _, fields_again, boxes_again = _controls(instance, "10 V")
    assert len(boxes_again) == 2  # the old boxes were dropped
    assert _relative(instance, fields_again["plus"]) == _relative(instance, fields["plus"])
    symbols.without_controls(instance)
    assert list(instance.user_fields) == []


def test_the_buttons_stay_put_as_the_setting_changes_and_are_grey_at_an_end():
    def place(setting, ends):
        instance = _instance(*RESISTOR, fields=[("R1", 0, -2.54)])
        instance.id.value = "uuid-V1"
        _, fields = symbols.with_controls(
            instance, instance.definition, [symbols.Row(setting, 9, ends)]
        )
        colors = [round(f.text.attributes.color.r * 255) for f in fields]
        buttons = [f for f in fields if symbols.parse_control(f.name)[1] in ("minus", "plus")]
        return [_relative(instance, f) for f in buttons], colors

    short, colors = place("0 lx", (True, False))
    grey, blue = symbols.SPENT_COLOR[0], symbols.READOUT_COLOR[0]
    assert colors == [grey, blue, blue, blue]
    long, colors = place("100000 lx", (False, True))
    assert short == long and colors == [blue, blue, blue, grey]


@pytest.mark.parametrize("shape", [BATTERY, RESISTOR])  # with its buttons at a side, and below
def test_each_of_several_settings_has_a_row_of_its_own(shape):
    instance = _instance(*shape, fields=[("BT1", 3.81, 0)])
    instance.id.value = "uuid-V1"
    rows = [symbols.Row("25 \u00b0C"), symbols.Row("1013 hPa"), symbols.Row("50 %")]
    _, fields = symbols.with_controls(instance, instance.definition, rows)
    at = {symbols.parse_control(f.name)[1:]: _relative(instance, f) for f in fields}
    assert len(at) == len(fields) == 12
    lines = []
    for i in range(3):
        minus, number, plus = (at[role, i] for role in ("minus", "setting", "plus"))
        assert minus[1] == number[1] == plus[1] and minus[0] < number[0] < plus[0]
        lines.append(minus[1])
        assert minus[0] == at["minus", 0][0] and plus[0] == at["plus", 0][0]
    assert lines[1] - lines[0] == lines[2] - lines[1] > symbols.BUTTON


def test_control_names_round_trip_and_other_fields_are_not_controls():
    name = symbols.control_name("uuid-V1", "plus")
    assert symbols.parse_control(name) == ("uuid-V1", "plus", 0)
    assert symbols.parse_control(symbols.control_name("uuid-V1", "unit", 2)) == (
        "uuid-V1",
        "unit",
        2,
    )
    for other in ("Reference", "KiSim.Role", "KiSim.Control.sideways:uuid-V1", ""):
        assert symbols.parse_control(other) is None
