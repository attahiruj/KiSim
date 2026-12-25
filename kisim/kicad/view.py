"""Show library parts' own drawings and live readouts on the canvas, without leaving a trace.

While a run is active, every simulated symbol whose kind has a drawing (see kisim.library) gets
that drawing in place of its own, such as an LED that glows or a button that shows whether it is
pressed. A display gets a picture of itself beside its symbol, with what is on its screen (see
pictures.py). A part with a readout keeps its drawing and gains the live values beside it. An
adjustable part, such as a source or a potentiometer, gains − and + buttons with its setting
between them, a row of them for each thing a sensor senses: fields of its own, which control() recognises when one is clicked. The user's pins,
fields and value stay untouched, and symbols excluded from simulation are never looked at.

All changes are made inside one commit that is never pushed. Dropping it restores the original
symbols and adds nothing to the undo history. The commit belongs to the client name used in
link.connect(), so a new KiSim can drop one left behind by a crashed KiSim.

KiCad finds what a click hit in an index of the items' outlines, and brings that up to date only
when a commit is pushed or dropped. Buttons added within the open commit would therefore not take
clicks until something else, such as the Properties dialog, updated their symbol. So Start opens
a second commit, as a second client, on the symbols with buttons, and drops it at once: KiCad
puts them back as they were, buttons included, and indexes them. The second commit must always
be dropped before the first, or dropping it would bring the buttons back.

The setting's number is a field too, so a double click opens KiCad's own editor for it. typed()
finds what was typed there.

The same index is how a double click on a button is kept from opening its field's editor: after
a click, shield() has KiCad index the part without its buttons and fields, then puts them back
unindexed. KiCad still finds the part a few pixels outside its body, and then tries its fields as
they are now, so meanwhile the buttons are only drawn, and the part is locked. unshield() makes
them clickable again. A double click
on a part that is clicked, such as a switch, is kept from opening its Properties by lock(), as KiCad selects nothing on a
locked part, though it still selects its fields.

If KiSim's commit is lost, its later changes land in the document as ordinary edits. Stop
therefore does not rely on the commit alone: it puts back each symbol's definition as it was at
Start, and removes KiSim's button fields from every symbol on the sheet, wherever they came from.
"""

from __future__ import annotations

import time

from kipy.common_types import Commit
from kipy.errors import ApiError
from kipy.proto.common import ApiStatusCode
from kipy.proto.common.types import KIID
from kipy.proto.common.types.base_types_pb2 import LockedState
from kipy.schematic import Schematic
from kipy.schematic_types import SchematicSymbol, SchematicSymbolInstance

from kisim.circuit import units
from kisim.circuit.model import Component
from kisim.kicad import link, pictures, symbols

TURNED_EVERY = 1.0  # seconds
AHEAD_FOR = 0.5  # seconds what expect_click() fetched is good for


