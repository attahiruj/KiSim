"""Compiling sketches, with a stand-in for arduino-cli, and with the real one where there is one."""

import os
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from kisim.circuit.schematic import Part, Pin
from kisim.library.mcus import avr
from kisim.mcu import sketch
from kisim.mcu.firmware import FirmwareError

BLINK = Path(__file__).parents[1] / "support" / "firmware" / "check.hex"
pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="the stand-in is a script")

# Takes a sketch that says "wait" as long as it says so, and refuses one that says "error"
STAND_IN = f"""#!{sys.executable}
import pathlib, sys, time
args = sys.argv[1:]
folder, out = pathlib.Path(args[-1]), pathlib.Path(args[args.index("--output-dir") + 1])
main = folder / (folder.name + ".ino")
pathlib.Path(__file__).with_name("asked.txt").write_text("\\n".join(args + sorted(
    str(p.relative_to(folder)) for p in folder.rglob("*"))))
out.mkdir()
while "wait" in main.read_text():
    time.sleep(0.01)
for number, line in enumerate(main.read_text().splitlines(), 1):
    if "error" in line:
        print(f"{{main}}:{{number}}:5: error: expected ';' before 'x'")
        sys.exit(1)
    if "missing" in line:
        print("Error during build: Platform 'arduino:avr' not found: platform not installed")
        sys.exit(1)
(out / (main.name + ".hex")).write_bytes(pathlib.Path({str(BLINK)!r}).read_bytes())
"""


def _program(name="Arduino Uno", **fields):
    kind = avr.KIND
    names = [n[0] for n in kind.pins_for(name)]
    pins = [Pin(str(i), n, n) for i, n in enumerate(names)]
    fields = {"KiSim.Role": "avr", "KiSim.Part": name, **fields}
    return kind.params(Part("u", "U1", "", fields, pins))["program"]


