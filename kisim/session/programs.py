"""The programs of a schematic's microcontrollers during a run: finding their files, reloading
those that change, their windows, and which choices are still to be kept in the schematic."""

from __future__ import annotations

import contextlib
from collections.abc import Iterable
from pathlib import Path

from kisim.circuit import units
from kisim.circuit.model import Component
from kisim.mcu.firmware import FirmwareError
from kisim.ui.mcu import McuWindow

FIELD = "KiSim.Firmware"
PROJECT = "${KIPRJMOD}"  # KiCad's own name for the project's folder
CHECK_EVERY = 0.25  # seconds between looks at the files


class Programs:
    def __init__(self, components: Iterable[Component], folder: Path):
        """`folder` is the project's, which relative paths start from."""
        self._folder = folder
        self._parts = {c.uuid: c for c in components if c.kind.programmable}
        self._kept = {uuid: c.params["firmware"] for uuid, c in self._parts.items()}
        self._chosen = dict(self._kept)
        self._windows: dict[str, McuWindow] = {}
        self._checked = 0.0
        for uuid, component in self._parts.items():
            if self._kept[uuid]:
                self._load_field(component, self.find(self._kept[uuid]))

    def _load_field(self, component: Component, path: Path) -> None:
        program = component.params["program"]
        try:
            program.load(path)
        except FirmwareError as error:
            program.expect(path, str(error))

    def find(self, text: str) -> Path:
        """The file a KiSim.Firmware field means."""
        text = text.replace(PROJECT, str(self._folder))
        path = Path(text)
        with contextlib.suppress(RuntimeError):  # ~ of a user there is not
            path = path.expanduser()
        return self._folder / path

    def write(self, path: Path) -> str:
        """The field for a file: relative within the project, so that it can be moved."""
        path = path.absolute()
        try:
            return path.relative_to(self._folder.absolute()).as_posix()
        except ValueError:
            return str(path)

    def choose(self, uuid: str, path: Path) -> None:
        """Run the program in `path`. Raises FirmwareError, changing nothing, if it cannot be."""
        self._parts[uuid].params["program"].load(path)
        self._chosen[uuid] = self.write(path)

    # --- For the main loop

    def open(self, master) -> None:
        for uuid, component in self._parts.items():
            params = component.params
            self._windows[uuid] = McuWindow(
                master,
                component.reference,
                f"{params['about']}, {units.setting(params['hertz'], 'Hz')}",
                params["program"],
                choose=lambda path, uuid=uuid: self.choose(uuid, path),
                folder=self._folder,
            )
            if not self._chosen[uuid]:
                self.show(uuid)  # nothing to run yet, so ask for it

    def __contains__(self, uuid) -> bool:
        return uuid in self._parts

    def show(self, uuid: str) -> None:
        """Open a microcontroller's window, if that part is one."""
        if uuid in self._windows:
            self._windows[uuid].show()

    def update(self, now: float) -> None:
        if now - self._checked >= CHECK_EVERY:
            self._checked = now
            for component in self._parts.values():
                component.params["program"].refresh(now)
        for window in self._windows.values():
            window.update(now)

    def notice(self) -> str:
        """What the user should know about one of them, or ""."""
        for component in self._parts.values():
            program = component.params["program"]
            if program.error:
                name = program.path.name if program.path else ""
                return f"{component.reference}: cannot use {name}. Click it to see why"
            if program.compiling and program.image is None:
                return f"{component.reference}: compiling {program.path.name}\u2026"
            if program.image is None:
                return f"{component.reference} has no program: click it to choose one"
            if program.state.startswith(("Cannot", "Crashed")):
                return f"{component.reference}: {program.state}"
        return ""

    def to_keep(self) -> dict[str, dict[str, str]]:
        """The fields of programs chosen since they were last kept, by symbol UUID."""
        return {
            uuid: {FIELD: text} for uuid, text in self._chosen.items() if text != self._kept[uuid]
        }

    def kept(self) -> None:
        self._kept = dict(self._chosen)

    def close(self) -> None:
        for component in self._parts.values():
            component.params["program"].close()
        for window in self._windows.values():
            window.close()
        self._windows = {}
