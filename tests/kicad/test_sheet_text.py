"""The text of the example sheets can be read: beside the parts, upright, and covering nothing."""

import sys
from pathlib import Path

import pytest
from support.kicad import needs_kicad, open_kicad

ROOT = Path(__file__).parents[2]
SHEETS = sorted((ROOT / "examples").glob("*/*.kicad_sch"))

pytestmark = needs_kicad


@pytest.fixture
def sheet_text(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "tools"))
    return __import__("sheet_text")


@pytest.mark.parametrize("path", SHEETS, ids=lambda p: p.stem)
def test_an_examples_text_covers_nothing(path, tmp_path, sheet_text):
    copy = tmp_path / path.name  # KiCad may write beside the file it opens
    copy.write_bytes(path.read_bytes())
    with open_kicad(copy) as kicad:
        assert sheet_text.problems(kicad.get_schematic()) == []


def test_text_on_top_of_a_part_is_found_and_moved(kicad, sheet_text):
    schematic = kicad.get_schematic()
    symbol = next(s for s in schematic.get_symbols() if s.reference == "R1")
    text = symbol.proto.value_field.text
    text.position.x_nm, text.position.y_nm = symbol.position.x, symbol.position.y
    text.attributes.angle.value_degrees += 90
    schematic.update_items([symbol])
    found = "\n".join(sheet_text.problems(schematic))
    assert "is on its side" in found and "covers R1's drawing" in found
    assert "R1" in sheet_text.fix(schematic)
    assert not [what for what in sheet_text.problems(schematic) if what.startswith("R1")]
