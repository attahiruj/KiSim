"""Reads a real schematic through a headless KiCad 11."""

from support.kicad import needs_kicad, open_kicad

from kisim.kicad import link

pytestmark = needs_kicad


def test_reads_fields_and_nets(schematic_path):
    with open_kicad(schematic_path) as kicad:
        snapshot = link.read(kicad.get_schematic())

    parts = {part.reference: part for part in snapshot.parts if part.fields}
    assert {ref: part.fields for ref, part in parts.items()} == {
        "V1": {"KiSim.Role": "vsource", "KiSim.V": "5", "KiSim.Version": "1"},
        "R1": {"KiSim.Role": "resistor"},
        "D1": {"KiSim.Role": "led", "KiSim.Vf": "2.0", "KiSim.Color": "red"},
        "SW1": {"KiSim.Role": "button", "KiSim.Mode": "toggle"},
    }
    assert parts["R1"].value == "330"

    # V1 + > R1 > D1 anode, D1 cathode > SW1 > GND
    nets = {ref: {pin.number: pin.net for pin in part.pins} for ref, part in parts.items()}
    assert nets["V1"]["1"] in nets["R1"].values()
    assert nets["D1"]["2"] in nets["R1"].values()
    assert nets["D1"]["1"] in nets["SW1"].values()
    assert "GND" in nets["SW1"].values()
    assert nets["V1"]["2"] == "GND"
    assert None not in {net for pins in nets.values() for net in pins.values()}


def test_fields_and_values_survive_save_and_reload(schematic_path):
    with open_kicad(schematic_path) as kicad:
        schematic = kicad.get_schematic()
        before = {part.reference: part for part in link.read(schematic).parts}
        led = next(symbol for symbol in schematic.get_symbols() if symbol.reference == "D1")
        led.value = "LED-red"
        led.attributes.exclude_from_simulation = True
        schematic.update_items(led)
        schematic.save()

    with open_kicad(schematic_path) as kicad:
        after = {part.reference: part for part in link.read(kicad.get_schematic()).parts}

    for reference, part in before.items():
        if reference == "D1":
            assert after[reference].value == "LED-red"
            assert after[reference].excluded
            assert after[reference].fields == part.fields
            assert after[reference].pins == part.pins
        else:
            assert after[reference] == part


def test_a_field_selected_on_its_own_is_named():
    from kipy.schematic_types import SchematicField

    from kisim.kicad import link

    field = SchematicField()
    field.proto.name = "KiSim.Control.plus:uuid-V1"

    class Schematic:
        def __init__(self, selection):
            self.selection = selection

        def get_selection(self):
            return self.selection

    assert link.name_of(link.selection(Schematic([field]))) == "KiSim.Control.plus:uuid-V1"
    assert link.name_of(link.selection(Schematic([]))) is None
    assert link.name_of(link.selection(Schematic([field, field]))) is None


def test_no_field_or_pin_is_selected_while_symbols_are_updated():
    """KiCad crashes otherwise: it keeps the old field in its selection."""
    from kipy.errors import ApiError
    from kipy.proto.common import ApiStatusCode
    from kipy.schematic_types import SchematicField, SchematicPin, SchematicSymbolInstance

    from kisim.kicad import link

    class Schematic:
        def __init__(self, selection):
            self.selection, self.calls = selection, []

        def get_selection(self):
            if self.selection is None:
                raise ApiError("no handler", code=ApiStatusCode.AS_UNIMPLEMENTED)
            return self.selection

        def clear_selection(self):
            self.calls.append("clear")

        def update_items(self, items):
            self.calls.append("update")

    def calls(selection):
        schematic = Schematic(selection)
        link.update_items(schematic, [])
        return schematic.calls

    assert calls([SchematicField()]) == ["clear", "update"]
    assert calls([SchematicSymbolInstance(), SchematicPin()]) == ["clear", "update"]
    assert calls([SchematicSymbolInstance()]) == ["update"]  # the user's selection stays
    assert calls([]) == ["update"]
    assert calls(None) == ["update"]  # KiCad without a window


def test_symbols_are_only_updated_through_link():
    from pathlib import Path

    import kisim

    for file in Path(kisim.__file__).parent.rglob("*.py"):
        text = file.read_text(encoding="utf-8")
        found = text.count(".update_items(") - text.count("link.update_items(")
        assert found == (1 if file.name == "link.py" else 0), file
