"""Compiles Arduino sketches with the user's own arduino-cli, which also comes inside the Arduino
IDE 2. It runs beside KiSim: start a Build, and poll() it.

It compiles a copy with only the sketch's sources, never the folder itself: arduino-cli obeys a
sketch.yaml there even when told the board, and that could have it download a platform with build
steps of its own. Starting someone's schematic must not run those.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from kisim.mcu.firmware import FirmwareError

SUFFIX = ".ino"
# What arduino-cli itself takes from a sketch's folder, and from src in it
SOURCES = {".ino", ".pde", ".h", ".hh", ".hpp", ".tpp", ".ipp", ".c", ".cc", ".cpp", ".cxx", ".s"}
CLI_VARIABLE = "KISIM_ARDUINO_CLI"
IDE = "resources/app/lib/backend/resources"  # where the Arduino IDE 2 keeps it
MISSING = (
    "compiling a sketch needs the Arduino IDE 2 or arduino-cli, and KiSim found neither."
    " Install one, or load the .hex file that Sketch > Export Compiled Binary makes"
)
# A compiler's or linker's complaint
ERROR = re.compile(r"^(?:.*[/\\])?([^/\\:]+):(\d+):(?:\d+:)? (?:fatal )?error: (.*)$", re.MULTILINE)


def find_cli() -> Path | None:
    name = "arduino-cli.exe" if sys.platform == "win32" else "arduino-cli"
    if chosen := os.environ.get(CLI_VARIABLE):
        return Path(chosen) if Path(chosen).is_file() else None
    if found := shutil.which(name):
        return Path(found)
    # Programs started from a desktop, as KiCad is, may not have the user's own PATH
    home = Path.home()
    places = [home / ".local/bin", home / "bin", Path("/usr/local/bin"), Path("/opt/homebrew/bin")]
    if sys.platform == "win32":
        for variable in ("LOCALAPPDATA", "PROGRAMFILES"):
            root = Path(os.environ.get(variable, "C:/"))
            places += [root / "Programs/Arduino IDE" / IDE, root / "Arduino IDE" / IDE]
    elif sys.platform == "darwin":
        apps = "Arduino IDE.app/Contents/Resources" + IDE.removeprefix("resources")
        places += [Path("/Applications") / apps, home / "Applications" / apps]
    else:
        for root in (
            Path("/opt"),
            Path("/usr/lib"),
            Path("/usr/share"),
            home,
            home / "Applications",
        ):
            places += [found / IDE for found in sorted(root.glob("[Aa]rduino-ide*"))]
    return next((place / name for place in places if (place / name).is_file()), None)


def _sources(folder: Path) -> list[Path]:
    files = [*folder.iterdir(), *(folder / "src").rglob("*")]
    return [f for f in files if f.suffix.lower() in SOURCES and f.is_file()]


def stamp(path: Path) -> tuple[int, int] | None:
    """Changes whenever a source file of the sketch does. None if it is not there."""
    if not path.is_file():
        return None
    found = []
    with contextlib.suppress(OSError):  # an editor may just be replacing them
        for file in _sources(path.parent):
            stat = file.stat()
            found.append((str(file), stat.st_mtime_ns, stat.st_size))
    if not found:
        return None
    return max(time for _, time, _ in found), hash(tuple(sorted(found)))


class Build:
    def __init__(self, path: Path, board: str, properties: dict[str, str] | None = None):
        """Start compiling a sketch for `board`, as arduino-cli names it, such as
        "arduino:avr:uno". Raises FirmwareError if that cannot even begin."""
        cli = find_cli()
        if cli is None:
            raise FirmwareError(MISSING)
        if not path.is_file():
            raise FirmwareError("the file is not there")
        if path.stem != path.parent.name:
            raise FirmwareError(
                f"a sketch must be in a folder with its name: {path.stem}/{path.name}"
            )
        self._path, self._board = path, board
        self._folder = tempfile.TemporaryDirectory(prefix="kisim-")
        self._out = Path(self._folder.name) / "out"
        self._log = Path(self._folder.name) / "log.txt"
        try:
            copy = self._copy(path.parent.absolute())
        except OSError as error:
            self._folder.cleanup()
            raise FirmwareError(f"cannot read the sketch: {error.strerror}") from None
        command = [str(cli), "compile", "--no-color", "--warnings", "none", "--fqbn", board]
        for name, value in (properties or {}).items():
            command += ["--build-property", f"{name}={value}"]
        command += ["--output-dir", str(self._out), str(copy)]
        hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            with self._log.open("wb") as log:
                self._process = subprocess.Popen(
                    command, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                    creationflags=hidden,
                )  # fmt: skip
        except OSError as error:
            self._folder.cleanup()
            raise FirmwareError(f"cannot run {cli}: {error.strerror}") from None

    def _copy(self, folder: Path) -> Path:
        copy = Path(self._folder.name) / "sketch" / folder.name
        copy.mkdir(parents=True)
        for file in _sources(folder):
            to = copy / file.relative_to(folder)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, to)
        return copy

    def poll(self) -> Path | None:
        """The compiled .hex file once it is there, until close(). Raises FirmwareError if the
        sketch does not compile."""
        code = self._process.poll()
        if code is None:
            return None
        compiled = self._out / f"{self._path.name}.hex"
        if code == 0 and compiled.is_file():
            return compiled
        log = self._log.read_text(errors="replace")
        print(f"KiSim: {self._path.name} does not compile:\n{log}", file=sys.stderr)
        raise FirmwareError(self._complaint(log))

    @property
    def elf(self) -> Path:
        """The same program with its names and lines, until close()."""
        return self._out / f"{self._path.name}.elf"

    def close(self) -> None:
        """Stop it if it still runs, and remove what it made."""
        if self._process.poll() is None:
            self._process.kill()
            self._process.wait()
        with contextlib.suppress(OSError):  # on Windows, while its compiler still has a file open
            self._folder.cleanup()

    def _complaint(self, log: str) -> str:
        if found := ERROR.search(log):
            file, line, what = found.groups()
            return f"{file}, line {line}: {what.strip()}"
        platform = ":".join(self._board.split(":")[:2])
        if "not installed" in log and platform in log:
            return (
                f"the board's compiler is not installed. Install {platform} in the Arduino IDE's"
                f" Boards Manager, or run: arduino-cli core install {platform}"
            )
        lines = [line.strip() for line in log.splitlines() if line.strip()]
        return next((x for x in lines if "error" in x.lower()), lines[-1] if lines else "no reason")