class View:
    def __init__(self, schematic: Schematic, components: list[Component]):
        """Draws the `components` whose kind has a drawing, and those with a readout."""
        self._schematic = schematic
        self._components = {
            c.uuid: c
            for c in components
            if c.kind.body_mm > 0 or c.probe or c.kind.adjustable or c.kind.pictured
        }
        self._drawn = list(self._components)  # UUIDs of the symbols KiSim draws on
        self._shown: dict[str, dict] = {}  # drawn symbol's UUID to the values on the canvas
        self._typed: dict[tuple[str, int], str] = {}  # see typed()
        # A part's UUID and the row, by the name of its setting's field
        self._titles: dict[str, tuple[str, int]] = {}
        self._originals: dict[str, SchematicSymbol] = {}  # each definition as it was at Start
        # Where each picture is, by its part's UUID, with how the symbol was turned at the time
        self._corners: dict[str, tuple[bytes, tuple[float, float]]] = {}
        self._looked: dict[str, float] = {}  # when, at how it is turned
        self._commit = None
        # The symbols as the user left them, once Stop has dropped the commit and until it is done
        self._edited: dict[str, SchematicSymbolInstance] | None = None
        self._second = None  # the second commit, if KiCad was too busy to drop it at once
        self._touched: list[str] = []  # UUIDs of other symbols changed in the commit, by lock()
        self._locked: set[str] = set()
        self._ahead: dict[str, SchematicSymbolInstance] = {}  # see expect_click()
        self._fetched_at = 0.0  # when those were
        self._bare: list[SchematicSymbolInstance] = []  # as they were, while shield() bares them
        self._shielded: set[str] = set()
        self._values: dict[str, dict] = {}  # last given to show, by UUID

    def start(self, initial: dict[str, dict] | None = None) -> None:
        """Clean up after an earlier run if needed, then swap in KiSim's drawings."""
        drop_leftover_commit(self._schematic)
        self._second = None
        self._ahead, self._bare = {}, []
        self._touched, self._locked, self._shielded, self._values = [], set(), set(), {}
        self._shown, self._typed, self._corners = {}, {}, {}
        initial = initial or {}
        self._commit = self._schematic.begin_commit()
        try:
            changed = []
            for symbol in self._fetch(self._drawn):
                uuid = symbol.id.value
                original = SchematicSymbol()
                original.proto.CopyFrom(symbol.definition.proto)
                self._originals[uuid] = original
                values = initial.get(uuid, {})
                if not self._dress(symbol, values):
                    continue
                changed.append(symbol)
                self._shown[uuid] = self._wanted(uuid, values)
                self._values[uuid] = values
            if changed:
                link.update_items(self._schematic, changed)
            self._make_clickable()
        except Exception:
            self._drop_second()
            self._schematic.drop_commit(self._commit)
            self._commit = None
            self._shown = {}
            raise

    def _make_clickable(self) -> None:
        """Have KiCad index the symbols with buttons, so that the buttons take clicks. See the
        module's docstring."""
        adjustable = [u for u in self._shown if self._components[u].kind.adjustable]
        self._index(self._fetch(adjustable))

    def _index(self, symbols_as_they_are: list[SchematicSymbolInstance]) -> None:
        """Have KiCad index these symbols as they are now, which it does on dropping a commit."""
        if not symbols_as_they_are:
            return
        with link.second_client(self._schematic):
            self._second = self._schematic.begin_commit()
            link.update_items(self._schematic, symbols_as_they_are)
        self._drop_second()

    def expect_click(self) -> None:
        """The mouse button went down: fetch what shield() needs, so that a click on one of
        KiSim's buttons has less to wait for once the mouse button is up."""
        self._ahead = {}
        adjustable = [u for u in self._shown if self._components[u].kind.adjustable]
        found = self._fetch(adjustable) if adjustable and not self._bare else []
        self._fetched_at = time.monotonic()
        self._ahead = {symbol.id.value: symbol for symbol in found}

    def shield(self, uuid: str) -> None:
        """Keep showing the part's buttons, but let no click reach them, until unshield()."""
        if self._commit is None:
            return
        self._finish_shield()
        ahead, self._ahead = self._ahead, {}
        if time.monotonic() - self._fetched_at > AHEAD_FOR:
            ahead = {}  # from an earlier press: the user may have moved the part since
        dressed = [ahead[uuid]] if uuid in ahead else self._fetch([uuid])
        if not dressed or uuid not in self._originals:
            return
        # A second click may be a tenth of a second away, so nothing more comes before the update
        self._shielded.add(uuid)
        for symbol in dressed:
            self._note_typed(symbol)  # its fields are about to go
            self._cover(symbol)
        bare = [SchematicSymbolInstance(proto=symbol.proto) for symbol in dressed]
        for symbol in bare:
            symbol.definition = self._originals[uuid]
            symbols.hide_fields(symbol.proto)  # the outline KiCad indexes spans them
        self._bare = dressed
        link.update_items(self._schematic, bare)  # from here on, a click finds no button
        self._index(bare)
        self._finish_shield()

    def _finish_shield(self) -> None:
        """Put back what shield() took off, if KiCad was too busy to at the time."""
        self._drop_second()
        if self._bare:
            link.update_items(self._schematic, self._bare)
            self._bare = []

    def _cover(self, symbol: SchematicSymbolInstance) -> None:
        """Leave a click nothing to find on a part, but its looks."""
        symbols.draw_controls(symbol.proto)
        if symbol.proto.locked != LockedState.LS_LOCKED:  # else the user's own lock stays
            symbol.proto.locked = LockedState.LS_LOCKED
            self._locked.add(symbol.id.value)

    def unshield(self, uuid: str) -> None:
        self._finish_shield()
        items = self._fetch([uuid])
        if uuid in self._shielded and self._commit is not None:
            self._shielded.discard(uuid)
            try:
                for symbol in items:
                    self._dress(symbol, self._values.get(uuid, {}))
                    if uuid in self._locked:
                        symbol.proto.locked = LockedState.LS_UNLOCKED
                if items:
                    link.update_items(self._schematic, items)
            except Exception:
                self._shielded.add(uuid)  # KiCad was too busy: it is to be tried again
                raise
            self._locked.discard(uuid)
        self._index(items)

    def _drop_second(self) -> None:
        if self._second is None:
            return
        try:
            with link.second_client(self._schematic):
                self._schematic.drop_commit(self._second)
        except ApiError as error:
            if link.is_busy(error):
                raise  # it must go before the first one; try again once KiCad is free
        self._second = None

    def lock(self, uuid: str, symbol: SchematicSymbolInstance | None = None) -> None:
        """Keep clicks from reaching the part itself, until unlock(). Give the `symbol` if KiCad
        has just sent it, as asking for it again takes time that a double click does not leave."""
        if self._commit is None:
            return
        for symbol in self._fetch([uuid]) if symbol is None else [symbol]:
            if symbol.proto.locked == LockedState.LS_LOCKED:
                return  # the user's own lock stays
            if uuid not in self._drawn and uuid not in self._touched:
                self._touched.append(uuid)
            symbol.proto.locked = LockedState.LS_LOCKED
            link.update_items(self._schematic, [symbol])
            self._locked.add(uuid)

    def unlock(self, uuid: str) -> None:
        if uuid not in self._locked:
            return
        for symbol in self._fetch([uuid]):
            symbol.proto.locked = LockedState.LS_UNLOCKED
            link.update_items(self._schematic, [symbol])
        self._locked.discard(uuid)

    def show(self, uuid: str, values: dict) -> None:
        """Show `values`, as read from the engine, on one symbol.

        Does nothing if they are already shown, so it is cheap to call often. If KiCad is
        busy it raises, and the next call tries again.
        """
        if uuid not in self._drawn or self._commit is None:
            return  # without the commit, it would stay on the sheet
        self._finish_shield()
        self._values[uuid] = values
        wanted = self._wanted(uuid, values)
        same = self._shown.get(uuid) == wanted
        if same and not self._may_be_turned(uuid):
            return

        # Fetch the symbol again each time, because the user may have moved or deleted it
        items = self._fetch([uuid])
        if not items:
            return  # deleted during the run; show it again if they undo that
        if same and self._corners[uuid][0] == _turn(items[0]):
            return
        self._note_typed(items[0])
        if any(part == uuid for part, _ in self._typed):
            return  # drawing over it would lose it; the caller takes it first
        if not self._dress(items[0], values):
            return
        link.update_items(self._schematic, items)
        self._shown[uuid] = wanted
        self._ahead.pop(uuid, None)  # that was how it looked before

    def _may_be_turned(self, uuid: str) -> bool:
        """Whether to look, once in a while, if a symbol was turned: its picture turned with it,
        and is to be upright again. KiCad 11 may not repaint a symbol turned during a run at
        KiSim's later changes to it, until the next Start; nothing in its API makes it."""
        now = time.monotonic()
        if uuid not in self._corners or now - self._looked.get(uuid, 0.0) < TURNED_EVERY:
            return False
        self._looked[uuid] = now
        return True

    def typed(self, look: bool = True) -> dict[tuple[str, int], str]:
        """The settings the user has changed in KiCad itself, in its field editor or Properties
        panel, as the text that is there now, by the part's UUID and the row of buttons. Each is
        given once, and the part is then redrawn by the next show(). Without `look`, only those
        already noticed."""
        if look and not self._bare:
            adjustable = [u for u in self._shown if self._components[u].kind.adjustable]
            for symbol in self._fetch(adjustable):
                self._note_typed(symbol)
        found, self._typed = self._typed, {}
        return found

    def _note_typed(self, symbol: SchematicSymbolInstance) -> None:
        uuid = symbol.id.value
        shown = self._shown.get(uuid)
        if not shown or not shown["setting"]:
            return
        texts = {
            found[1:]: field.text.text
            for field in symbol.proto.user_fields
            if (found := self._parse(field.name)) and found[0] == uuid
        }
        typed = {}
        for i, row in enumerate(shown["setting"]):
            number, _, unit = row.setting.partition(" ")
            if texts.get(("setting", i), number) != number:
                typed[uuid, i] = texts["setting", i]
            elif texts.get(("unit", i), unit) != unit:
                typed[uuid, i] = texts["unit", i]  # the wrong text of the two, but clear enough
        if typed:
            self._typed.update(typed)
            shown["setting"] = None  # what is there is not KiSim's, so have it redrawn

    def stop(self) -> None:
        """Restore the schematic, keeping anything the user did to the symbols. If KiCad is busy
        it raises, and calling it again carries on."""
        if self._commit is not None:
            self._drop()
        if self._edited is not None:
            self._restore(self._edited)
            self._edited = None

    def _drop(self) -> None:
        """Drop the commit, having kept what the user did to its symbols, which that undoes."""
        self._finish_shield()
        for uuid in list(self._locked):
            self.unlock(uuid)
        uuids = self._drawn + self._touched
        edited = {symbol.id.value: symbol for symbol in self._fetch(uuids)}
        try:
            self._schematic.drop_commit(self._commit)
        except ApiError as error:
            if link.is_busy(error):
                raise  # try again once KiCad is free
            # It is gone already, so KiSim's changes may now be in the document;
            # what follows takes them out
        self._edited = edited
        self._commit = None
        self._shown = {}
        self._shielded = set()

    def _restore(self, edited: dict[str, SchematicSymbolInstance]) -> None:
        """Put back what the user did to the symbols, and take out anything left of KiSim's."""
        uuids = self._drawn + self._touched
        restored = {symbol.id.value: symbol for symbol in self._fetch(uuids)}
        changed = []
        for uuid, original in restored.items():
            mine = edited.get(uuid)
            if mine is None:
                continue
            definition = self._originals.get(uuid, original.definition)
            symbol = _restored(mine, definition)
            if symbol.proto != original.proto:
                changed.append(symbol)
        deleted = [symbol for uuid, symbol in restored.items() if uuid not in edited]
        if changed:
            link.update_items(self._schematic, changed)
        if deleted:
            link.deselect_inner(self._schematic)
            self._schematic.remove_items(deleted)
        self._originals = {}
        remove_leftover_controls(self._schematic)

    def control(self, name: str | None) -> tuple[str, int, int] | None:
        """For the name of a clicked field, the UUID of the part whose button or setting it is,
        the steps to take: -1 for −, 1 for +, 0 for the setting, and the row it is in, from 0.
        None for any other."""
        found = self._parse(name or "")
        if found is None or found[0] not in self._components:
            return None
        uuid, role, row = found
        return uuid, {"minus": -1, "setting": 0, "unit": 0, "plus": 1}[role], row

    def _parse(self, name: str) -> tuple[str, str, int] | None:
        """The part's UUID, the role and the row of one of KiSim's fields, or None for another's."""
        if name in self._titles:
            uuid, row = self._titles[name]
            return uuid, "setting", row
        return symbols.parse_control(name)

    def _dress(self, symbol: SchematicSymbolInstance, values: dict) -> bool:
        """Give `symbol` its drawing, readout and buttons for `values`. Whether it changed."""
        new = self._drawing(symbol, values)
        component = self._components[symbol.id.value]
        if component.kind.adjustable:
            rows = _settings(component, values)
            for i, row in enumerate(rows):
                self._titles[symbols.TITLE_PREFIX + row.title] = component.uuid, i
            new, fields = symbols.with_controls(symbol, new or symbol.definition.proto, rows)
            symbols.without_controls(symbol.proto)
            for field in fields:
                symbol.proto.user_fields.add().CopyFrom(field)
        if new is None:
            return False
        symbol.definition = SchematicSymbol(proto=new)
        if symbol.id.value in self._shielded:
            self._cover(symbol)
        return True

    def _drawing(self, symbol: SchematicSymbolInstance, values: dict):
        """The definition to show for `symbol`, or None to leave it as it is."""
        component = self._components[symbol.id.value]
        new = symbols.redraw(symbol, component.kind, values, component.params)
        if component.kind.pictured:
            new = self._with_picture(symbol, component)
        if component.probe:
            # Without a drawing of its own, the current one keeps its look; its old readout goes
            text = units.reading(values, component.probe)
            new = symbols.with_readout(symbol, new or symbol.definition.proto, text)
        return new

    def _with_picture(self, symbol: SchematicSymbolInstance, component: Component):
        uuid, plain = component.uuid, self._originals[component.uuid].proto
        picture = component.kind.picture(component.params)
        turned = _turn(symbol)
        if uuid not in self._corners or self._corners[uuid][0] != turned:
            taken = pictures.areas(self._schematic, uuid)
            corner = pictures.place(symbol.proto, plain, picture.width, picture.height, taken)
            self._corners[uuid] = turned, corner
        return pictures.with_picture(symbol.proto, plain, picture, self._corners[uuid][1])

    def _wanted(self, uuid: str, values: dict) -> dict:
        """What the symbol shows. It is redrawn only when this changes."""
        component = self._components[uuid]
        kind, params = component.kind, component.params
        return {
            "look": kind.look(values, params),
            "readout": units.reading(values, component.probe) if component.probe else "",
            "setting": _settings(component, values) if kind.adjustable else None,
        }

    def _fetch(self, uuids) -> list[SchematicSymbolInstance]:
        ids = [KIID(value=uuid) for uuid in uuids]
        if not ids:
            return []
        try:
            return list(self._schematic.get_items_by_id(ids))
        except ApiError as error:
            if error.code == ApiStatusCode.AS_BAD_REQUEST:  # none of them exist any more
                return []
            raise


