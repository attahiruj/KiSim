"""Choosing a microcontroller's program between runs."""

import shutil
from pathlib import Path

import pytest
from support.kicad import needs_kicad, open_kicad

from kisim import library
from kisim.kicad import link
from kisim.session import choose

EXAMPLE = Path(__file__).parents[2] / "examples" / "arduino_nightlight"
pytestmark = needs_kicad


@pytest.fixture
def schematic(tmp_path):
    shutil.copytree(EXAMPLE, tmp_path / "project", ignore=shutil.ignore_patterns("~*", "*.lck"))
    with open_kicad(tmp_path / "project" / f"{EXAMPLE.name}.kicad_sch") as kicad:
        schematic = kicad.get_schematic()
        schematic.get_selection = lambda: []  # there is none in headless mode
        yield schematic


def _firmware(schematic) -> str:
    [part] = choose.microcontrollers(link.read(schematic).parts).values()
    return part.fields["KiSim.Firmware"]


def test_the_file_chosen_goes_into_the_field(schematic, tmp_path):
    before = _firmware(schematic)
    program = tmp_path / "project" / "new.hex"
    program.write_bytes((tmp_path / "project" / before).read_bytes())
    broken = tmp_path / "broken.hex"
    broken.write_text("not a program")
    answers, asked, said = [broken, program], [], []

    def ask(part, now, folder):
        asked.append((part.reference, now, folder))
        return answers.pop(0)

    assert choose.choose(schematic, ask, said.append)
    assert asked[0] == ("U1", tmp_path / "project" / before, tmp_path / "project")
    assert len(asked) == 2 and "U1 cannot run broken.hex" in said[0]  # and it asked again
    assert _firmware(schematic) == "new.hex"  # relative, so the project can be moved


def test_cancelling_changes_nothing(schematic):
    before = schematic.get_as_string()
    assert not choose.choose(schematic, lambda *_: None, pytest.fail)
    assert schematic.get_as_string() == before


def test_it_says_which_to_select_when_there_are_several(monkeypatch, schematic):
    [part] = choose.microcontrollers(link.read(schematic).parts).values()
    assert library.kind(part.fields["KiSim.Role"]).programmable
    said = []
    for found, words in (({}, "no microcontroller"), ({"a": part, "b": part}, "U1, U1")):
        monkeypatch.setattr(choose, "microcontrollers", lambda _parts, found=found: found)
        assert not choose.choose(schematic, pytest.fail, said.append)
        assert words in said[-1]
