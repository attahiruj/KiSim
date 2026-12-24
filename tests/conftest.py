"""Fixtures shared by all tests. Helpers live in the support package."""

import shutil
from pathlib import Path

import pytest
from support.kicad import FIXTURE, open_kicad


def pytest_configure(config):
    config.addinivalue_line("markers", "chips: runs a circuit with chips in ngspice")


def pytest_collection_modifyitems(items):
    """Run circuits with chips last. ngspice keeps calling KiSim at every step after one, which
    slows the tests that expect real time. A run of KiSim's has one circuit, so never meets it."""
    items.sort(key=lambda item: item.get_closest_marker("chips") is not None)


@pytest.fixture
def schematic_path(tmp_path):
    """A copy of the LED and push button schematic, free to change."""
    return Path(shutil.copy(FIXTURE, tmp_path))


@pytest.fixture
def kicad(schematic_path):
    """A headless KiCad serving `schematic_path`."""
    with open_kicad(schematic_path) as kicad:
        yield kicad
