"""Connect to KiCad and read the open schematic.

Everything here returns plain data, so the other modules never need KiCad.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from kipy.errors import ApiError
from kipy.kicad import KiCad
from kipy.proto.common import ApiStatusCode
from kipy.proto.common.types import KIID
from kipy.proto.common.types.enums_pb2 import HorizontalAlignment, VerticalAlignment
from kipy.schematic import Schematic
from kipy.schematic_types import SchematicField, SchematicPin, SchematicSymbolInstance

from kisim.circuit.schematic import Part, Pin

FIELD_PREFIX = "KiSim."
FIELD_TEXT_SIZE = 1_270_000  # nanometres, KiCad's default


@dataclass(frozen=True)
class Snapshot:
    parts: list[Part]  # every symbol, including power symbols
    nets: dict[str, str] = field(default_factory=dict)  # net name of each wire and pin, by UUID


def connect(**kwargs) -> KiCad:
    """Connect to KiCad. Keyword arguments go to kipy's KiCad class.

    The client name must stay the same between runs: KiCad ties an open commit to it, which
    is how a new KiSim cleans up after one that crashed. See view.py.
    """
    return KiCad(client_name="kisim", **kwargs)


@contextmanager
def second_client(schematic: Schematic):
    """Within this, `schematic` speaks to KiCad as a second client, over the same connection.
    KiCad keeps an open commit per client name, so this one can have its own."""
    client = schematic.client
    name = client._client_name  # kipy has no public way to change it
    client._client_name = f"{name}-second"
    try:
        yield
    finally:
        client._client_name = name


def read(schematic: Schematic) -> Snapshot:
    """Read symbols and their nets. Changes nothing in KiCad."""
    net_of_item = {
        item.value: net.name
        for net in schematic.get_netlist()
        for sheet in net.sheets
        for item in sheet.items
    }

    parts = []
    for symbol in schematic.get_symbols():
        pins = [
            Pin(pin.number, pin.name, net_of_item.get(pin.id.value))
            for pin in symbol.definition.pins
        ]
        parts.append(
            Part(
                uuid=symbol.id.value,
                reference=symbol.reference,
                value=symbol.value,
                fields={
                    field.name: field.text.value
                    for field in symbol.user_fields
                    if field.name.startswith(FIELD_PREFIX)
                },
                pins=sorted(pins, key=lambda pin: pin.number),
                excluded=symbol.attributes.exclude_from_simulation,
                symbol=_library_symbol(symbol),
                sim_params=next(
                    (f.text.value for f in symbol.user_fields if f.name == "Sim.Params"), ""
                ),
            )
        )

    return Snapshot(sorted(parts, key=lambda part: part.reference), net_of_item)


def add_fields(schematic: Schematic, additions: dict[str, dict[str, str]]) -> None:
    """Add hidden fields to symbols, by UUID, as one change the user can undo."""
    set_fields(schematic, additions, "KiSim: add simulation fields")


def set_fields(schematic: Schematic, values: dict[str, dict[str, str]], message: str) -> None:
    """Set fields of symbols, by UUID, as one change the user can undo, called `message` in
    KiCad's history. Those a symbol lacks are added, hidden."""
    if not values:
        return
    try:
        symbols = schematic.get_items_by_id([KIID(value=uuid) for uuid in values])
    except ApiError as error:
        if error.code == ApiStatusCode.AS_BAD_REQUEST:
            return  # they have all been deleted
        raise
    for symbol in symbols:
        for name, value in values.get(symbol.id.value, {}).items():
            there = [f for f in symbol.proto.user_fields if f.name == name]
            if there:
                there[0].text.text = value
                continue
            field = symbol.proto.user_fields.add()
            field.name = name
            field.text.text = value
            field.text.position.CopyFrom(symbol.proto.position)
            attributes = field.text.attributes
            attributes.horizontal_alignment = HorizontalAlignment.HA_CENTER
            attributes.vertical_alignment = VerticalAlignment.VA_CENTER
            attributes.size.x_nm = attributes.size.y_nm = FIELD_TEXT_SIZE
            attributes.line_spacing = 1
            field.visible = False
    commit = schematic.begin_commit()
    try:
        update_items(schematic, list(symbols))
    except Exception:
        schematic.drop_commit(commit)
        raise
    schematic.push_commit(commit, message)


def _library_symbol(symbol: SchematicSymbolInstance) -> str:
    library_id = symbol.proto.definition.id
    return f"{library_id.library_nickname}:{library_id.entry_name}"


def schematic_path(schematic: Schematic) -> Path:
    """The root .kicad_sch file."""
    project = schematic.document.project
    return Path(project.path) / f"{project.name}.kicad_sch"


def selection(schematic: Schematic):
    """The one item selected, such as a symbol, a wire, or a field on its own, or None.

    KiCad sends no events, so a click shows up as the item alone being selected. To see a
    second click on the same item, clear the selection after handling the first.
    """
    items = schematic.get_selection()
    return items[0] if len(items) == 1 else None


def name_of(item) -> str | None:
    """The UUID of an item, or the name of a field, or None for None."""
    if isinstance(item, SchematicField):
        return item.name  # fields have no UUID; KiSim's buttons are named for their part
    return None if item is None else item.id.value


def update_items(schematic: Schematic, items: list) -> None:
    """Update `items`, symbols, in KiCad. Every change KiSim makes to a symbol goes through here.

    KiCad 11.0.0-rc1 makes a symbol's fields and pins anew when the symbol is updated, but keeps
    the old ones in its selection, and crashes when the mouse next moves over the sheet. So none
    may be selected at that moment. The symbol itself may be.
    """
    deselect_inner(schematic)
    schematic.update_items(items)


def deselect_inner(schematic: Schematic) -> None:
    """Clear the selection if a symbol's field or pin is in it. See update_items()."""
    try:
        selected = schematic.get_selection()
    except ApiError as error:
        if error.code == ApiStatusCode.AS_UNIMPLEMENTED:
            return  # KiCad runs without a window, so nothing can be selected
        raise
    if any(isinstance(item, (SchematicField, SchematicPin)) for item in selected):
        schematic.clear_selection()


def is_busy(error: ApiError) -> bool:
    """Whether KiCad only refused because the user is in the middle of something."""
    return error.code in (ApiStatusCode.AS_BUSY, ApiStatusCode.AS_NOT_READY)
