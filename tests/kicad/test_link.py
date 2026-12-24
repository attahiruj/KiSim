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
