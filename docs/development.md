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
tools/make_examples.py builds the example schematics through a headless KiCad
tools/benchmark.py     how fast circuits with chips run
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
.venv/bin/python tools/benchmark.py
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

`tools/make_examples.py` builds every example but `led_button` through a headless KiCad from a
description of each: where its parts sit, the wires between them, and the notes
printed on the sheet, and its revision and date for the title block. `led_button` is drawn by
hand. The script checks that the wires make the nets intended and that they make a
circuit. Rebuilding an example overwrites its sheet, so close it in KiCad first. `ac_dc_blinker`,
`scope_bench` and `dc_parts` have been rearranged by hand since, so change those in KiCad.

`tools/sheet_text.py sheet...` lists text that lies on its side or covers something, including the
buttons and drawings KiSim adds during a run; `--fix` moves it. `make_examples.py` uses it, and
`tests/kicad/test_sheet_text.py` checks every example. The sheets keep
a copy of each symbol they use, so they open without KiSim's library; the parts from it name it
`PCM_KiSim`, as the installed package calls it.

`tests/session/test_examples.py` reads each sheet as Start does, simulates it, and checks what its
notes promise:

- `ac_dc_blinker`: the rectified rail charges, the zener regulates it and the LEDs blink in
  turn; the scope's differential probe sees 12 V at 50 Hz; switching off lets the rail fall.
  The empty capacitor's surge at switch-on can blow the fuse by chance, as the notes warn, so
  the test replaces it as a user would.
- `led_button`: the LED lights while the button is pressed, and dims with a larger resistor.
- `scope_bench`: the four inputs show the pulse, the RC filter's rounded edges, the inductor's
  kickback and the sine.
- `dc_parts`: each switch, button, potentiometer and the fuse does what the notes say.
- `sensors`: darkness lights the LED, the LM35 and the thermistor follow their temperature, and
  the DHT11 sends the reading it was set to.
- `arduino_weather`: the Uno tells what the BME280 was set to, and lights the LED at frost.
- `arduino_lcd`: the LCD shows the LM35's temperature, and nothing with the contrast turned away.
- `arduino_oled`: the bar on the OLED is as long as the potentiometer is turned.
- `display_stress`: all eight displays keep drawing, and U3 finds it has the small ones. Run it in
  KiCad after changing how displays are drawn or chips are run: it is the heaviest sheet there is.

The tests find parts by what they are and what they connect to, such as the red LED or the
button that feeds the buzzer, rather than by reference, so re-annotating a sheet does not break
them. The notes do name references, so a test checks that every part they name is on the sheet,
and that the sheet has a title, date and revision. When you change an example, update its notes,
raise its revision and date, and do the same in `tools/make_examples.py`.
