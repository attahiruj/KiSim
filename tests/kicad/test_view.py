"""View's drawings, through a headless KiCad 11."""

import shutil
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest
from kipy.proto.schematic import schematic_types_pb2 as sch
from support.kicad import FIXTURE, needs_kicad, open_kicad

from kisim.circuit import model
from kisim.kicad import link
from kisim.kicad.view import View, remove_leftover_controls

pytestmark = needs_kicad
EXAMPLES = Path(__file__).parents[2] / "examples"


def _view(schematic, probes=None):
    """A View of the fixture's circuit, with KiSim.Probe set on the parts in `probes`."""
    probes = probes or {}
    components = [
        replace(c, probe=probes.get(c.reference, c.probe))
        for c in model.build(link.read(schematic).parts).components
    ]
    return View(schematic, components)


def test_push_button_shows_pressed_and_released(kicad):
    schematic = kicad.get_schematic()

    def sw1():
        return next(s for s in schematic.get_symbols() if s.reference == "SW1")

    def lines():
        """The polylines drawn, as point lists, ignoring the IDs KiCad gives them."""
        found = []
        for child in sw1().definition.proto.items:
            if child.item.type_url.endswith(".SchematicGraphicShape"):
                shape = sch.SchematicGraphicShape()
                child.item.Unpack(shape)
                for polygon in shape.shape.polygon.polygons:
                    found.append([(n.point.x_nm, n.point.y_nm) for n in polygon.outline.nodes])
        return sorted(found)

    stock = sw1().definition.proto
    view = _view(schematic)
    view.start()
    released = lines()
    assert released and sw1().definition.proto != stock

    view.show(sw1().id.value, {"input": True})
    assert lines() != released
    view.show(sw1().id.value, {"input": False})
    assert lines() == released

    view.stop()
    assert sw1().definition.proto == stock
    assert not schematic.is_document_modified()


def _readouts(symbol) -> list[sch.SchematicText]:
    from kisim.kicad import symbols

    found = []
    for child in symbol.definition.proto.items:
        if child.item.type_url.endswith(".SchematicText"):
            text = sch.SchematicText()
            child.item.Unpack(text)
            if symbols._is_readout(child):
                found.append(text)
    return found


def test_readouts_show_update_and_go_away(kicad):
    from kisim.kicad.symbols import _apply, _matrix

    schematic = kicad.get_schematic()

    def symbol(reference):
        return next(s for s in schematic.get_symbols() if s.reference == reference)

    stock = {ref: symbol(ref).definition.proto for ref in ("R1", "D1")}
    r1, d1 = symbol("R1").id.value, symbol("D1").id.value
    view = _view(schematic, {"R1": "i", "D1": "vi"})
    view.start({r1: {"v": 3.0, "i": 9.03e-3}, d1: {"v": 2.0, "i": 9.03e-3, "glow": 0.9}})

    [text] = _readouts(symbol("R1"))
    assert text.text.text == "9.03 mA"
    assert [t.text.text for t in _readouts(symbol("D1"))] == ["2.00 V  9.03 mA"]

    # R1 keeps its own drawing; only the readout is added
    def drawing(definition):
        return [c for c in definition.items if not c.item.type_url.endswith(".SchematicText")]

    assert drawing(symbol("R1").definition.proto) == drawing(stock["R1"])

    # R1 lies across the screen, so the readout goes below it, clear of its pins
    position = (text.text.position.x_nm, text.text.position.y_nm)
    x, y = _apply(_matrix(symbol("R1").proto.transform), position)
    assert y > 2_000_000 and abs(x) < 1_000_000

    view.show(r1, {"v": 1.0, "i": 3.05e-3})
    assert [t.text.text for t in _readouts(symbol("R1"))] == ["3.05 mA"]  # replaced, not added

    view.stop()
    assert {ref: symbol(ref).definition.proto for ref in stock} == stock
    assert not schematic.is_document_modified()