def _turn(symbol: SchematicSymbolInstance) -> bytes:
    return symbol.proto.transform.SerializeToString()


def _settings(component: Component, values: dict) -> list[symbols.Row]:
    """What an adjustable part is set to, a row for each of its settings."""
    kind, params, rows = component.kind, component.params, []
    for state in kind.rows(values.get("input", kind.initial_input(params)), params):
        quantity, value = kind.quantity(state, params), kind.value(state, params)
        room = max(len(quantity.text(v)) for v in (quantity.low, quantity.high, quantity.default))
        title = f"{component.reference} {quantity.name}, {quantity.limits()}"
        rows.append(symbols.Row(quantity.text(value), room, quantity.ends(value), title))
    return rows


def remove_leftover_controls(schematic: Schematic) -> int:
    """Remove KiSim's buttons and readouts from every symbol on the sheet: the button fields,
    and the boxes and readout text drawn on its definition, such as ones a Properties dialog
    or a lost commit left behind. Gives how many symbols it cleaned."""
    dirty = []
    for symbol in schematic.get_symbols():
        fields = any(symbols.is_control(field.name) for field in symbol.proto.user_fields)
        drawn = symbols.without_kisim_marks(symbol.definition.proto)
        if not fields and drawn is None:
            continue
        symbols.without_controls(symbol.proto)
        if drawn is not None:
            symbol.definition = SchematicSymbol(proto=drawn)
        dirty.append(symbol)
    if dirty:
        link.update_items(schematic, dirty)
    return len(dirty)


def drop_leftover_commit(schematic: Schematic) -> None:
    """Drop the commits of a KiSim that crashed, if there are any: the second one first."""
    with link.second_client(schematic):
        _drop_if_any(schematic)
    _drop_if_any(schematic)


def _drop_if_any(schematic: Schematic) -> None:
    try:
        schematic.drop_commit(Commit(KIID()))
    except ApiError as error:
        if "commit in progress" not in error.raw_message:
            raise


def _restored(mine: SchematicSymbolInstance, original: SchematicSymbol) -> SchematicSymbolInstance:
    """`mine`, with the original definition back but keeping what the user changed about it."""
    result = SchematicSymbolInstance(proto=mine.proto)
    symbols.without_controls(result.proto)
    result.definition = original
    return result
