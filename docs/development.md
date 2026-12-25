# Development

## Install details

- The package installs the plugin and KiSim's symbol library together. KiCad adds the library
  as `PCM_KiSim`, and uninstalling the package removes both. If the manager's "Automatically
  add installed libraries" option is off, KiSim adds the library itself on its first Start, as
  `KiSim`.
- Linked from this folder, KiSim adds its library as `KiSim` on its first Start. If
  `KiSim:Oscilloscope` is not in the symbol chooser yet, restart KiCad once. If you move the
  folder, KiSim points the library at the new place on its next run. A `KiSim` library you
  added yourself is left alone. Installing the package later replaces the `KiSim` row with
  `PCM_KiSim`.
- `kisim install`, from PyPI, copies the plugin to `kisim` in KiCad's plugin folder, where it
  behaves as a linked folder does. It leaves a linked folder alone, and refuses while the package
  is installed, as KiCad would then show KiSim twice.
- `tools/package.py` writes the package to `dist/` and checks it with kicad-python's package
  validator.

## Tests

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

Tests that need KiCad run it headless through `kicad-cli`, and are skipped without KiCad 11.
Headless KiCad takes no clicks, so try anything about clicking or selecting in KiCad itself too.
Tests of KiSim's own windows open them for a moment, and are skipped without a display. The code
is formatted with `ruff format`.

## Releasing

1. Run the tests on a machine with KiCad 11. GitHub has no KiCad, so it skips those that need it.
2. Raise `__version__` in `kisim/__init__.py`, commit and push.
3. Tag that commit and push the tag:

   ```sh
   git tag v0.3.6 && git push origin v0.3.6
   ```

`.github/workflows/release.yml` then checks that the tag matches `__version__`, runs the tests,
publishes to PyPI, and makes a GitHub release with the PyPI files and the Plugin and Content
Manager zip. A version can be uploaded to PyPI only once, so a mistake needs a new version.

PyPI trusts the workflow itself, so there is no token to store. That is set up once, at
<https://pypi.org/manage/account/publishing/>: project `kisim`, owner `attahiruj`, repository
`KiSim`, workflow `release.yml`, environment `pypi`.

`tools/package.py` prints the zip's SHA-256 and sizes, which a PCM repository lists alongside its
download URL.

## Layout

```
plugin.json            KiCad's manifest: actions, icons, runtime
requirements.txt       what KiCad installs into the plugin's environment
actions/               the scripts KiCad runs; each only calls kisim.actions
resources/icons/       toolbar icons
resources/symbols/     KiSim's symbol library: the oscilloscope and display modules
pyproject.toml         the PyPI package, and settings for the development tools
.github/workflows/     tests on each push, and releases on each version tag
tools/package.py       builds the package for KiCad's Plugin and Content Manager
native/                C code for microcontrollers, which also makes other chips faster
kisim/
  actions.py           what each toolbar action does
  cli.py               the PyPI package's `kisim install` command
  circuit/             schematic data, units, errors, and the circuit model
  library/             one module per kind of part, by category
    kind.py            the interface every kind implements
    sketch.py          the shapes kinds draw themselves with
    picture.py         the shapes of a part's picture beside its symbol, such as a display's
    ratings.py         rated volts and amps, shared by lamps and buzzers
    variant.py         families: one kind for several part numbers, a row of data each
    sensor.py          what sensors share: the quantities they sense, and how analog ones answer
    checks.py          checks a kind against the interface
    user.py            parts from the user's own files
    chip.py            what parts with a behaviour of their own share, such as digital sensors
    sources/  passives/  semiconductors/  indicators/  inputs/  sensors/  mcus/
    displays/  interfaces/  instruments/
  logic/               behaviour models: events in simulated time, pins and digital nets
    model.py           what a chip's behaviour is written with
    bench.py           tries a model by itself, with controllers for I2C, SPI and 1-Wire
    whole_bytes.py     buses that need no pins, so that displays keep up
    protocols/         I2C, SPI, 1-Wire and register maps, for a model to plug in
  engine/              solvers: DC steady states, and real-time transients (ngspice)
    cosim.py           runs chips' models beside ngspice, on one clock
  mcu/                 microcontrollers: program files, sketches, debugging, and the processors
  native.py            finds KiSim's compiled code, if any
  scope/               the oscilloscope's recording, trigger, measurements and settings
  kicad/               reading the schematic and drawing on it, and adding KiSim's library
  ui/
    panel.py           the floating window, with its settings
    scope.py           the oscilloscope's window
    mcu.py             a microcontroller's window, with its serial monitor
    taps.py            counting quick clicks, by reading the mouse
  session/
    app.py             a running simulation: clicks in, values out
    programs.py        the programs of the microcontrollers: their files and windows
    run_settings.py    speed, step and start paused, kept between runs
    state.py           the state file, which Pause, Stop and the toolbar button go through
tests/                 mirrors kisim/; shared helpers in tests/support
docs/                  these pages
examples/              the example projects
```

## Adding a part

See [models.md](models.md).

## Compiled code

`native/` is C code that KiSim's packages carry compiled, in `kisim/compiled/`. Microcontrollers need
it; other chips only run faster with it. To build it for your computer you need git and a C compiler:

```sh
.venv/bin/python native/build.py
```

The first time it fetches simavr, the AVR simulator, at a fixed commit, and applies the fixes in
`native/patches/`. `KISIM_NATIVE=/path/to/another.so` uses another build. Run the tests both with it
and without (`KISIM_NATIVE=none`), as each way has its own code in `engine/ngspice.py`. When you
change what Python calls, raise `VERSION` in `native/kisim.c` and `kisim/native.py`.

`native/avr.c` runs the processor. `native/buses.c` puts its I2C, SPI and serial ports on its pins bit
by bit, as simavr itself passes only whole bytes.

Where only KiSim's own devices listen to such a port, though, each byte does go over whole, at the time
its last bit would have: a display takes some 25,000 clock edges to fill, which Python could not follow.
`logic/whole_bytes.py` says when. A scope on the bus, or a second processor, brings the bits back.

## Examples

Each example is a KiCad project in `examples/`, named by its number and what is on the sheet. To keep
them alike:

- The title block has the same title as the heading on the sheet, `N. What it is`, with a date and
  revision. Raise these when you change it.
- The story is at the bottom left, under its heading, with the circuit centred above. It talks to
  the reader: what there is, what to click, and what happens then.
- Reference and value stand upright beside their part, clear of wires, pins and what KiSim draws.
- Programs are in `code/`, each sketch in a folder of its own name, as the Arduino IDE wants, with
  the `.hex` file it was compiled to beside it.
- KiSim's own symbols are named `PCM_KiSim:...`, as the installed package calls the library. The
  sheets keep a copy of each symbol they use, so they open without it.

`tests/session/test_examples.py` reads each sheet as Start does, simulates it, and checks what its
story promises, such as that the LED lights, the fuse blows and the weather station reports what its
sensor was set to. It finds parts by what they are and what they connect to rather than by
reference, so re-annotating a sheet does not break it. The stories do name references, so a test
checks that every part they name is there.

Run `06_display_test` in KiCad after changing how displays are drawn or chips are run: it is the
heaviest sheet there is.
