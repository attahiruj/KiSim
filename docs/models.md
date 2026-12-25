# Adding a part

A part is one Python file. It needs no other change to KiSim, and you can try it without KiCad.

- [What to write](#what-to-write): the least that is new about your part
- Three worked examples: [a row](#1-a-row), [a subclass](#2-a-subclass), [a new sensor on a bus](#3-a-new-sensor-on-a-bus)
- [Try it](#try-it), and [share it](#share-it)
- Reference: [chips and time](#chips-and-time), [buses](#buses),
  [displays](#displays), [microcontrollers](#a-microcontroller), [any other kind](#a-new-kind)

## What to write

| Your part differs from one KiSim has in | You write | Example |
|---|---|---|
| Numbers, such as a scale, range or threshold | A row in the family's `variants` | [A row](#1-a-row) |
| One step of behaviour | A subclass that overrides that method | [A subclass](#2-a-subclass) |
| What it senses, answering with a voltage or a resistance | A subclass of `AnalogOutput` or `Resistive` | `sensors/thermistor.py` |
| What it senses or does, on I2C, SPI or 1-Wire | A `Chip` with a `Model` that plugs the bus in | [A new sensor](#3-a-new-sensor-on-a-bus) |
| What it does over time, with a protocol of its own | A `Chip` with a `Model` | `sensors/humidity.py` |
| It is a microcontroller | A row in `mcus/avr.py`, or a `Cpu` | [A microcontroller](#a-microcontroller) |
| Everything | A subclass of `Kind` | `inputs/potentiometer.py` |

Files named here are under `kisim/library`. Put yours in KiSim's
[models folder](parts.md#add-your-own-parts) to use it at the next Start.
[`part_template.py`](part_template.py) is one to copy.

Use the datasheet's typical figures, and say in the module's docstring what is left out.

## 1. A row

Families (`library/variant.py`) have one class for how their parts behave, and one `Variant` for each
part number. The TMP37 is a TMP36 with another scale, so it needs no code. In a file of your own:

```python
"""The TMP37: 20 mV per degree."""

from kisim.library.variant import Variant

VARIANTS = {
    "tempsensor": (
        Variant(
            "TMP37",
            zero=0.0, slope=0.020, sees=(5.0, 100.0),
            supply=(2.7, 5.5), headroom=0.1, amps=50e-6, ohms=1.0,
        ),
    )
}
```

`tempsensor` is the family's role, and the comment above its `variants` says what each number is. A set
of KiCad symbols after the name makes those that part: `Variant("LM35", {"Sensor_Temperature:LM35-D"}, ...)`.
Without one, set `KiSim.Role=tempsensor` and `KiSim.Part=TMP37` on any symbol with the right pins.
In KiSim itself, add the `Variant` to the family's own `variants`.

## 2. A subclass

The LMT84's voltage falls as it warms, along a slight curve. Only that differs, so only `volts()` is
new. The supply, the limits, the − and + buttons and the fields are inherited:

```python
"""The LMT84 temperature sensor, whose output falls with heat along a slight curve."""

from kisim.library.sensors.temperature import TemperatureSensor
from kisim.library.variant import Variant


class CurvedSensor(TemperatureSensor):
    role = "curvedtempsensor"
    variants = (
        Variant(
            "LMT84",
            sees=(-50.0, 150.0), supply=(1.5, 5.5), headroom=0.1, amps=5.4e-6, ohms=1.0,
        ),
    )

    def volts(self, values, params):
        warmer = values["temperature"] - 30
        return 0.8706 - 5.506e-3 * warmer - 1.76e-6 * warmer**2


KIND = CurvedSensor()
```

## 3. A new sensor on a bus

The BH1750 measures light and answers on I2C. Two classes: the `Chip` says what its pins are and what
it senses, and the `Model` what it does. A model never waits. It asks to be called: when a pin changes
(`pin.watch`), after a time (`self.after`), or by a bus that is plugged into it.

```python
"""The BH1750 light sensor, on I2C. KiSim.Light is the light at Start, in lux. It knows only the
high resolution modes, and measures once in one-time mode without then losing the result."""

from kisim.library.chip import Chip
from kisim.library.sensor import Quantity, Sensor
from kisim.logic.model import Model
from kisim.logic.protocols.i2c import I2cTarget

CONTINUOUS, ONCE = 0x10, 0x20
MEASURING = 0.12  # seconds


class LightModel(Model):
    def start(self):  # it has just got power
        self.mode = None
        self.result = bytes(2)
        self.sending = iter(())
        I2cTarget(self, self.pin("SDA"), self.pin("SCL"), self.address, self)

    def address(self):
        return 0x5C if self.pin("ADDR").high else 0x23

    def measured(self):
        counts = min(round(self.quantities["light"] * 1.2), 0xFFFF)
        self.result = counts.to_bytes(2, "big")
        if self.mode == CONTINUOUS:
            self.after(MEASURING, self.measured)

    # What I2cTarget asks for

    def begin(self, reading):
        self.sending = iter(self.result)
        return True

    def receive(self, byte):
        if byte in (CONTINUOUS, ONCE):
            running, self.mode = self.mode, byte
            if running != CONTINUOUS:
                self.after(MEASURING, self.measured)
        return True

    def send(self):
        return next(self.sending, 0xFF)

    def end(self):
        pass


class LightSensor(Chip, Sensor):
    role = "lightsensor"
    signals = (("SDA",), ("SCL",), ("ADDR", "ADD"))
    quantities = (Quantity("light", "lx", 100.0, 0.0, 54612.0),)

    def params(self, part):
        return {**self.wired(part), **self.sensed(part)}

    def least_supply(self, params):
        return 2.4

    def supply_amps(self, params):
        return 120e-6

    def model(self, params):
        return LightModel(params)


KIND = LightSensor()
```

Each `Quantity` gives the part a field such as `KiSim.Light`, its − and + buttons, and typed values. Each
of `signals` is the names one pin may have on a symbol; the model knows it by the first.

Most chips on a bus are a set of numbered registers. For those, subclass `Registers` instead of
answering byte by byte: see [Buses](#buses).

## Try it

`kisim check-model my_part.py` finds mistakes in the file. Then ask the part what a program would, with
neither KiCad nor ngspice, on a `Bench` (`logic/bench.py`):

```python
from pathlib import Path

from kisim.library import user
from kisim.logic.bench import Bench, I2cMaster

(sensor,) = user.read(Path("light.py"))
bench = Bench(sensor, {"KiSim.Light": "500"}, supply=3.3)
bus = I2cMaster(bench)
assert bus.write(0x23, [0x10])
bench.run(0.13)
assert bus.read(0x23, 2) == (600).to_bytes(2, "big")  # 500 lx is 600 counts

bench.sense(light=1000)
bench.run(0.13)
assert bus.read(0x23, 2) == (1200).to_bytes(2, "big")
assert not bus.write(0x5C, [])  # not its address while ADDR is low
```

A `Bench` can also `drive`, `release` and `pull_up` pins, and lists every edge with its time.

## Share it

To add your part to KiSim itself:

1. Put the module in its category under `kisim/library`, and list it in `_MODULES` in
   `kisim/library/__init__.py`. A row goes into its family's file instead.
2. Give it the KiCad `stock` symbols it stands for, so that it works as soon as it is placed.
3. Add a test beside those of its category in `tests/library`, with values from the datasheet.
   The tests in `test_kinds.py` and `test_stock_symbols.py` cover the interface and pins by themselves.
4. Add it to the tables in [parts.md](parts.md#set-up-your-own-schematic).
5. Open a pull request: see [CONTRIBUTING.md](../CONTRIBUTING.md).

Inherit for "is a kind of" and plug in for "talks over": a bus is never a base class. Make a shared base
when a second part needs it, not before.

## Chips and time

In a model, `pin.drive(high)` holds a pin, `release()` lets go of it, `pull(up=10e3)` pulls it, and `high`
and `volts` read it. `quantities` holds what a sensor senses. `start()` is called each time the chip gets
power. `sensors/humidity.py` is a whole protocol written with just these.

How it runs (`engine/cosim.py`): chips act at exact times, on the circuit and on each other, as
ngspice's time steps are cut to end where a pin changes. A chip sees the circuit's own voltages
change up to one step late, 100 µs at most unless the step is set otherwise. Nets with only chips
and pull-up resistors on them do without ngspice, which is far faster, unless a scope watches them.

Many changing pins are slow in Python. The compiled code does the busiest part in C. A processor runs
beside the models as a `Runner` (`logic/scheduler.py`), up to each next event or its own next pin change.

## Buses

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

## Displays

A display is a Chip that also has `pictured = True` and a `picture()`: see
`kisim/library/displays/`. Its controller is the family, and each panel a row, so another size of
SSD1306 or HD44780 is only data. For a new controller, subclass `Display`:

- `params()` includes `"screen": Screen()`. The model puts what is on the screen in `screen.frame`, and
  `None` in `stop()`. The two run in different threads, so give it a new value that nothing changes
  afterwards, such as a tuple, and only when something changed.
- `picture(params)` gives a `Picture` of the module from that: boxes and discs in mm, from its top left
  corner, the board first and what lies on it after. Take the sizes from the datasheet's drawing, and
  scale them with `scaled()`. It must always be as big, whatever it shows.

KiSim draws that on the sheet beside the symbol, upright, each time the frame changes, up to five times a
second. KiCad takes about 20 ms for a thousand shapes, so join neighbouring pixels: `runs()` does.

## A microcontroller

`Mcu` (`library/mcus/mcu.py`) is a `Chip` that runs a program. It has the pins, supplies, program,
serial port and window, whatever the make.

- **Another chip or board of a make KiSim has** is a row in `library/mcus/avr.py`: its symbols, its
  pins (each with the datasheet's name first, then the symbol's), its memory, its clock, and which pins
  have the jobs of I2C, SPI and serial. An AVR core other than those in
  `native/simavr/sim_core_decl.h` also goes there and in `native/build.py`.
- **Another make** is a `Cpu` (`mcu/cpu.py`) on a simulator of its own, as `mcu/avr.py` is on simavr,
  and a subclass of `Mcu` with `cpu()` and `check()`.

`tests/support/firmware/` has sketches that exercise what a processor must get right, and a script
that compiles them for each chip.

## A new kind

Everything about one kind of part lives in one module under `kisim/library`. To add one:

1. Create its category's package, such as `kisim/library/sensors/`, with an `__init__.py` saying
   what belongs there, if it does not exist yet.
2. In a module there, subclass `Kind` from `kisim/library/kind.py`. Set its `role`, `pins`
   and the stock KiCad symbols it adopts, and override what it needs: `params()` to read its
   fields, `spice()` for the netlist, `results()` for what it reports, the input methods if
   clicks change it, `springs_back()` if it returns by itself after a click (as a
   push button does), `quantity()`, `value()` and `with_value()` with `adjustable = True` if it gets
   − and + buttons and a number to type (as a source does), `settle()` if it changes by itself
   after a solve (as a fuse blows), `glows` with a "glow" in its `results()` if it is a light, `timed`
   and `period()` if it only makes sense over time (as a sine source does), and `draw()` if it draws itself during a run. End with `KIND = Light()`, or
   `KINDS = (...)` for closely related kinds in one module.

   `quantity()` gives a `Quantity` (`kisim/circuit/quantity.py`): a name, unit, limits and step. The
   buttons, the typing window, its limits and its messages all follow from that.
   A part with several things to set gives `rows()`, one state for each, and gets a row of buttons for
   each. Sensors do this by themselves.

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

