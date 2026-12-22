"""Makes KiSim's own symbol library, with the oscilloscope, available in the user's KiCad.

There are two ways KiSim gets installed:

- From a package, through KiCad's Plugin and Content Manager (see tools/package.py). The PCM
  puts the plugin in <3rd party>/plugins/dev_kisim_kisim and the library in
  <3rd party>/symbols/dev_kisim_kisim, and adds the library to the global table itself, as
  `PCM_KiSim`, when KiCad next loads its tables. Unless the user turned that off: then KiSim adds
  it, with the same URI the PCM would use, so the PCM never adds it twice and removes it when
  the package is uninstalled.
- As a folder linked into KiCad's plugin folder. KiCad installs its Python dependencies, but
  nothing adds the library, so KiSim adds a `KiSim` row for resources/symbols/KiSim.kicad_sym.

Either way, each action checks KiCad's global symbol library table. A `KiSim` row the user made
is left alone. One KiSim made is pointed at the current library if it moved, and dropped if
another row (such as the PCM's) already serves the same library.
"""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

from kipy.errors import ApiError, ConnectionError
from kipy.kicad import KiCad
from kipy.proto.common.types import LibraryTableScope, LibraryType, PathType

RELOAD_WAIT = 30.0  # seconds KiCad may take to reload its libraries
NICKNAME = "KiSim"
FILE = "KiSim.kicad_sym"
PACKAGE = "dev.kisim.kisim"  # plugin.json's identifier, and the PCM package's
FOLDER = PACKAGE.replace(".", "_")  # the PCM's folder for it
PLUGIN = Path(__file__).resolve().parents[2]
LIBRARY = PLUGIN / "resources" / "symbols" / FILE
MARK = "added by the KiSim plugin"
DESCRIPTION = f"KiSim simulation parts, such as the oscilloscope ({MARK})"

_ROW = re.compile(r'^[ \t]*\(lib \(name "?' + NICKNAME + r'"?\).*\n?', re.MULTILINE)
_URI = re.compile(r'\(uri "((?:[^"\\]|\\.)*)"\)')


def _quote(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def library(plugin: Path = PLUGIN, kicad_major: int = 11) -> tuple[Path, str] | None:
    """KiSim's library file and the URI for it in the table, or None if this copy has none."""
    if plugin.name == FOLDER and plugin.parent.name == "plugins":
        # Installed by the PCM, which keeps libraries apart from plugins
        path = plugin.parent.parent / "symbols" / FOLDER / FILE
        uri = f"${{KICAD{kicad_major}_3RD_PARTY}}/symbols/{FOLDER}/{FILE}"
        return (path, uri) if path.exists() else None
    path = plugin / "resources" / "symbols" / FILE
    # KiCad reads forward slashes on Windows too
    return (path, path.as_posix()) if path.exists() else None


def row(uri: str) -> str:
    """The table row for KiSim's library, as KiCad writes rows: one line each."""
    return (
        f'\t(lib (name "{NICKNAME}") (type "KiCad") (uri {_quote(uri)}) (options "") '
        f"(descr {_quote(DESCRIPTION)}))"
    )


def with_library(table: str, uri: str) -> str | None:
    """The table text with KiSim's library in it, or None if it needs no change."""
    if not table.lstrip().startswith("(sym_lib_table"):
        return None  # not a table this knows how to edit
    quoted = f"(uri {_quote(uri)})"
    ours = _ROW.search(table)
    if ours is not None and MARK not in ours.group(0):
        return None  # the user's own KiSim row
    served = [line for line in table.splitlines() if quoted in line]
    if ours is not None:
        if quoted in ours.group(0):
            return None
        if served:  # another row has it, such as the PCM's: ours is not needed
            return table[: ours.start()] + table[ours.end() :]
        return table[: ours.start()] + row(uri) + "\n" + table[ours.end() :]
    if served:
        return None
    end = table.rstrip().rfind(")")
    if end < 0:
        return None
    return f"{table[:end].rstrip(chr(10))}\n{row(uri)}\n{table[end:]}"


def ensure(kicad: KiCad, plugin: Path = PLUGIN) -> bool:
    """Add, update or drop KiSim's row in KiCad's global symbol library table. True if changed.

    KiCad is asked to reload it; where it cannot, it shows the library after a restart.
    """
    try:
        settings = kicad.get_paths().get(PathType.PATH_USER_SETTINGS)
        major = kicad.get_version().major
    except ApiError:
        return False
    found = library(plugin, major)
    if not settings or found is None:
        return False
    path = Path(settings) / "sym-lib-table"
    try:
        table = path.read_text(encoding="utf-8")
    except OSError:
        return False  # KiCad writes it on its first run; until then, leave it to KiCad
    changed = with_library(table, found[1])
    if changed is None:
        return False
    temporary = path.with_name(path.name + ".kisim")
    try:
        temporary.write_text(changed, encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        return False
    try:
        kicad.reload_library(LibraryType.LT_SYMBOL, LibraryTableScope.LTS_GLOBAL)
    except ApiError:
        pass  # this KiCad cannot reload tables: the library appears after a restart
    except ConnectionError:
        _wait_for(kicad)  # reloading many libraries can outlast kipy's patience
    return True


def _wait_for(kicad: KiCad) -> None:
    """Wait until KiCad answers again, for up to RELOAD_WAIT seconds."""
    deadline = time.monotonic() + RELOAD_WAIT
    while time.monotonic() < deadline:
        try:
            kicad.get_version()
            return
        except (ApiError, ConnectionError):
            time.sleep(0.1)
