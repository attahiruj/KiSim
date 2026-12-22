"""A headless KiCad 11 for tests. Set KICAD_CLI if KiCad 11's kicad-cli is not the one on PATH.

Tests that need it carry `pytestmark = needs_kicad`, and are skipped without KiCad 11.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from kipy.kicad import KiCad

FIXTURE = Path(__file__).parent / "fixtures" / "led_button.kicad_sch"
KICAD_CLI = os.environ.get("KICAD_CLI") or shutil.which("kicad-cli")


def _is_kicad_11() -> bool:
    if not KICAD_CLI:
        return False
    result = subprocess.run([KICAD_CLI, "version"], capture_output=True, text=True, check=False)
    return result.stdout.startswith("11.")


needs_kicad = pytest.mark.skipif(not _is_kicad_11(), reason="needs KiCad 11's kicad-cli")


def open_kicad(path: Path) -> KiCad:
    """A headless KiCad serving the schematic at `path`. Use it in a with statement."""
    return KiCad(headless=True, kicad_cli_path=KICAD_CLI, file_path=str(path), timeout_ms=60000)
