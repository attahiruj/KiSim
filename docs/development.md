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
resources/symbols/     KiSim's symbol library, with the oscilloscope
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
    ratings.py         rated volts and amps, shared by lamps and buzzers
    variant.py         families: one kind for several part numbers, a row of data each
    sensor.py          what sensors share: the quantities they sense, and how analog ones answer
    checks.py          checks a kind against the interface
    user.py            parts from the user's own files
    chip.py            what parts with a behaviour of their own share, such as digital sensors
    sources/  passives/  semiconductors/  indicators/  inputs/  sensors/  mcus/
    instruments/
  logic/               behaviour models: events in simulated time, pins and digital nets
    model.py           what a chip's behaviour is written with
    bench.py           tries a model by itself, with controllers for I2C, SPI and 1-Wire
    protocols/         I2C, SPI, 1-Wire and register maps, for a model to plug in
  engine/              solvers: DC steady states, and real-time transients (ngspice)
    cosim.py           runs chips' models beside ngspice, on one clock
  mcu/                 microcontrollers: program files, and the processors that run them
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

Write only what is new about the part:

| The part differs from one KiSim has in | You write | Example |
|---|---|---|
| Numbers, such as a scale, range or threshold | A row in the family's `variants` | `TMP36` beside `LM35` in `sensors/temperature.py` |
| One step of behaviour | A subclass that overrides that method | `Pmos` beside `Nmos` in `semiconductors/mosfet.py` |
| What it senses, answering as others do | A subclass of `AnalogOutput` or `Resistive` | `sensors/thermistor.py` |
| What it senses or does, on I2C, SPI or 1-Wire | A `Chip` with a `Model` that plugs the bus in | [A chip on a bus](#a-chip-on-a-bus) |
| What it does over time, with a protocol of its own | A subclass of `Chip` with a `Model` | `sensors/humidity.py` |
| It is a microcontroller | A row in `mcus/avr.py`, or a `Cpu` | [A microcontroller](#a-microcontroller) |
| Everything | A subclass of `Kind` | `inputs/potentiometer.py` |

### A new part number

Add a `Variant` to the family, with its name, its KiCad symbols, and the same data as the other
rows, from the datasheet's typical column. The tests check every row by themselves. A family is a
`Family` (`library/variant.py`): one class says how its parts behave, and `KiSim.Part` on the
schematic names the row.

### A new sensor

List what it senses as `Quantity` objects. `Sensor` (`library/sensor.py`) then gives it the
`KiSim.Temperature`-like fields, the − and + buttons, and typed values. `AnalogOutput` adds a supply
and a voltage output, and `Resistive` a resistance, so a whole sensor can be this short:

```python
"""Strain gauges. KiSim.Strain is the strain at Start, in percent."""

from kisim.library.sensor import Quantity, Resistive


class StrainGauge(Resistive):
    role = "straingauge"
    quantities = (Quantity("strain", "%", default=0.0, low=-1.0, high=1.0, step=0.1),)

    def params(self, part):
        return self.sensed(part)

    def ohms(self, values, params):
        return 350 * (1 + 0.02 * values["strain"])


KIND = StrainGauge()
```

Make a shared base when a second part needs it, not before.

### A digital chip

A part that follows a protocol is a `Chip` (`library/chip.py`) with a `Model` (`logic/model.py`).
The `Chip` names its pins; the `Model` says what happens on them. A model never waits: it asks to
be called, when a pin changes or after a time.

```python
"""A chip that answers a rising edge on IN with a 10 us pulse on OUT."""

from kisim.library.chip import Chip
from kisim.logic.model import Model


class PulserModel(Model):
    def start(self):
        self.pin("OUT").drive(False)
        self.pin("IN").watch(self.on_in)

    def on_in(self, high):
        if high:
            self.pin("OUT").drive(True)
            self.after(10e-6, lambda: self.pin("OUT").drive(False))


class Pulser(Chip):
    role = "pulser"
    signals = (("IN",), ("OUT",))

    def params(self, part):
        return self.wired(part)

    def model(self, params):
        return PulserModel(params)


KIND = Pulser()
```

`release()` lets go of a pin, `pull(up=10e3)` pulls it, `volts` reads it, and `quantities` holds
what a chip that is also a `Sensor` senses. `start()` is called each time the chip gets power.

Try a model with `Bench` (`logic/bench.py`), which needs neither KiCad nor ngspice: it powers the
chip, drives its pins and lists every edge with its time. `tests/library/sensors/test_humidity.py`
checks the DHT sensors against their datasheet that way.

#### A chip on a bus

Buses are plugged into a model, not inherited, so one chip can have two. `logic/protocols/` has them:

| Bus | Plug in | Your device answers |
|---|---|---|
| I2C | `I2cTarget(self, sda, scl, address, device)` | `begin`, `receive`, `send`, `end` |
| SPI | `SpiTarget(select, clock, data_in, data_out, device)` | `select`, `exchange`, `deselect` |
| 1-Wire | `OneWireTarget(self, line, rom, device)` | `command`, `write`, `alarmed` |

Most chips are a set of registers. Subclass `Registers`, with `read` and `write` of one register, and
pass it as the device of either I2C or SPI. `sensors/barometer.py` does both with one map,
`sensors/thermometer.py` is the I2C one to copy, and `sensors/onewire_thermometer.py` the 1-Wire one.

`logic/bench.py` has the other end of each bus: `I2cMaster`, `SpiMaster` and `OneWireMaster`.
`tests/library/sensors/test_bus_sensors.py` checks these sensors' readings against datasheets with them.

How it runs (`engine/cosim.py`): chips act at exact times, on the circuit and on each other, as
ngspice's time steps are cut to end where a pin changes. A chip sees the circuit's own voltages
change up to one step late, 100 µs at most unless the step is set otherwise. Nets with only chips
and pull-up resistors on them do without ngspice, which is far faster, unless a scope watches them.

Many changing pins are slow in Python. The compiled code does the busiest part in C. A processor runs
beside the models as a `Runner` (`logic/scheduler.py`), up to each next event or its own next pin change.

### Compiled code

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

### A microcontroller

`Mcu` (`library/mcus/mcu.py`) is a `Chip` that runs a program. It has the pins, supplies, program,
serial port and window, whatever the make.

- **Another chip or board of a make KiSim has** is a row in `library/mcus/avr.py`: its symbols, its
  pins (each with the datasheet's name first, then the symbol's), its memory, its clock, and which pins
  have the jobs of I2C, SPI and serial. An AVR
  core other than those in `native/simavr/sim_core_decl.h` also goes there and in `native/build.py`.
- **Another make** is a `Cpu` (`mcu/cpu.py`) on a simulator of its own, as `mcu/avr.py` is on simavr,
  and a subclass of `Mcu` with `cpu()` and `check()`.

`tests/support/firmware/` has sketches that exercise what a processor must get right, and a script
that compiles them for each chip.

### A new kind

Everything about one kind of part lives in one module under `kisim/library`. To add one:

1. Create its category's package, such as `kisim/library/sensors/`, with an `__init__.py` saying
   what belongs there, if it does not exist yet.
2. In a module there, subclass `Kind` from `kisim/library/kind.py`. Set its `role`, `pins`
   and the stock KiCad symbols it adopts, and override what it needs: `params()` to read its
   fields, `spice()` for the netlist, `results()` for what it reports, the input methods if
   clicks change it, `springs_back()` if it returns by itself after a click (as a
   push button does), `quantity()`, `value()` and `with_value()` with `adjustable = True` if it gets
   − and + buttons and a number to type (as a source does), `settle()` if it changes by itself
   after a solve (as a fuse blows), `glows` with a "glow" in its `results()` if it is a light, `timed` and `period()` if it only makes sense over time (as a
   sine source does), and `draw()` if it draws itself during a run. End with `KIND = Light()`, or
   `KINDS = (...)` for closely related kinds in one module.

   `quantity()` gives a `Quantity` (`kisim/circuit/quantity.py`): a name, unit, limits and step. The
   buttons, the typing window, its limits and its messages all follow from that.

   A part may have any number of pins: `pins` lists them in the order `spice()` and `results()`
   take them. Only parts that are clicked or that change look need a drawing; the others keep
   KiCad's own. A drawing runs between the two pins named by `frame`; for a part whose pins are
   not on one line, `side` names a pin its drawing faces. Where filled shapes overlap, KiCad shows
   the one drawn first, so list the innermost first.
3. List the module in `_MODULES` in `kisim/library/__init__.py`.
4. Add tests under `tests/library`, in the same category. `tests/library/test_kinds.py` already checks
   every kind against the interface, and `tests/library/test_stock_symbols.py` checks its stock
   symbols and their pins against KiCad's installed libraries.

No other file changes. A test fails if code outside the library names a role.

The same module also works unchanged from the user's own
[models folder](parts.md#add-your-own-parts), which is a quick way to try one out.
`kisim check-model` runs the checks in `library/checks.py` on it, as the tests do.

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
a copy of each symbol they use, so they open without KiSim's library; their oscilloscopes name it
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

The tests find parts by what they are and what they connect to, such as the red LED or the
button that feeds the buzzer, rather than by reference, so re-annotating a sheet does not break
them. The notes do name references, so a test checks that every part they name is on the sheet,
and that the sheet has a title, date and revision. When you change an example, update its notes,
raise its revision and date, and do the same in `tools/make_examples.py`.