@pytest.fixture
def blink(tmp_path, monkeypatch):
    """A sketch, and arduino-cli's stand-in to compile it."""
    cli = tmp_path / "cli" / "arduino-cli"
    cli.parent.mkdir()
    cli.write_text(STAND_IN)
    cli.chmod(cli.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv(sketch.CLI_VARIABLE, str(cli))
    path = tmp_path / "blink" / "blink.ino"
    path.parent.mkdir()
    path.write_text("void setup() {}")
    return path


def _finish(program, seconds=60):
    deadline = time.monotonic() + seconds
    while program.compiling:
        assert time.monotonic() < deadline
        program.refresh()
        time.sleep(0.005)


def _asked():
    return (Path(os.environ[sketch.CLI_VARIABLE]).parent / "asked.txt").read_text().splitlines()


def test_a_sketch_is_compiled_for_the_part_and_run(blink):
    program = _program()
    program.load(blink)
    assert program.compiling and program.image is None and program.path == blink
    _finish(program)
    assert program.image is not None and program.loads == 1 and not program.error
    asked = _asked()
    assert asked[asked.index("--fqbn") + 1] == "arduino:avr:uno"
    made = Path(asked[asked.index("--output-dir") + 1])
    assert program.symbols == made / "blink.ino.elf"  # there while it runs, for a debugger
    program.load(blink)
    _finish(program)
    assert not made.exists() and program.symbols.parent.exists()
    made = program.symbols.parent
    program.close()
    assert not made.exists()


@pytest.mark.parametrize(
    "name, clock, board, wanted",
    [
        ("Arduino Nano", "", "arduino:avr:nano", None),
        ("ATmega2560", "", "arduino:avr:mega", None),
        ("ATmega328P", "8MHz", "arduino:avr:uno", "build.f_cpu=8000000L"),
    ],
)
def test_the_board_and_the_clock_are_the_parts_own(blink, name, clock, board, wanted):
    program = _program(name, **({"KiSim.Clock": clock} if clock else {}))
    program.load(blink)
    _finish(program)
    asked = _asked()
    assert asked[asked.index("--fqbn") + 1] == board
    assert (wanted in asked) if wanted else "--build-property" not in asked


def test_a_change_to_any_of_its_files_compiles_it_again(blink):
    program = _program()
    program.load(blink)
    _finish(program)
    (blink.parent / "notes.txt").write_text("no source of it")
    program.refresh(0.0)
    program.refresh(10.0)
    assert not program.compiling
    (blink.parent / "more.h").write_text("int x;")
    program.refresh(20.0)
    program.refresh(21.0)
    assert program.compiling
    _finish(program)
    assert program.loads == 2


def test_only_its_sources_reach_the_compiler(blink):
    """A sketch.yaml could make arduino-cli fetch a platform that runs commands."""
    (blink.parent / "src").mkdir()
    for name in ("sketch.yaml", "sketch.yml", "more.h", "src/deep.cpp", "src/sketch.yaml"):
        (blink.parent / name).write_text("")
    program = _program()
    program.load(blink)
    _finish(program)
    assert _asked()[-4:] == ["blink.ino", "more.h", "src", "src/deep.cpp"]


def test_a_mistake_is_told_by_its_line_and_the_old_program_goes_on(blink):
    program = _program()
    program.load(blink)
    _finish(program)
    before = program.image
    blink.write_text("void setup() {\nerror")
    program.refresh(0.0)
    program.refresh(1.0)
    _finish(program)
    assert program.error == "blink.ino, line 2: expected ';' before 'x'"
    assert program.image is before and program.loads == 1
    blink.write_text("missing")
    program.load(blink)
    _finish(program)
    assert "arduino-cli core install arduino:avr" in program.error


def test_a_change_while_compiling_is_not_missed_and_closing_stops_it(blink):
    blink.write_text("wait")
    program = _program()
    program.load(blink)
    copied = next(Path(program._build._folder.name).rglob("blink.ino"))
    copied.write_text("void setup() {}")  # lets the stand-in finish
    blink.write_text("void setup() {} // new")
    _finish(program)
    program.refresh(0.0)
    program.refresh(1.0)
    assert program.compiling
    _finish(program)
    blink.write_text("wait")
    program.load(blink)
    process = program._build._process
    program.close()
    assert not program.compiling and process.returncode is not None


def test_what_cannot_be_compiled_is_refused_at_once(blink, tmp_path, monkeypatch):
    program = _program()
    stray = tmp_path / "stray.ino"
    stray.write_text("")
    with pytest.raises(FirmwareError, match="folder with its name: stray/stray.ino"):
        program.load(stray)
    with pytest.raises(FirmwareError, match="not there"):
        program.load(tmp_path / "none" / "none.ino")
    with pytest.raises(FirmwareError, match="cannot compile sketches for this chip"):
        _program("ATtiny85").load(blink)
    monkeypatch.setenv(sketch.CLI_VARIABLE, str(tmp_path / "nothing"))
    with pytest.raises(FirmwareError, match="needs the Arduino IDE 2 or arduino-cli"):
        program.load(blink)
    assert program.path is None and program.image is None


def _has_avr():
    cli = sketch.find_cli()
    if cli is None:
        return False
    listed = subprocess.run([cli, "core", "list"], capture_output=True, text=True, timeout=30)
    return "arduino:avr" in listed.stdout


@pytest.mark.skipif(
    "CI" in os.environ or not _has_avr(), reason="needs arduino-cli and its AVR core"
)
def test_the_real_arduino_cli_compiles_an_example(tmp_path):
    path = tmp_path / "real" / "real.ino"
    path.parent.mkdir()
    path.write_text('void setup() { Serial.begin(9600); Serial.println("hi"); }\nvoid loop() {}\n')
    # A board of the sketch's own choosing is not used, nor any platform it asks for
    (path.parent / "sketch.yaml").write_text(
        "profiles:\n  own:\n    fqbn: other:avr:board\n    platforms:\n"
        "      - platform: other:avr (1.0.0)\n"
        "        platform_index_url: http://127.0.0.1:9/package_other_index.json\n"
        "default_profile: own\ndefault_fqbn: other:avr:board\n"
    )
    program = _program()
    program.load(path)
    _finish(program)
    assert not program.error and program.image.size > 1000
    path.write_text("void setup() {\n  x = 1;\n}\nvoid loop() {}\n")
    program.load(path)
    _finish(program)
    assert program.error.startswith("real.ino, line 2: 'x' was not declared")


def test_a_bad_file_chosen_meanwhile_leaves_the_compiling_alone(blink, tmp_path):
    bad = tmp_path / "bad.hex"
    bad.write_text("not a program")
    program = _program()
    program.load(blink)
    with pytest.raises(FirmwareError):
        program.load(bad)
    assert program.compiling
    _finish(program)
    assert program.image is not None and not program.error


def test_a_sketch_whose_files_are_just_being_replaced_has_no_stamp(blink, monkeypatch):
    monkeypatch.setattr(sketch, "_sources", lambda folder: [])
    assert sketch.stamp(blink) is None
