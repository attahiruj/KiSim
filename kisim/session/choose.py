"""Choose a microcontroller's program between runs: a file dialog that fills in its
KiSim.Firmware field. KiCad's own Properties dialog can only offer that field as text."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from kisim import library
from kisim.circuit.errors import ModelError
from kisim.circuit.schematic import Part
from kisim.kicad import link
from kisim.mcu import firmware
from kisim.mcu.firmware import FirmwareError
from kisim.session.programs import FIELD, Programs

NONE = "There is no microcontroller on this sheet that KiSim can run."
SELECT = "Select the microcontroller to choose a program for ({}), then click this button again."


def microcontrollers(parts: list[Part]) -> dict[str, Part]:
    """The parts that run a program, by UUID, with the fields that Start would give them."""
    found = {}
    for part in parts:
        symbol = library.stock_symbol(part.symbol)
        kind = library.kind(part.fields.get("KiSim.Role", "")) or library.by_symbol(symbol)
        if kind is not None and kind.programmable and not part.excluded:
            stock = kind.stock_fields(part.value, part.sim_params, symbol) or {}
            found[part.uuid] = replace(part, fields={**stock, **part.fields})
    return found


def check(part: Part, path: Path) -> None:
    """Raise FirmwareError if the part cannot run the program in `path`."""
    try:
        params = library.kind(part.fields["KiSim.Role"]).params(part)
    except ModelError:  # wired wrongly, say, which Start will explain
        firmware.read(path)
    else:
        params["program"].load(path)


def choose(
    schematic, ask: Callable[[Part, Path | None, Path], Path | None], say: Callable[[str], None]
) -> bool:
    """Let the user pick a file for the selected microcontroller, or for the only one there is.
    `ask(part, path now, folder)` gives the file or None, and `say` shows a message. Returns
    whether the field was set."""
    parts = microcontrollers(link.read(schematic).parts)
    if not parts:
        say(NONE)
        return False
    chosen = [i.id.value for i in schematic.get_selection() if hasattr(i, "id")]
    wanted = [parts[uuid] for uuid in chosen if uuid in parts] or list(parts.values())
    if len(wanted) > 1:
        say(SELECT.format(", ".join(sorted(p.reference for p in wanted))))
        return False
    part = wanted[0]
    folder = link.schematic_path(schematic).parent
    files = Programs([], folder)
    now = files.find(part.fields[FIELD]) if part.fields.get(FIELD) else None
    while (path := ask(part, now, folder)) is not None:
        try:
            check(part, path)
        except FirmwareError as error:
            say(f"{part.reference} cannot run {path.name}: {error}.")
            now = path
            continue
        link.set_fields(schematic, {part.uuid: {FIELD: files.write(path)}}, "KiSim: choose program")
        return True
    return False


def with_dialogs(schematic) -> bool:
    """choose(), asking with windows."""
    import tkinter as tk
    from tkinter import messagebox

    from kisim.ui.mcu import ask_program

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        return choose(
            schematic,
            lambda part, now, folder: ask_program(root, part.reference, now, folder),
            lambda text: messagebox.showinfo("KiSim", text, parent=root),
        )
    finally:
        root.destroy()
