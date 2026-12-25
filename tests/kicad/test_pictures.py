"""Pictures of parts beside their symbols, without and with a headless KiCad 11."""

import shutil
from pathlib import Path

import pytest
from kipy.proto.schematic import schematic_types_pb2 as sch
from support.kicad import needs_kicad, open_kicad

from kisim.circuit import model
from kisim.kicad import link, pictures, symbols
from kisim.kicad.view import View
from kisim.library.displays.oled import Frame
from kisim.library.picture import Box, Disc, Picture

MM = symbols.MM
EXAMPLES = Path(__file__).parents[2] / "examples"
TURNS = [
    (orientation, x, y)
    for orientation in (1, 2, 3, 4)
    for x, y in ((False, False), (True, False), (False, True))
]


def _symbol(orientation=1, mirror_x=False, mirror_y=False):
    """One with a body of 10 x 20 mm, at (100, 100) mm."""
    instance = sch.SchematicSymbolInstance()
    instance.position.x_nm = instance.position.y_nm = 100 * MM
    instance.transform.orientation = orientation
    instance.transform.mirror_x, instance.transform.mirror_y = mirror_x, mirror_y
    body = sch.SchematicGraphicShape()
    body.shape.rectangle.top_left.x_nm, body.shape.rectangle.top_left.y_nm = -5 * MM, -10 * MM
    body.shape.rectangle.bottom_right.x_nm = 5 * MM
    body.shape.rectangle.bottom_right.y_nm = 10 * MM
    instance.definition.items.add().item.Pack(body)
    return instance


def _drawn(instance, definition):
    """The picture's shapes on screen, relative to the symbol, in mm: their fill and box."""
    m, found = symbols._matrix(instance.transform), []
    for child in definition.items:
        if symbols._is_control(child):
            shape = symbols._unpack(child, sch.SchematicGraphicShape).shape
            points = [symbols._apply(m, p) for p in symbols._shape_points(shape)]
            fill = shape.attributes.fill.color
            box = tuple(round(v / MM, 3) for v in pictures._around(points))
            found.append((tuple(round(c * 255) for c in (fill.r, fill.g, fill.b)), box))
    return found


@pytest.mark.parametrize("turn", TURNS)
def test_a_picture_is_upright_however_its_symbol_is_turned(turn):
    instance = _symbol(*turn)
    picture = Picture(30, 10, [Box(0, 0, 30, 10, (1, 1, 1)), Disc(3, 2, 1, (2, 2, 2))])
    corner = pictures.place(instance, instance.definition, 30, 10)
    result = pictures.with_picture(instance, instance.definition, picture, corner)
    left, top = (v / MM for v in corner)
    disc = ((2, 2, 2), (left + 2, top + 1, left + 4, top + 3))
    board = ((1, 1, 1), (left, top, left + 30, top + 10))
    # What lies on top is both first, for KiCad's OpenGL canvas, and last, for its Cairo one
    assert _drawn(instance, result) == [disc, board, disc]
    wide = symbols._matrix(instance.transform)[0] == 0
    assert left == pytest.approx((10 if wide else 5) + 2.54)
    # Stop, or the clean-up after a crash, takes it away again
    assert symbols.without_kisim_marks(result) == instance.definition


def test_a_picture_goes_where_there_is_room():
    instance = _symbol()

    def corner(*taken):
        x, y = pictures.place(instance, instance.definition, 30, 10, [
            tuple(v * MM for v in box) for box in taken
        ])  # fmt: skip
        return round(x / MM, 2), round(y / MM, 2)

    right, left = (107, 90, 140, 110), (60, 90, 93, 110)
    assert corner() == (7.54, -5)
    assert corner(right) == (-37.54, -5)
    assert corner(right, left) == (-15, -22.54)
    wire = (110, 0, 110.5, 200)
    assert corner(wire, left, (80, 0, 120, 89), (80, 111, 120, 200)) == (12.62, -5)


@needs_kicad
def test_a_display_shows_its_screen_beside_its_symbol_and_stop_leaves_no_trace(tmp_path):
    sheet = Path(shutil.copy(EXAMPLES / "08_display_test" / "08_display_test.kicad_sch", tmp_path))
    with open_kicad(sheet) as kicad:
        schematic = kicad.get_schematic()

        def ds1():
            return next(s for s in schematic.get_symbols() if s.reference == "DS5")

        stock, uuid = ds1().definition.proto, ds1().id.value
        circuit = model.build(link.read(schematic).parts)
        screen = next(c for c in circuit.components if c.uuid == uuid).params["screen"]
        view = View(schematic, circuit.components)
        view.start()
        blank = _drawn(ds1().proto, ds1().definition.proto)
        x, y = ds1().position.x, ds1().position.y
        area = pictures._around([p for _, (a, b, c, d) in blank for p in ((a, b), (c, d))])
        area = (area[0] * MM + x, area[1] * MM + y, area[2] * MM + x, area[3] * MM + y)
        taken = pictures.areas(schematic, uuid)
        assert not any(pictures._overlap(area, a) for a in taken)
        own = [(a + x, b + y, c + x, d + y) for a, b, c, d in symbols._field_boxes(ds1().proto)]
        assert own and set(own) <= set(taken)  # nor may it cover its own text

        screen.frame = Frame((1 << 127, *[0] * 63), 255)
        view.show(uuid, {})
        lit = _drawn(ds1().proto, ds1().definition.proto)
        assert len(lit) == len(blank) + 2

        turned = ds1()
        turned.proto.transform.orientation = sch.SchematicSymbolOrientation.SSO_90
        link.update_items(schematic, [turned])
        view._looked.clear()
        view.show(uuid, {})  # upright again, though the screen is the same
        sizes = [[(c - a, d - b) for _, (a, b, c, d) in shapes]
                 for shapes in (lit, _drawn(ds1().proto, ds1().definition.proto))]  # fmt: skip
        assert sizes[1] == [pytest.approx(size, abs=2e-3) for size in sizes[0]]

        view.stop()
        assert ds1().definition.proto == stock
