# Running, parts, probes and fields

- [The floating window](#the-floating-window): pause, restart, stop and settings
- [Clicking parts](#clicking-parts): what clicks, − and + and double clicks do during a run
- [Displays](#displays): modules drawn on the sheet, with what is on their screen
- [Probes](#probes): reading voltages and currents
- [Set up your own schematic](#set-up-your-own-schematic): the symbols KiSim knows, and its fields
- [Add your own parts](#add-your-own-parts): a folder for part models you write or are given

## The floating window

While KiSim runs, a small window floats at the top right of the screen. Drag it by its grip.

- **Pause** freezes the run: parts keep their values, and what you click or set meanwhile
  takes effect when it goes on. It turns into a green play icon; click it to carry on.
- **Restart** starts again as if just started: switches open, fuses whole, potentiometers back
  where they were set, sources back to their value, and a run over time back to 0 s. Open scopes keep
  their settings.
- **Stop** closes the window and puts the schematic back exactly as it was, but for a
  [microcontroller's program](microcontrollers.md) chosen during the run, which it keeps. The toolbar's
  **Start / Stop** button also stops a run.
- **⚙ Settings** opens a section under the icons:
  - **Speed**: simulated time per real second, from 0.01× to 10×, or Fastest. It changes at
    once, without restarting. A circuit that needs very small steps may not reach a high speed.
  - **Largest step**: Auto picks it from the circuit and the scopes' time bases; − and + set
    it by hand, and + past 1 ms goes back to Auto. A change restarts from 0 s, keeping what
    you clicked.
  - **Start paused**: Start, and Restart, wait for ▶ instead of running at once. The window
    says "Ready: press ▶ to start" until you do.

  Speed and step are kept per schematic; Start paused is kept for every schematic. Circuits
  without timed parts solve a steady state at each click, so only Start paused applies.

Below the icons, the window also shows what the part or wire you last clicked measures.

## Clicking parts

During a run, clicking these changes them:

- **Push button** (`SW_Push`): press it for a moment. It comes back up by itself. To hold it
  down, click it, then press again at once and keep the mouse button down. (KiCad only reports a
  click once it is over, so the first press cannot be held.) For a button that stays down until
  clicked again, set its field `KiSim.Mode=latch`.
- **Switch** (`SW_SPST`, `SW_DIP_x01`): close or open.
- **Changeover switch** (`SW_SPDT`, `SW_Push_SPDT`): move the common pin, B, between A and C.
- **Potentiometer**: move the wiper a tenth of the way along the track, back and forth.
- **Fuse**: blow it, to try a fault, or replace it once blown. A fuse also blows by itself when
  more than its rating flows, and stays blown until clicked. KiSim checks it about 20 times a
  second, so in a run over time it can miss a surge of a few milliseconds.

Clicking any other part, or a wire, shows what it measures (see [Probes](#probes)). Lamps and
LEDs glow by current, and blown fuses show their break. Other parts keep KiCad's own drawing.

### − and + buttons

Parts with a setting get − and + buttons beside them while KiSim runs or is paused, with the
setting between them: a column beside an upright part, + on top, or a row beside one lying
across the screen.

| Part | − and + step by | Limits |
|---|---|---|
| DC voltage source (`VDC`, `Battery`, `Battery_Cell`) | 1 V (1 mV for one set in millivolts), or `KiSim.Step` | 0 to a round number at least 3 times the value set (20 V for 5 V, 50 V for 9 V), or `KiSim.Min` and `KiSim.Max` |
| DC current source (`IDC`) | 1 of the unit shown (1 mA for 5 mA), or `KiSim.Step` | The same (0 to 5 mA for 1 mA) |
| Potentiometer | 1 % of the track, towards pin 3 (−) or pin 1 (+) | 0 to 100 % |
| Temperature sensor, thermistor | 1 °C | The part's own range |
| DHT11, DHT22, BME280, BMP280 | 1 °C, 1 % or 1 hPa. Click the sensor to choose which | The part's own range |
| Photoresistor | 1 lux | The part's own range |

- **Click − or +** to step the setting by 1. Rapid taps each count. A button turns grey at its limit.
- **Double-click the setting** to type a number: KiCad's own field editor opens, with the limits
  beside the number. It takes a plain number, as the unit is a text of its own on the sheet. One
  that cannot be used is explained in KiSim's window, and the old one comes back.
- **Click the setting** or the part to read the part's values.

All of this changes only the run, not the sheet: **Restart**
puts every setting back to the schematic's, and **Stop** takes the buttons away.

While paused, clicks and settings work too: the part changes at once, and the circuit answers when
you press play.

### Double clicks and KiCad's Properties

A double click opens KiCad's own editor or Properties, as ever, except on what takes clicks during
a run: − and +, push buttons, switches, fuses, potentiometers and sensors of two quantities. There
each click counts, however quick. KiSim keeps them from KiCad for half a second after a click, and
counts further quick clicks itself. So:

- To open the Properties of one of those, right-click it.
- It may show KiCad's shading for locked parts for a moment after a click.
- Two clicks on one within about a seventh of a second can still be too quick, as KiCad may open
  its editor before KiSim hears of the first. Close it to go on: KiSim's window says so.
- With **Locked items** ticked in KiCad's Selection Filter, a double click on one still opens its
  Properties.

KiCad keeps what you change in its editors during a run in its history, together with KiSim's
drawings on that part. So after Stop, **Undo** can bring those drawings back. The
next Start and Stop clears them.

The circuit goes on while KiCad's editor is open, but the sheet shows it only once that is closed.
KiSim counts quick clicks on Linux only. Elsewhere, wait half a second between clicks.

## Displays

During a run, a character LCD or an OLED gets a picture of its module beside its symbol, on the sheet
itself: the board, the bezel, and every dot of the screen as your program writes it. It takes the side
of the symbol where it covers least, up to some 3 cm away, so leave it some room: about 5 x 2 cm for
a 16x2 LCD, 6 x 4 cm for a 20x4 one, and 6 x 6 cm for a 0.96 inch OLED.

They work as the real ones do, and so do the libraries for them. LiquidCrystal, LiquidCrystal_I2C and
Adafruit's SSD1306 were tried unmodified. That goes for the usual reasons for a blank screen too:

- An LCD's `VO` pin sets its contrast. Near ground the text is dark, near 5 V nothing shows. Put a
  potentiometer on it, or tie it to ground.
- An LCD's backlight shines by the current through its LED pins. The modules here have the resistor for
  it. It dims with PWM.
- An LCD loses what it is sent while it is busy: the first 10 ms after power-up, and 1.5 ms after it is
  cleared. Its modules with an I2C backpack answer at address 0x27.
- An OLED stays dark until its charge pump is on, as libraries do when told `SSD1306_SWITCHCAPVCC`. It
  answers at 0x3C.

`KiSim.Color` picks the glass of an LCD, `green` or `blue`, or an OLED's pixels: `white`, `blue` or
`yellow`.

If you turn a display's symbol during a run, KiCad may stop repainting its screen. Stop and Start puts
that right.

## Probes

There are two ways to measure, and both work while paused:

- **Click to probe.** During a run, click a wire to see its net's voltage to ground, or click a
  part to see the voltage across it and the current through it. The reading appears in the KiSim
  window, under its icons, and updates as you press buttons.
- **Placed probes.** Their live values are drawn next to them during a run, and gone after Stop:
  - Place a test point (`Connector:TestPoint` or one of its variants) on a wire to see that
    net's voltage to ground.
  - Place `Simulation_SPICE:VOLTMETER_DIFF` to see the voltage between its `+` and `-` pins.
    Its `out` pin can stay unconnected.
  - To see the current through a part, give that part the field `KiSim.Probe=i`. Use `v` for
    the voltage across it, or `vi` for both.

Currents are positive from a part's first pin to its second (anode to cathode for a diode or
LED), and out of a voltage source's `+` pin. A few parts read more naturally another way:

- A Zener diode: from cathode to anode, the way it flows while it regulates.
- A current source: along its arrow, and its voltage is the one it drives.
- A transistor: its collector or drain current, and its voltage from collector to emitter or
  drain to source, both positive in normal use for NPN, PNP, N and P channel alike.
- A changeover switch: the current into its common pin, and that pin's voltage to ground.
- A potentiometer: the current into pin 1, and the wiper's voltage over pin 3.

## Set up your own schematic

Stock parts need nothing: on Start, KiSim gives these the fields it needs, hidden, as one change
you can undo with Ctrl+Z:

| Stock symbol | Becomes |
|---|---|
| `Simulation_SPICE:VDC`, `Device:Battery`, `Battery_Cell` | Voltage source, from `Sim.Params` (`dc=5`) or the Value (`9V`) |
| `Simulation_SPICE:IDC` | Current source, from `Sim.Params` (`dc=10m`) or the Value (`10mA`) |
| `Simulation_SPICE:VSIN` | Sine source, from `Sim.Params` (`dc=0 ampl=1 f=1k`) |
| `Simulation_SPICE:VPULSE` | Pulse (square wave) source, from `Sim.Params` (`y1`, `y2`, `tw`, `per`) |
| `KiSim:Oscilloscope` | Oscilloscope, inputs A to D, from KiSim's own symbol library (`PCM_KiSim:` when installed from a package) |
| `Device:R`, `R_Small`, `R_US`, `R_Small_US`, `R_45deg` | Resistor, using the Value |
| `Device:C`, `C_Polarized`, and their `_Small`, `_US` variants | Capacitor, using the Value in a run over time; open at DC, where it is not needed |
| `Device:L`, `L_Small`, `L_Ferrite`, `L_Iron`, `L_Trim`, `FerriteBead`, and variants | Inductor, using the Value in a run over time; a short at DC, where it is not needed |
| `Device:Fuse`, `Fuse_Small` | Fuse, blowing above the current in the Value (`500mA`) |
| `Device:R_Potentiometer`, `_Small`, `_US`, `_Trim`, `_Trim_US`, `Simulation_SPICE:Potentiometer` | Potentiometer, using the Value for the track, wiper starting in the middle |
| `Device:D`, `D_Small`, `D_Filled`, `D_Small_Filled`, `Simulation_SPICE:D`, `Diode:1N4148`, `1N914`, `1N4001`–`1N4007` | Silicon diode, Vf 0.7 V |
| `Device:D_Schottky` and its variants, `Diode:1N5817`–`1N5819` | Schottky diode, Vf 0.3 V |
| `Device:D_Zener` and its variants | Zener diode, with Vz from the Value (`5V1`, `3.3V`, `BZX84C5V1`) |
| `Device:Q_NPN`, `Simulation_SPICE:NPN`, `Transistor_BJT:BC546`–`BC549`, `BC337`, `2N3904`, `PN2222A` | NPN transistor, gain 100 |
| `Device:Q_PNP`, `Simulation_SPICE:PNP`, `Transistor_BJT:BC556`–`BC559`, `BC327`, `2N3906` | PNP transistor, gain 100 |
| `Device:Q_NMOS`, `Simulation_SPICE:NMOS`, `Transistor_FET:2N7000`, `2N7002`, `BS170`, `BSS138`, `AO3400A`, `IRLZ44N`, `IRF540N` | N channel MOSFET, threshold by part, else 2 V |
| `Device:Q_PMOS`, `Simulation_SPICE:PMOS`, `Transistor_FET:BSS84`, `AO3401A`, `IRLML6402`, `IRF9540N` | P channel MOSFET, threshold by part, else 2 V |
| `Device:LED`, `LED_Small`, `LED_Filled`, `LED_Small_Filled` | LED. Colour from the Value if it names one (`LED green`), else red. Vf by colour. |
| `Device:Lamp` | Lamp, rated from the Value (`12V 100mA`, `6V 3W`), else 5 V 100 mA |
| `Device:Buzzer` | Buzzer, rated from the Value (`5V 30mA`), else 5 V 30 mA |
| `Sensor_Temperature:LM35-D`, `LM35-LP`, `LM35-NEB`, `TMP36xS`, `MCP9700` and `MCP9700A` variants | Temperature sensor with a voltage output, at 25 °C |
| `Device:Thermistor_NTC`, `_US` | NTC thermistor, using the Value as its resistance at 25 °C (`10k`), B 3950 |
| `Device:R_Photo` | Photoresistor, a GL5528 at 100 lux, or a GL5516 if the Value says so |
| `Sensor:DHT11`, `Sensor:AM2302` (a DHT22) | Temperature and humidity sensor with its one-wire reply, for a chip to read. Needs a pull-up resistor |
| `Sensor:BME280`, `Sensor_Pressure:BMP280` | Temperature and pressure sensor, the BME280 with humidity, on I2C (`CSB` high or unwired; address 0x76, or 0x77 with `SDO` high) or SPI |
| `Sensor_Temperature:TMP102xxDRL`, `TMP112xxDRL`, `LM75B`, `LM75C` | Temperature sensor on I2C, address 0x48 and up by its address pins, with its alert output |
| `Sensor_Temperature:DS18B20`, `DS18B20U`, `DS18B20Z`, `DS1822`, `DS1822Z`, `MAX31820` | 1-Wire temperature sensor. Several can share a wire: each has a number of its own |
| `MCU_Module:Arduino_UNO_R3`, `_R2`, `Arduino_Nano_v3.x`, `v2.x`, `MCU_Microchip_ATmega:ATmega328P` and `ATmega2560` variants, `MCU_Microchip_ATtiny:ATtiny85` variants | [Microcontroller](microcontrollers.md), running your program |
| `Display_Character:WC1602A`, `RC1602A`, `LCD-016N002L`, `HY1602E` (blue), `NHD-0420H1Z` (20x4) | [Character LCD](#displays) with an HD44780, on 4 or 8 data lines |
| `KiSim:LCD_16x2_I2C`, `LCD_20x4_I2C` | The same with an I2C backpack, from KiSim's own library |
| `KiSim:OLED_128x64_I2C`, `Display_Graphic:ER_OLEDM0.91_1x-I2C` (128x32), `OLED-128O064D` (the bare panel, on I2C or 4-wire SPI) | [OLED display](#displays) with an SSD1306 |
| `Interface_Expansion:PCF8574P`, `T`, `TS`, and `PCF8574A` variants | Eight more pins on I2C, address 0x20 and up, or 0x38 and up |
| `Device:Crystal`, `Crystal_Small` | Nothing: a microcontroller's clock is a setting |
| `Switch:SW_Push` | Push button, which comes back up by itself |
| `Switch:SW_SPST`, `SW_DIP_x01` | Switch, starting open |
| `Switch:SW_SPDT`, `SW_Push_SPDT` | Changeover switch, starting on A |
| `Connector:TestPoint`, `TestPoint_Alt`, `_Flag`, `_Probe`, `_Small`, `_Square` | Voltage probe to ground |
| `Simulation_SPICE:VOLTMETER_DIFF` | Voltage probe between `+` and `-` |

It only does this when the whole circuit can then run, and never changes a field you set. To
tune a part, stop, edit its fields in its Properties, and start again. For other symbols, add the fields yourself:

| Part | Fields |
|---|---|
| Voltage source | `KiSim.Role=vsource`, `KiSim.V=5`, optionally `KiSim.Step=0.5` for its buttons, `KiSim.Min=0` and `KiSim.Max=20` for its limits |
| Current source | `KiSim.Role=isource`, `KiSim.I=10m`, optionally `KiSim.Step=1m`, `KiSim.Min` and `KiSim.Max` |
| Sine source | `KiSim.Role=vsine`, `KiSim.Offset=0`, `KiSim.Amplitude=1`, `KiSim.Frequency=1k` |
| Pulse source | `KiSim.Role=vpulse`, `KiSim.Low=0`, `KiSim.High=5`, `KiSim.Frequency=1k`, `KiSim.Duty=0.5` |
| Oscilloscope | `KiSim.Role=scope`, with pins named `A` to `D` (none wired: it shows the probes) |
| Resistor | `KiSim.Role=resistor` (the resistance is the symbol's Value) |
| Capacitor | `KiSim.Role=capacitor` (the capacitance is the Value, needed in a run over time) |
| Inductor | `KiSim.Role=inductor` (the inductance is the Value, needed in a run over time) |
| Fuse | `KiSim.Role=fuse` (the Value is the current it blows at, such as `500mA`) |
| Potentiometer | `KiSim.Role=potentiometer`, optionally `KiSim.Position=0.5` (0 at pin 3, 1 at pin 1). The Value is the track's resistance; pin 2 is the wiper. |
| Diode | `KiSim.Role=diode`, `KiSim.Vf=0.7` (at 10 mA). Pins `A` and `K`. |
| Zener diode | `KiSim.Role=zener`, `KiSim.Vz=5.1`. Pins `A` and `K`. |
| NPN or PNP transistor | `KiSim.Role=npn` or `pnp`, `KiSim.Beta=100`. Pins `C`, `B`, `E`. |
| N or P channel MOSFET | `KiSim.Role=nmos` or `pmos`, `KiSim.Vth=2` (positive for both). Pins `D`, `G`, `S`. |
| LED | `KiSim.Role=led`, `KiSim.Vf=2.0`, `KiSim.Color=red` |
| Lamp | `KiSim.Role=lamp`, `KiSim.V=12`, `KiSim.I=0.1` (its rating) |
| Buzzer | `KiSim.Role=buzzer`, `KiSim.V=5`, `KiSim.I=0.03` (its rating) |
| Temperature sensor | `KiSim.Role=tempsensor`, `KiSim.Part=LM35`, `TMP36` or `MCP9700`, optionally `KiSim.Temperature=25`. Pins `+Vs`, `VOUT`, `GND`. |
| NTC thermistor | `KiSim.Role=thermistor`, `KiSim.Beta=3950`, optionally `KiSim.Temperature=25`. The Value is the resistance at 25 °C. |
| Photoresistor | `KiSim.Role=photoresistor`, `KiSim.Part=GL5528` or `GL5516`, optionally `KiSim.Light=100` (lux) |
| DHT sensor | `KiSim.Role=dht`, `KiSim.Part=DHT11` or `DHT22`, optionally `KiSim.Temperature=25`, `KiSim.Humidity=50`. Pins `VDD`, `DATA`, `GND`. |
| BME280, BMP280 | `KiSim.Role=barometer`, `KiSim.Part=BME280` or `BMP280`, optionally `KiSim.Temperature=25`, `KiSim.Pressure=1013` (hPa), `KiSim.Humidity=50`. Pins `VDD`, `VDDIO`, `GND`, `SDI`, `SCK`, `SDO`, `CSB`. |
| I2C thermometer | `KiSim.Role=thermometer`, `KiSim.Part=TMP102`, `TMP112`, `LM75B` or `LM75C`, optionally `KiSim.Temperature=25` |
| 1-Wire thermometer | `KiSim.Role=onewire`, `KiSim.Part=DS18B20`, `DS1822` or `MAX31820`, optionally `KiSim.Temperature=25`. Pins `VDD`, `DQ`, `GND`. |
| Microcontroller | `KiSim.Role=avr`, `KiSim.Part=ATmega328P`, `ATmega2560`, `ATtiny85`, `Arduino Uno` or `Arduino Nano`, `KiSim.Firmware` with the program's file, optionally `KiSim.Clock=16MHz` |
| Character LCD | `KiSim.Role=characterlcd`, `KiSim.Part=LCD 16x2`, `LCD 16x2 blue` or `LCD 20x4`, optionally `KiSim.Color` |
| Character LCD on I2C | `KiSim.Role=backpacklcd`, `KiSim.Part=LCD 16x2 I2C` or `LCD 20x4 I2C`, optionally `KiSim.Color`. Pins `VCC`, `GND`, `SDA`, `SCL`. |
| OLED module | `KiSim.Role=oledmodule`, `KiSim.Part=SSD1306 128x64` or `SSD1306 128x32`, optionally `KiSim.Color`. Pins `VCC`, `GND`, `SDA`, `SCL`. |
| PCF8574 | `KiSim.Role=expander`, `KiSim.Part=PCF8574` or `PCF8574A` |
| Push button | `KiSim.Role=button`, optionally `KiSim.Mode=latch` to stay down until clicked again |
| Switch | `KiSim.Role=switch` |
| Changeover switch | `KiSim.Role=changeover`. Pins `A`, `B` (common), `C`. |
| Voltage probe | `KiSim.Role=probe`, `KiSim.Probe=v`. One pin measures to ground; pins named `+` and `-` measure between them. |
| Readout on any part | `KiSim.Probe=v`, `i` or `vi` |

Also:

- Add `KiSim.Version=1` to any one symbol (Start does this if it converted any part).
- Connect a GND power symbol.
- Tick **Exclude from simulation** on symbols KiSim should ignore, such as connectors.

LED colours: red, green, blue, yellow, orange, white.

If Start / Stop does nothing, click the warning icon at the bottom right of the KiCad window. It
says what to fix.

## Add your own parts

KiSim also reads part models from a folder of your own, at each Start:

| System | Folder |
|---|---|
| Linux | `~/.config/kisim/models` |
| Windows | `%APPDATA%\kisim\models` |
| macOS | `~/Library/Application Support/kisim/models` |

Each `.py` file there is one model, written just as KiSim's own are (see
[models.md](models.md)). To check one before using it, run
`kisim check-model my_sensor.py`, from the [PyPI package](../README.md#other-ways-to-install).
A file with a mistake is left out, and the warning icon at the bottom right of the KiCad window
says why once the run ends.

**These files are programs, and run with your permissions.** Only put ones there that you wrote or
trust. KiSim never loads any from a project's folder, so opening someone's schematic is safe. A
schematic that uses your own part needs that file on every computer that simulates it.
