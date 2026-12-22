"""Fixtures shared by all tests. Helpers live in the support package."""

import shutil
from pathlib import Path

import pytest
from support.kicad import FIXTURE, open_kicad


@pytest.fixture
def schematic_path(tmp_path):
    """A copy of the LED and push button schematic, free to change."""
    return Path(shutil.copy(FIXTURE, tmp_path))


@pytest.fixture
def kicad(schematic_path):
    """A headless KiCad serving `schematic_path`."""
    with open_kicad(schematic_path) as kicad:
        yield kicad
