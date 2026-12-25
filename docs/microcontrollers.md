# Microcontrollers

KiSim runs your own compiled program on a simulated microcontroller, in step with the circuit
around it. Try `examples/06_arduino_night_light` and
`examples/07_arduino_weather_station`.

| Symbol | Part |
|---|---|
| `MCU_Module:Arduino_UNO_R3`, `Arduino_UNO_R2` | Arduino Uno |
| `MCU_Module:Arduino_Nano_v3.x`, `Arduino_Nano_v2.x` | Arduino Nano, with an ATmega328P |
| `MCU_Microchip_ATmega:ATmega328P-P`, `-A`, `-M`, `-MM`, and `ATmega328-...` | The bare chip |
| `MCU_Microchip_ATmega:ATmega2560-16A`, `-16C`, `V-8A`, `V-8C` | The bare chip, as on an Arduino Mega. KiCad has no symbol for the board |
| `MCU_Microchip_ATtiny:ATtiny85-20P` and its other variants | The bare chip |

The boards run from USB, so to speak: they need only GND connected, and their 5V, 3V3 and IOREF pins
power the circuit. VIN does nothing. The bare chip needs its supply; a crystal beside it may stay,
but does nothing, as the clock is a setting.

## Give it a program

Either load an Arduino sketch, which KiSim compiles with your own Arduino tools, or a compiled program.

### A sketch

1. Have the [Arduino IDE 2](https://www.arduino.cc/en/software) or `arduino-cli` installed, with the
   "Arduino AVR Boards" package and the libraries your sketch uses.
2. Click **Start / Stop**, click the microcontroller for its window, and then **Load program…**.
3. Choose the `.ino` file. It must be in a folder with its name, as the Arduino IDE has it.

Save the sketch in your editor and KiSim compiles it again and starts it. If it does not compile, the
window says which line is wrong, and the program before it goes on.

- It is compiled for the part on the sheet: an Uno, a Nano, or a Mega for the ATmega2560, and for the
  clock in `KiSim.Clock`. For an ATtiny85, compile it yourself and load the `.hex` file.
- A `sketch.yaml` is not used, as it could make the compiler run commands of a downloaded schematic.
- If KiSim does not find `arduino-cli`, set the variable `KISIM_ARDUINO_CLI` to its path. An IDE that
  is an AppImage keeps it out of reach, so install `arduino-cli` beside it.

### A compiled program

1. Compile it. In the Arduino IDE: **Sketch > Export Compiled Binary**, which puts a
   `.hex` file in a `build` folder beside the sketch. PlatformIO makes `.pio/build/<board>/firmware.hex`.
2. Click **Start / Stop**. KiSim opens the window of a microcontroller that has no program yet.
3. Click **Load program…** there and choose the `.hex`, `.elf` or `.bin` file. It runs at once.

To change it during a run, click the microcontroller for its window. Between runs, open its
Properties (E) and type the file's path in the `KiSim.Firmware` field, which the first Start adds.

When you compile again, KiSim loads the new file by itself and starts it, within about a second. A
file it cannot use is explained in the window, and the program it had goes on.

The `KiSim.Firmware` field keeps the choice. A path in it is relative to the project folder, or
absolute, and can use `${KIPRJMOD}`. A file chosen during a run is written there by **Stop**, as one
change you can undo, and the only one a run makes to the sheet. Save the schematic to keep it.

## Its window

- **Reset** starts the program again, as the board's button does.
- **The serial monitor** shows what the program prints, at whatever baud rate it uses, and sends
  what you type. The menu beside **Send** says what to end each line with.
- Under the file's name is what the chip is doing: running, held in reset, without power, or
  crashed and where.

Closing the window only hides it. Click the part to open it again.

## Debugging

**Debug** in the window lets GDB connect, and shows the command that does, to copy into a terminal. It
needs `avr-gdb`, which is not among the Arduino IDE's tools: on Debian and Ubuntu it is the package
`gdb-avr`. Click **Debug** again to end it.

The chip stops when GDB connects. Breakpoints (up to 64), steps, variables, registers and the call stack
work as ever, and `monitor reset` starts the program again. The rest is as on a real board:

- While the chip is stopped its clock and timers stand still, and its pins stay as they are, but the
  circuit goes on.
- The Arduino IDE optimizes programs, so some lines have no code of their own to stop at, and some
  variables are "optimized out". `volatile` keeps one.
- GDB can write variables and the processor's registers, but not those of its peripherals. There are no
  watchpoints.

While KiSim is paused, GDB waits for it. Names and lines come from the `.elf` file: of the sketch
KiSim compiled, or beside the `.hex` file and named like it. Only programs on your own computer can
connect.

## Settings

`KiSim.Clock` is the clock, such as `8MHz`. Left out, it is 16 MHz, or 8 MHz for an ATtiny85. It must
match what the program was compiled for, or its delays, baud rates and PWM are all off by the same
factor.

## What is simulated

The processor runs every instruction with its real timing, and its timers, PWM, ADC, external and
pin change interrupts, watchdog, sleep modes, serial ports, I2C and SPI work. A pin changes at its exact clock
cycle. Pins have an output resistance of 25 Ω and pull-ups of 35 kΩ, and read high and low by the
supply. `analogRead` measures the pin's voltage in the circuit.

### Buses and serial pins

I2C, SPI and serial are real signals on the chip's pins, bit by bit, so a scope shows them and wiring
matters as it does on a bench. Libraries such as Wire, SPI, OneWire and Adafruit's for the BME280 run
unchanged, and so do programs that move the pins themselves.

- **I2C needs its pull-ups**, about 4.7 kΩ from SDA and SCL to the supply. Arduino's Wire library turns
  on the chip's own weak ones, which is enough for a short bus.
- **1-Wire** (DS18B20) needs one 4.7 kΩ pull-up on its wire.
- **Serial**: what the chip sends also appears on its TX pin (D1), and it hears its RX pin (D0). Wire TX
  to the other board's RX for two boards to talk, at any baud rate. KiSim's window shows the first port
  of an ATmega2560; the other three are on their pins only.
- The sensors to connect are in [parts.md](parts.md#set-up-your-own-schematic).

What is not simulated, or differs:

- The chip can only be the controller on I2C and SPI, not the device that answers another one.
- An ATtiny85 has no serial port, so its monitor stays empty.
- The ATtiny85's fast PWM clock (PLL) and the inverted second outputs of its timer 1 are missing.
- The program sees analog voltages change up to one time step late, 100 µs at most unless
  the step is set otherwise.
- EEPROM starts empty at each Start.
- A chip draws a constant 10 mA, whatever its clock or sleep mode.
- A scope on a fast signal, or many pins changing thousands of times a second, runs slower than real
  time. The scope says how fast the run is.

## Which computers

The processor is [simavr](https://github.com/buserror/simavr), GPL-3.0, as compiled code. KiSim's
packages have it for Linux on x86-64. On other computers everything else works, and the
microcontroller's window says what is missing. [Build it yourself](development.md#compiled-code) with
one command.
