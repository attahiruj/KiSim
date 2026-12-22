"""A schematic with KiSim's oscilloscope runs over time, through a headless KiCad 11."""

import re
import time
import uuid
from pathlib import Path

from support.kicad import FIXTURE, needs_kicad, open_kicad

from kisim.engine.transient import TransientEngine
from kisim.kicad import link
from kisim.session.app import App

pytestmark = needs_kicad

LIBRARY = Path(__file__).parents[2] / "resources" / "symbols" / "KiSim.kicad_sym"


def _with_scope(text: str) -> str:
    """The fixture with KiSim:Oscilloscope SC1, its input A on R1's left end (the VIN net),
    placed as KiCad places it: with the library symbol's fields copied."""
    library = LIBRARY.read_text()
    start = library.index('\t(symbol "Oscilloscope"')
    definition = library[start : library.rindex("\n)")]
    definition = definition.replace('(symbol "Oscilloscope"', '(symbol "KiSim:Oscilloscope"', 1)
    definition = "\n".join("\t" + line if line else line for line in definition.splitlines())
    text = text.replace("\t(lib_symbols\n", "\t(lib_symbols\n" + definition + "\n", 1)

    root = re.search(r'\(path "(/[0-9a-f-]+)"', text).group(1)
    pins = "".join(
        f'\t\t(pin "{n}"\n\t\t\t(uuid "{uuid.uuid4()}")\n\t\t)\n' for n in ("1", "2", "3", "4")
    )
    # Input A is 12.7 mm left of and 3.81 mm above the symbol's origin
    instance = f"""\t(symbol
\t\t(lib_id "KiSim:Oscilloscope")
\t\t(at 85.09 54.61 0)
\t\t(unit 1)
\t\t(body_style 1)
\t\t(exclude_from_sim no)
\t\t(in_bom no)
\t\t(on_board no)
\t\t(in_pos_files no)
\t\t(dnp no)
\t\t(uuid "{uuid.uuid4()}")
\t\t(property "Reference" "SC1"
\t\t\t(at 74.93 45.72 0)
\t\t\t(effects
\t\t\t\t(font
\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t)
\t\t\t)
\t\t)
\t\t(property "Value" "Oscilloscope"
\t\t\t(at 74.93 63.5 0)
\t\t\t(effects
\t\t\t\t(font
\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t)
\t\t\t)
\t\t)
\t\t(property "KiSim.Role" "scope"
\t\t\t(at 85.09 54.61 0)
\t\t\t(hide yes)
\t\t\t(effects
\t\t\t\t(font
\t\t\t\t\t(size 1.27 1.27)
\t\t\t\t)
\t\t\t)
\t\t)
{pins}\t\t(instances
\t\t\t(project "fixture"
\t\t\t\t(path "{root}"
\t\t\t\t\t(reference "SC1")
\t\t\t\t\t(unit 1)
\t\t\t\t)
\t\t\t)
\t\t)
\t)
"""
    return text.replace("\t(sheet_instances\n", instance + "\t(sheet_instances\n", 1)


def test_a_scope_makes_the_run_timed_and_records_its_net(tmp_path):
    path = tmp_path / FIXTURE.name
    path.write_text(_with_scope(FIXTURE.read_text()))
    with open_kicad(path) as kicad:
        schematic = kicad.get_schematic()
        sc1 = next(p for p in link.read(schematic).parts if p.reference == "SC1")
        assert sc1.symbol == "KiSim:Oscilloscope"
        assert sc1.fields["KiSim.Role"] == "scope"  # the library symbol carries it
        assert {p.name: p.net for p in sc1.pins}["A"] is not None

        app = App(schematic)
        engine = app._engine
        assert isinstance(engine, TransientEngine)
        assert engine.capture.nets == [sc1.pins[0].net]
        engine.start()
        try:
            time.sleep(0.3)
            app._solve()
            record = engine.capture.record()
            assert len(record.times) > 10
            # The 5 V source drives VIN, so the scope sees 5 V
            assert {round(v, 3) for v in record.values[sc1.pins[0].net]} == {5.0}
        finally:
            engine.stop()