def test_an_adjustable_source_gets_buttons_that_show_its_setting_and_go_away(kicad):
    from kisim.kicad import symbols

    schematic = kicad.get_schematic()

    def v1():
        return next(s for s in schematic.get_symbols() if s.reference == "V1")

    stock = v1().proto
    view = _view(schematic)
    uuid = v1().id.value
    view.start({uuid: {"v": 5.0, "i": 9e-3, "input": 5.0}})

    def controls():
        return {
            view._parse(f.name)[1]: f.text.text
            for f in v1().proto.user_fields
            if symbols.is_control(f.name)
        }

    assert controls() == {"minus": "\u2212", "setting": "5", "unit": "V", "plus": "+"}
    marked = [
        c for c in v1().definition.proto.items
        if symbols._is_control(c)
    ]  # fmt: skip
    assert len(marked) == 2  # a box around each button
    plus = symbols.control_name(uuid, "plus")
    assert view.control(plus) == (uuid, 1, 0)
    assert view.control(symbols.control_name(uuid, "minus")) == (uuid, -1, 0)
    title = next(f.name for f in v1().proto.user_fields if f.name.startswith("KiSim: "))
    assert title == "KiSim: V1 voltage, 0 to 20 V"  # as KiCad's editor shows it
    assert view.control(title) == (uuid, 0, 0)
    assert view.control("Reference") is None and view.control(None) is None

    view.show(uuid, {"v": 5.5, "i": 9e-3, "input": 5.5})
    assert controls()["setting"] == "5.5"

    view.stop()
    assert controls() == {}
    assert v1().proto == stock
    assert not schematic.is_document_modified()


def test_stop_cleans_up_even_when_its_commit_was_lost(kicad):
    """If KiSim's commit is lost, its later changes land in the document; Stop must still take
    its buttons and drawings out."""
    from kisim.kicad import symbols

    schematic = kicad.get_schematic()

    def v1():
        return next(s for s in schematic.get_symbols() if s.reference == "V1")

    stock = v1().proto
    drawing = v1().definition.proto
    view = _view(schematic)
    uuid = v1().id.value
    view.start({uuid: {"v": 5.0, "i": 9e-3, "input": 5.0}})
    schematic.drop_commit(view._commit)
    view.show(uuid, {"v": 6.0, "i": 9e-3, "input": 6.0})  # now an ordinary edit
    assert any(symbols.parse_control(f.name) for f in v1().proto.user_fields)

    view.stop()
    assert not any(symbols.parse_control(f.name) for f in v1().proto.user_fields)
    assert v1().definition.proto == drawing  # KiSim's drawing taken out too
    assert v1().proto.user_fields == stock.user_fields


@pytest.mark.parametrize("name", ["led_button", "06_display_test"])
def test_a_sheet_saved_during_a_run_opens_again_and_can_be_cleaned(tmp_path, name):
    """KiSim cleans such a file moments later, but KiCad or KiSim may crash before that. It has
    buttons and readouts, and in the example also the displays' pictures."""
    from kisim.kicad import symbols

    source = FIXTURE if name == FIXTURE.stem else EXAMPLES / name / f"{name}.kicad_sch"
    sheet = Path(shutil.copy(source, tmp_path))

    def drawings(schematic):
        """What each symbol is made of. KiCad gives the items other IDs each time it loads them."""
        return {
            s.reference: Counter(item.item.type_url for item in s.definition.proto.items)
            for s in schematic.get_symbols()
        }

    def buttons(schematic):
        fields = [field.name for s in schematic.get_symbols() for field in s.user_fields]
        return [name for name in fields if symbols.is_control(name)]

    with open_kicad(sheet) as kicad:
        schematic = kicad.get_schematic()
        stock = drawings(schematic)
        components = model.build(link.read(schematic).parts).components
        view = View(schematic, [replace(c, probe="vi") for c in components])
        view.start({c.uuid: {"v": 5.0, "i": 9e-3} for c in components})
        schematic.save()
    with open_kicad(sheet) as kicad:
        schematic = kicad.get_schematic()
        assert buttons(schematic) and drawings(schematic) != stock
        remove_leftover_controls(schematic)
        assert not buttons(schematic) and drawings(schematic) == stock


