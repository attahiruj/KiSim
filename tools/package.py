"""Build KiSim's package for KiCad's Plugin and Content Manager.

    .venv/bin/python tools/package.py [output folder, default dist]

Writes KiSim-<version>-pcm.zip, checks it with kicad-python's own package validator, and prints
what a PCM repository lists for it. Install it in KiCad with Plugin and Content Manager >
Install from File.

The package holds:

- plugins/: the plugin, as KiCad runs it (plugin.json, requirements.txt, actions, kisim and the
  toolbar icons). The PCM puts it in <3rd party>/plugins/dev_kisim_kisim.
  With KiSim's compiled code, if native/build.py has made it: do that first for a release.
- symbols/KiSim.kicad_sym: KiSim's symbol library, with the oscilloscope. The PCM puts it in
  <3rd party>/symbols/dev_kisim_kisim and adds it to the global symbol libraries as PCM_KiSim.
- resources/icon.png: the package's icon in the PCM's list.
- metadata.json: what the PCM shows and checks.
"""

from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kisim import __version__, native
from kisim.kicad import libraries

# Archive path -> file in this folder
PLUGIN_FILES = ("plugin.json", "requirements.txt", "LICENSE")
PLUGIN_FOLDERS = ("actions", "kisim", "resources/icons")
LEFT_OUT = ("package-64.png",)  # the package's icon, which goes in resources/ instead

DESCRIPTION = "Live circuit simulation in the schematic editor, using ngspice"
DESCRIPTION_FULL = """\
Interactive circuit simulator for the KiCad schematic editor, using ngspice.

- Switches, buttons, potentiometers and adjustable sources can be operated during simulation
- Arduino Uno and Nano run your own sketch, with a serial monitor and GDB (Linux x86-64)
- Temperature, humidity, pressure and light sensors to set by hand, and I2C, SPI and 1-Wire buses
- Character LCDs and OLEDs drawn on the sheet as your program writes them
- LEDs, lamps, buzzers and fuses show their state; parts show voltages and currents
- Oscilloscope symbol: up to 8 channels, triggers, cursors, measurements, math, XY, CSV export
- Supports standard KiCad library parts

Requires KiCad 11 with the API enabled (Preferences > Plugins)."""


def metadata(install_size: int) -> dict:
    return {
        "$schema": "https://go.kicad.org/pcm/schemas/v2",
        "name": "KiSim",
        "description": DESCRIPTION,
        "description_full": DESCRIPTION_FULL,
        "identifier": libraries.PACKAGE,
        "type": "plugin",
        "author": {"name": "Attahiru Jibril", "contact": {}},
        "license": "GPL-3.0-or-later",
        "resources": {},
        "tags": ["simulation", "schematic", "oscilloscope", "ngspice", "interactive"],
        "versions": [
            {
                "version": __version__,
                "status": "testing",
                "kicad_version": "11.0",
                "runtime": "ipc",
                "install_size": install_size,
            }
        ],
    }


def contents() -> dict[str, Path]:
    """Each file of the package, by its path in the archive."""
    files = {f"plugins/{name}": ROOT / name for name in PLUGIN_FILES}
    for folder in PLUGIN_FOLDERS:
        for path in sorted((ROOT / folder).rglob("*")):
            if (
                path.is_file()
                and "__pycache__" not in path.parts
                and path.suffix != ".pyc"
                and path.name not in LEFT_OUT
            ):
                files[f"plugins/{path.relative_to(ROOT).as_posix()}"] = path
    files[f"symbols/{libraries.FILE}"] = ROOT / "resources" / "symbols" / libraries.FILE
    files["resources/icon.png"] = ROOT / "resources" / "icons" / "package-64.png"
    return files


def build(output: Path) -> tuple[Path, int]:
    """The package in `output`, and how many bytes it takes once installed."""
    files = contents()
    install_size = sum(path.stat().st_size for path in files.values())
    output.mkdir(parents=True, exist_ok=True)
    archive = output / f"KiSim-{__version__}-pcm.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as package:
        text = json.dumps(metadata(install_size), indent=2) + "\n"
        package.writestr(_entry("metadata.json"), text)
        for name, path in files.items():
            package.writestr(_entry(name), path.read_bytes())
    return archive, install_size


def _entry(name: str) -> zipfile.ZipInfo:
    """An entry with a fixed time, so the same sources make the same archive."""
    entry = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
    entry.compress_type = zipfile.ZIP_DEFLATED
    entry.external_attr = 0o644 << 16
    return entry


def main(argv: list[str]) -> int:
    from kipy.packaging.validate import validate

    if not native.BUNDLED.exists():
        print("Without compiled code: microcontrollers will not run. See native/build.py")
    archive, install_size = build(Path(argv[1]) if len(argv) > 1 else ROOT / "dist")
    report = validate(archive)
    for message in report.messages:
        where = f" ({message.path})" if message.path else ""
        print(f"[{message.level}] {message.message}{where}")
    if not report.ok:
        print(f"{archive} is not a valid package", file=sys.stderr)
        return 1
    data = archive.read_bytes()
    print(f"Built {archive}")
    print(f"  version          {__version__}")
    print(f"  download_sha256  {hashlib.sha256(data).hexdigest()}")
    print(f"  download_size    {len(data)}")
    print(f"  install_size     {install_size}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
