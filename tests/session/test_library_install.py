"""Installing KiSim: its symbol library in KiCad, and its package for the Plugin and Content
Manager. Through a headless KiCad 11 whose settings are in a temporary folder."""

from support.kicad import FIXTURE, needs_kicad, open_kicad

from kisim.kicad import libraries

pytestmark = needs_kicad


def test_kisim_adds_its_library_to_kicads_global_table(tmp_path, monkeypatch):
    monkeypatch.setenv("KICAD_CONFIG_HOME", str(tmp_path))
    with open_kicad(FIXTURE) as kicad:
        table = next(tmp_path.glob("*/sym-lib-table"), None)
        if table is None:  # a headless KiCad may not write one
            table = tmp_path / "11.0" / "sym-lib-table"
            table.parent.mkdir(exist_ok=True)
            table.write_text("(sym_lib_table\n\t(version 7)\n)\n")
        assert libraries.ensure(kicad)
        assert (
            libraries.PLUGIN / "resources" / "symbols" / libraries.FILE
        ).as_posix() in table.read_text()
        assert not libraries.ensure(kicad)  # once only


def test_the_package_is_valid_and_holds_the_plugin_and_library(tmp_path):
    import sys
    import zipfile
    from pathlib import Path

    from kipy.packaging.validate import validate

    sys.path.insert(0, str(Path(__file__).parents[2] / "tools"))
    import package

    archive, _ = package.build(tmp_path)
    assert validate(archive).ok
    with zipfile.ZipFile(archive) as z:
        names = set(z.namelist())
    assert {
        "metadata.json",
        "plugins/plugin.json",
        "plugins/requirements.txt",
        "plugins/actions/toggle.py",
        "plugins/kisim/kicad/libraries.py",
        "symbols/KiSim.kicad_sym",
        "resources/icon.png",
    } <= names
    assert not any("__pycache__" in name or name.startswith("plugins/tests") for name in names)
    assert "plugins/resources/symbols/KiSim.kicad_sym" not in names  # the PCM installs symbols/
