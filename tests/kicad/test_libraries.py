"""KiSim adds its own symbol library to KiCad's global table."""

import pytest

from kisim.kicad import libraries

STOCK = """(sym_lib_table
\t(version 7)
\t(lib (name "KiCad") (type "Table") (uri "/usr/share/kicad/template/sym-lib-table") (options "") (descr "KiCad Default Libraries"))
)
"""
HERE = "/opt/kisim/resources/symbols/KiSim.kicad_sym"
PCM_URI = "${KICAD11_3RD_PARTY}/symbols/dev_kisim_kisim/KiSim.kicad_sym"
PCM_ROW = f'\t(lib (name "PCM_KiSim") (type "KiCad") (uri "{PCM_URI}") (options "") (descr "Added by Plugin and Content Manager"))\n'


def test_the_row_is_added_before_the_end():
    table = libraries.with_library(STOCK, HERE)
    lines = table.splitlines()
    assert lines[:3] == STOCK.splitlines()[:3]
    assert lines[3].startswith(f'\t(lib (name "KiSim") (type "KiCad") (uri "{HERE}")')
    assert lines[4] == ")"
    assert libraries.with_library(table, HERE) is None  # already there


def test_a_moved_plugin_updates_its_own_row_only():
    table = libraries.with_library(STOCK, HERE)
    moved = libraries.with_library(table, "/home/me/kisim/KiSim.kicad_sym")
    assert '(uri "/home/me/kisim/KiSim.kicad_sym")' in moved
    assert moved.count('(name "KiSim")') == 1
    assert moved.endswith(")\n") and moved.count("\n") == table.count("\n")
    own = STOCK.replace(
        "\t(version 7)\n",
        '\t(version 7)\n\t(lib (name "KiSim") (type "KiCad") (uri "/mine.kicad_sym") (options "") (descr ""))\n',
    )
    assert libraries.with_library(own, HERE) is None


def test_the_pcms_own_row_is_enough():
    pcm = STOCK[: STOCK.rindex(")")] + PCM_ROW + ")\n"
    assert libraries.with_library(pcm, PCM_URI) is None
    # A row KiSim added before, as a linked folder, goes once the PCM serves the library
    both = libraries.with_library(STOCK, HERE)
    both = both[: both.rindex(")")] + PCM_ROW + ")\n"
    assert libraries.with_library(both, PCM_URI) == pcm


def test_without_the_pcms_row_kisim_adds_the_pcms_uri():
    table = libraries.with_library(STOCK, PCM_URI)
    assert f'(name "KiSim") (type "KiCad") (uri "{PCM_URI}")' in table


@pytest.mark.parametrize("text", ["", "garbage", "(fp_lib_table\n)"])
def test_unknown_files_are_left_alone(text):
    assert libraries.with_library(text, HERE) is None


def test_paths_with_quotes_and_backslashes_are_escaped():
    assert '(uri "/a \\"b\\"\\\\c.kicad_sym")' in libraries.row('/a "b"\\c.kicad_sym')


def test_where_the_library_is(tmp_path):
    linked = tmp_path / "KiSim"
    (linked / "resources" / "symbols").mkdir(parents=True)
    (linked / "resources" / "symbols" / "KiSim.kicad_sym").write_text("")
    assert libraries.library(linked) == (
        linked / "resources" / "symbols" / "KiSim.kicad_sym",
        (linked / "resources" / "symbols" / "KiSim.kicad_sym").as_posix(),
    )
    third = tmp_path / "3rdparty"
    plugin = third / "plugins" / "dev_kisim_kisim"
    plugin.mkdir(parents=True)
    assert libraries.library(plugin) is None  # the package's library is missing
    (third / "symbols" / "dev_kisim_kisim").mkdir(parents=True)
    (third / "symbols" / "dev_kisim_kisim" / "KiSim.kicad_sym").write_text("")
    assert libraries.library(plugin, 12)[1] == PCM_URI.replace("KICAD11", "KICAD12")


def test_a_slow_library_reload_is_waited_for(tmp_path, monkeypatch):
    """Reloading many libraries can take longer than kipy waits for an answer. Start must not
    fail then: it carries on once KiCad answers again."""
    from kipy.errors import ConnectionError
    from kipy.proto.common.types import PathType

    from kisim.kicad import libraries

    (tmp_path / "sym-lib-table").write_text("(sym_lib_table\n)\n")
    monkeypatch.setattr(libraries, "library", lambda *_: (tmp_path / "x", "/some/KiSim.kicad_sym"))

    class Version:
        major = 11

    class SlowKiCad:
        silent = 0  # calls still to time out

        def get_paths(self):
            return {PathType.PATH_USER_SETTINGS: str(tmp_path)}

        def get_version(self):
            if self.silent:
                self.silent -= 1
                raise ConnectionError("Timed out")
            return Version()

        def reload_library(self, *_):
            self.silent = 2
            raise ConnectionError("Timed out")

    kicad = SlowKiCad()
    assert libraries.ensure(kicad)
    assert kicad.silent == 0  # it waited until KiCad answered
    assert "/some/KiSim.kicad_sym" in (tmp_path / "sym-lib-table").read_text()
