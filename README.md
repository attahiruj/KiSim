# KiSim

Interactive circuit simulation inside the KiCad schematic editor. Click a push button on the
schematic and the LED lights, with live current and voltage next to it. Add an oscilloscope and
watch waveforms move in real time.

Needs KiCad 11. Developed and tested on Linux; not tested on Windows or macOS.

## Install

1. Download `KiSim-<version>-pcm.zip` from the
   [latest release](https://github.com/attahiruj/KiSim/releases/latest). Do not unzip it.
2. In KiCad's main window, open **Plugin and Content Manager**, click **Install from File...**,
   choose the zip and apply.
3. Tick **Preferences > Plugins > Enable KiCad API**.
4. Restart KiCad and open a schematic.

A **Start / Stop** button (a red LED with a face) appears at the right of the top toolbar. The
oscilloscope symbol is `PCM_KiSim:Oscilloscope` when installed from the zip, or
`KiSim:Oscilloscope` otherwise.

### Other ways to install

Use only one way at a time. Each still needs steps 3 and 4 above.

- **From PyPI:** `uvx kisim install`, or `pip install kisim` and then `kisim install`. This copies
  the plugin into KiCad's plugin folder. Run it again with a newer version to update, and
  `kisim uninstall` to remove it.
- **From this folder, for development:**
  `ln -s "$PWD" ~/.local/share/kicad/11.0/plugins/kisim`

## Quick start

The examples are not in the plugin zip:
[download this repository](https://github.com/attahiruj/KiSim/archive/refs/heads/main.zip) and
unzip it. Open `examples/led_button/led_button.kicad_pro` and its schematic, then:

1. Click **Start / Stop**. A small floating window appears with pause, restart, stop and
   settings (⚙) buttons.
2. Click SW1. The LED lights until the button comes back up.
3. Click any wire or part to read its voltage and current in the floating window.
4. Click stop. The schematic goes back to exactly how it was.

If Start does nothing, click the warning icon at the bottom right of the KiCad window. It says
what to fix.

## What you can do

- **Click parts** to change them: push buttons, switches, potentiometers and fuses. Sources and
  potentiometers get − and + buttons during a run; double-click the value between them to type
  one.
- **Set what sensors sense**: − and + change the temperature or light of LM35, TMP36 and MCP9700
  sensors, thermistors and photoresistors, and of digital sensors that a microcontroller reads: DHT11,
  DHT22, BME280, BMP280, TMP102, LM75 and DS18B20.
- **Run your own program** on an Arduino Uno or Nano, or an ATmega328P: click it during a run, load
  your sketch or a compiled `.hex` file, use its serial monitor, and debug it with GDB. See
  [docs/microcontrollers.md](https://github.com/attahiruj/KiSim/blob/main/docs/microcontrollers.md).
- **See displays as they are**: character LCDs and OLEDs show their module on the sheet, with every
  dot your program draws. See
  [docs/parts.md](https://github.com/attahiruj/KiSim/blob/main/docs/parts.md#displays).
- **Probe** by clicking a wire or part, or place test points and voltmeters to see values on the
  sheet.
- **Use the oscilloscope**: up to 8 channels, trigger, autoset, cursors, math, XY and CSV export.
  Rest the pointer on any control for a tip, or press **?** in the scope for every shortcut.
- **Change how it runs** with ⚙ in the floating window: the speed against real time, the largest
  step (Auto by default), and **Start paused**, which makes Start wait for ▶ so you can set things
  up first.

Stock KiCad symbols such as resistors, LEDs, transistors and switches work without changes.

## Examples

Each one is a project in `examples/`, with notes on the sheet saying what to click.

| Example | What it shows |
| --- | --- |
| `led_button` | The first steps: a push button and an LED |
| `ac_dc_blinker` | 12 V AC rectified, smoothed and regulated, blinking two LEDs. The fuse may blow by itself at switch-on, from the capacitor's charging surge; click it to replace it. |
| `scope_bench` | The oscilloscope with four wired inputs: pulse, RC filter, RL kickback and sine |
| `dc_parts` | Clickable parts at DC: switches, a battery and a current source to adjust, a potentiometer dimming a lamp through a MOSFET, a buzzer, a zener and a fuse to blow |
| `arduino_nightlight` | An Arduino Uno running a real sketch: it dims an LED by a photoresistor, answers a button and talks on its serial port |
| `arduino_weather` | An Arduino Uno reading a BME280 over I2C: change the weather, read it on the serial port, and see the bus on the scope |
| `arduino_lcd` | An Arduino Uno writing the temperature on a 16x2 LCD, with its contrast to turn |
| `arduino_oled` | An Arduino Uno drawing a voltmeter on an OLED display, with Adafruit's libraries |
| `display_stress` | A stress test: all eight displays KiSim has, on one sheet, kept busy by four processors. Slower than real time |
| `sensors` | A night light on a photoresistor, an LM35 and a thermistor to warm and cool, and a DHT11 sending its bits to the scope |

## Limits

- Without a scope or a sine or pulse source, each click solves a DC steady state (capacitors
  open, inductors short). With one, the circuit runs over time.
- Very small steps, such as for a megahertz pulse, run slower than real time.
- Models are simple: lamps and buzzers are fixed resistances, and MOSFETs have no body diode.
- Wiring and value changes on the sheet during a run take effect at the next Start.
- Microcontrollers need compiled code, which KiSim's packages have for Linux on x86-64.
- Quick clicks work on Linux only.

## More

- [docs/oscilloscope.md](https://github.com/attahiruj/KiSim/blob/main/docs/oscilloscope.md): every scope control, gesture and key
- [docs/microcontrollers.md](https://github.com/attahiruj/KiSim/blob/main/docs/microcontrollers.md): Arduino and AVR programs, the serial monitor, what is simulated
- [docs/parts.md](https://github.com/attahiruj/KiSim/blob/main/docs/parts.md): clickable parts, probes, supported symbols and KiSim's fields
- [docs/development.md](https://github.com/attahiruj/KiSim/blob/main/docs/development.md): tests, code layout, examples
- [docs/models.md](https://github.com/attahiruj/KiSim/blob/main/docs/models.md): add a part of your own, from one row of data to a sensor on I2C
- [CONTRIBUTING.md](https://github.com/attahiruj/KiSim/blob/main/CONTRIBUTING.md): how to help

## License

GPL-3.0-or-later. See [LICENSE](https://github.com/attahiruj/KiSim/blob/main/LICENSE).
