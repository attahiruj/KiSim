"""What each KiCad toolbar action does. The scripts in the top-level actions folder call these.

Each returns an exit code. KiCad shows a plugin's stderr but not its stdout, so messages go to
stderr.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from kipy.errors import ApiError, ConnectionError

from kisim.circuit.model import ModelError
from kisim.engine import EngineError
from kisim.kicad import libraries, link
from kisim.session import state


def start() -> int:
    """Simulate the open schematic until stopped."""
    from kisim.session.app import App  # needs Tk and ngspice, which the other actions do not

    try:
        _load_models()
        with link.connect() as kicad:
            _add_library(kicad)
            App(kicad.get_schematic()).run()
    except (ModelError, EngineError) as error:
        print(f"KiSim cannot simulate this schematic:\n{error}", file=sys.stderr)
        return 1
    except (ApiError, ConnectionError) as error:
        print(f"KiSim lost contact with KiCad: {error}", file=sys.stderr)
        return 1
    return 0


def stop() -> int:
    """Ask the running simulation to stop and restore the schematic."""
    path = _state_path()
    if path is None:
        return 1
    state.request_stop(path)
    return 0


def toggle() -> int:
    """Start the simulation, or stop it if it is already running.

    KiCad cannot grey out or relabel a plugin button, so one button does both.
    """
    path = _state_path()
    if path is None:
        return 1
    if state.is_active(path):
        state.request_stop(path)
        return 0
    return start()


def choose_program() -> int:
    """Pick the program file of the selected microcontroller, and keep it in the schematic."""
    from kisim.session import choose  # needs Tk

    try:
        _load_models()
        with link.connect() as kicad:
            schematic = kicad.get_schematic()
            if state.is_active(link.schematic_path(schematic).with_suffix(".kisim.json")):
                print(
                    "KiSim is running: click the microcontroller, then Load program\u2026",
                    file=sys.stderr,
                )
                return 1
            choose.with_dialogs(schematic)
    except (ApiError, ConnectionError) as error:
        print(f"KiSim could not reach KiCad: {error}", file=sys.stderr)
        return 1
    return 0


def list_parts() -> int:
    """Print the KiSim parts, their fields and nets. Read-only."""
    try:
        with link.connect() as kicad:
            _add_library(kicad)
            text = parts_report(link.read(kicad.get_schematic()))
    except (ApiError, ConnectionError) as error:
        print(f"Could not read a schematic from KiCad: {error}", file=sys.stderr)
        print("Is a schematic open, and the API enabled in Preferences > Plugins?", file=sys.stderr)
        return 1
    # KiCad only shows a plugin's stderr, so use that when started from the toolbar
    print(text, file=sys.stderr if "KICAD_API_TOKEN" in os.environ else sys.stdout)
    return 0


def parts_report(snapshot: link.Snapshot) -> str:
    lines = ["Parts:"]
    for part in snapshot.parts:
        lines.append(f"  {part.reference}  value={part.value!r}  uuid={part.uuid}")
        for name, value in part.fields.items():
            lines.append(f"      {name} = {value}")
        for pin in part.pins:
            label = f"{pin.number} ({pin.name})" if pin.name else pin.number
            lines.append(f"      pin {label} -> {pin.net or 'NOT CONNECTED'}")
    return "\n".join(lines)


def _load_models() -> None:
    """Add the user's own parts to KiSim's library, saying which files could not be used."""
    from kisim.library import user
    from kisim.ui.panel import settings_path

    for message in user.load(settings_path().with_name("models")):
        print(f"KiSim: {message}", file=sys.stderr)


def _add_library(kicad) -> None:
    """Make KiSim's symbol library, with the oscilloscope, available in KiCad."""
    if libraries.ensure(kicad):
        print(
            "KiSim set up its symbol library, with the oscilloscope, in KiCad's global symbol "
            "libraries. If it is not in the symbol chooser yet, restart KiCad.",
            file=sys.stderr,
        )


def _state_path() -> Path | None:
    """The open schematic's state file, or None after saying why KiCad could not be reached."""
    try:
        with link.connect() as kicad:
            return link.schematic_path(kicad.get_schematic()).with_suffix(".kisim.json")
    except (ApiError, ConnectionError) as error:
        print(f"KiSim could not reach KiCad: {error}", file=sys.stderr)
        return None