def test_start_has_kicad_index_the_buttons_and_leaves_no_second_commit(kicad, monkeypatch):
    """Headless KiCad takes no clicks, so this checks how the buttons get indexed: by a second
    client's commit on their symbols, made after the buttons are there and dropped at once."""
    from kisim.kicad import symbols

    schematic = kicad.get_schematic()
    before = schematic.get_as_string()
    calls = []
    for name in ("begin_commit", "update_items", "drop_commit"):

        def record(*args, name=name, real=getattr(schematic, name)):
            calls.append((name, schematic.client._client_name.endswith("-second")))
            return real(*args)

        monkeypatch.setattr(schematic, name, record)
    view = _view(schematic)
    view.start()
    assert calls[-3:] == [("begin_commit", True), ("update_items", True), ("drop_commit", True)]
    assert ("update_items", False) in calls[:-3]
    assert not schematic.client._client_name.endswith("-second")
    v1 = next(s for s in schematic.get_symbols() if s.reference == "V1")
    assert sum(symbols.is_control(f.name) for f in v1.proto.user_fields) == 4
    assert not schematic.is_document_modified()
    view.stop()
    assert schematic.get_as_string() == before
    assert not schematic.is_document_modified()


def test_a_new_run_cleans_up_both_commits_of_a_crashed_one(kicad):
    schematic = kicad.get_schematic()
    before = schematic.get_as_string()
    crashed = _view(schematic)
    crashed.start()
    with link.second_client(schematic):  # it died between opening the second and dropping it
        schematic.begin_commit()
        schematic.update_items(crashed._fetch(crashed._drawn))

    view = _view(schematic)
    view.start()
    view.stop()
    assert schematic.get_as_string() == before
    assert not schematic.is_document_modified()


def test_a_shielded_button_shows_but_is_not_indexed(kicad, monkeypatch):
    """What KiCad indexes, and so what clicks reach, is the state it restores when the second
    commit is dropped: without the buttons for shield(), with them again for unshield()."""
    from kisim.kicad import symbols

    schematic = kicad.get_schematic()
    before = schematic.get_as_string()

    def v1():
        return next(s for s in schematic.get_symbols() if s.reference == "V1")

    def buttons():
        return sum(symbols.is_control(f.name) for f in v1().proto.user_fields)

    def drawn():
        """The texts of the buttons that are only drawn."""
        texts = []
        for child in v1().proto.definition.items:
            if symbols._is(child, "SchematicText") and symbols._is_control(child):
                texts.append(symbols._unpack(child, symbols.sch.SchematicText).text.text)
        return texts

    view = _view(schematic)
    uuid = v1().id.value
    view.start({uuid: {"v": 5.0, "i": 9e-3, "input": 5.0}})
    fields = [(f.name, f.visible) for f in symbols.fields_of(v1().proto)]
    locked = v1().proto.locked
    indexed = []
    real = schematic.drop_commit

    def drop(commit):
        real(commit)
        indexed.append((buttons(), any(f.visible for f in symbols.fields_of(v1().proto))))

    monkeypatch.setattr(schematic, "drop_commit", drop)
    view.shield(uuid)
    assert indexed == [(0, False)]  # nothing there for a click to find
    assert buttons() == 0  # KiCad looks at the fields as they are now, too: see View
    assert v1().proto.locked != locked
    assert sorted(drawn()) == sorted(["−", "5", "V", "+"])  # but still on the screen
    view.show(uuid, {"v": 6.0, "i": 9e-3, "input": 6.0})
    assert "6" in drawn() and buttons() == 0
    view.unshield(uuid)
    assert indexed[1:] == [(4, True)]
    assert drawn() == [] and v1().proto.locked == locked
    assert [(f.name, f.visible) for f in symbols.fields_of(v1().proto)] == fields
    monkeypatch.setattr(schematic, "drop_commit", real)
    view.stop()
    assert schematic.get_as_string() == before
    assert not schematic.is_document_modified()


def test_a_shield_cut_short_puts_the_part_back_before_stopping(kicad, monkeypatch):
    """If KiCad gets busy halfway, the part's own fields must not stay hidden."""
    schematic = kicad.get_schematic()
    before = schematic.get_as_string()
    view = _view(schematic)
    view.start()
    uuid = next(s for s in schematic.get_symbols() if s.reference == "V1").id.value

    def busy(_symbols):
        raise RuntimeError("KiCad is busy")

    monkeypatch.setattr(view, "_index", busy)
    try:
        view.shield(uuid)
    except RuntimeError:
        pass
    assert schematic.get_as_string() != before
    view.stop()
    assert schematic.get_as_string() == before
    assert not schematic.is_document_modified()


def test_a_part_is_locked_for_a_moment_and_keeps_what_the_user_does_to_it(kicad):
    """R1 has no drawing, so only lock() brings it into KiSim's commit. Dropping that must not
    undo the user moving R1 later in the run."""
    from kipy.proto.common.types.base_types_pb2 import LockedState

    schematic = kicad.get_schematic()
    before = schematic.get_as_string()

    def r1():
        return next(s for s in schematic.get_symbols() if s.reference == "R1")

    uuid = r1().id.value
    view = _view(schematic)
    view.start()
    view.lock(uuid)
    assert r1().proto.locked == LockedState.LS_LOCKED
    view.unlock(uuid)
    assert r1().proto.locked != LockedState.LS_LOCKED
    view.lock(uuid)  # and stopped while locked
    view.stop()
    assert schematic.get_as_string() == before
    assert not schematic.is_document_modified()

    view.start()
    view.lock(uuid)
    view.unlock(uuid)
    moved = r1()
    moved.proto.position.x_nm += 2_540_000
    where = moved.proto.position.x_nm
    schematic.update_items([moved])
    view.stop()
    assert r1().proto.position.x_nm == where


def test_a_part_the_user_locked_stays_locked(kicad):
    from kipy.proto.common.types.base_types_pb2 import LockedState

    schematic = kicad.get_schematic()
    r1 = next(s for s in schematic.get_symbols() if s.reference == "R1")
    r1.proto.locked = LockedState.LS_LOCKED
    schematic.update_items([r1])
    view = _view(schematic)
    view.start()
    view.lock(r1.id.value)
    view.unlock(r1.id.value)
    view.stop()
    r1 = next(s for s in schematic.get_symbols() if s.reference == "R1")
    assert r1.proto.locked == LockedState.LS_LOCKED


def test_a_stop_interrupted_by_a_busy_kicad_carries_on(kicad, monkeypatch):
    """Busy right after the commit is dropped: what the user did must still be put back."""
    schematic = kicad.get_schematic()

    def v1():
        return next(s for s in schematic.get_symbols() if s.reference == "V1")

    view = _view(schematic)
    view.start()
    moved = v1()
    moved.proto.position.x_nm += 2_540_000
    where = moved.proto.position.x_nm
    schematic.update_items([moved])
    real, calls = view._fetch, []

    def fetch(uuids):
        calls.append(1)
        if view._commit is None and len(calls) < 4:
            raise RuntimeError("KiCad is busy")
        return real(uuids)

    monkeypatch.setattr(view, "_fetch", fetch)
    for _ in range(4):
        try:
            view.stop()
            break
        except RuntimeError:
            pass
    assert len(calls) >= 4  # it was interrupted
    assert v1().proto.position.x_nm == where
    assert not any("KiSim.Control" in f.name for f in v1().proto.user_fields)
