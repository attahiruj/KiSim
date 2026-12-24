# Microcontrollers

KiSim runs your own compiled program on a simulated microcontroller, in step with the circuit
around it. Try `examples/arduino_nightlight`.

| Symbol | Part |
|---|---|
| `MCU_Module:Arduino_UNO_R3`, `Arduino_UNO_R2` | Arduino Uno |
| `MCU_Module:Arduino_Nano_v3.x`, `Arduino_Nano_v2.x` | Arduino Nano, with an ATmega328P |
| `MCU_Microchip_ATmega:ATmega328P-P`, `-A`, `-M`, `-MM`, and `ATmega328-...` | The bare chip |

The boards run from USB, so to speak: they need only GND connected, and their 5V, 3V3 and IOREF pins
power the circuit. VIN does nothing. The bare chip needs its supply; a crystal beside it may stay,
but does nothing, as the clock is a setting.

## Give it a program

1. Compile your sketch. In the Arduino IDE: **Sketch > Export Compiled Binary**, which puts a
   `.hex` file in a `build` folder beside the sketch. PlatformIO makes `.pio/build/<board>/firmware.hex`.
2. Click **Start / Stop**, then click the microcontroller. Its window opens.
3. Click **Load program…** and choose the `.hex`, `.elf` or `.bin` file. It runs at once.

When you compile again, KiSim loads the new file by itself and starts it, within about a second. A
file it cannot use is explained in the window, and the program it had goes on.

**Stop** writes the file you chose to the symbol, in its `KiSim.Firmware` field, as one change you can
undo. This is the only thing a run changes on the sheet. Save the schematic to keep it. A file inside
the project folder is written relative to it, so the project can be moved. You can also type the
field yourself, and use `${KIPRJMOD}` in it.

## Its window

- **Reset** starts the program again, as the board's button does.
- **The serial monitor** shows what the program prints, at whatever baud rate it uses, and sends
  what you type. The menu beside **Send** says what to end each line with.
- Under the file's name is what the chip is doing: running, held in reset, without power, or
  crashed and where.

Closing the window only hides it. Click the part to open it again.

## Settings

`KiSim.Clock` is the clock, such as `8MHz`; 16 MHz if left out. It must match what the program was
compiled for, or its delays, baud rates and PWM are all off by the same factor.

## What is simulated

The processor runs every instruction with its real timing, and its timers, PWM, ADC, external and
pin change interrupts, watchdog, sleep modes and serial port work. A pin changes at its exact clock
cycle. Pins have an output resistance of 25 Ω and pull-ups of 35 kΩ, and read high and low by the
supply. `analogRead` measures the pin's voltage in the circuit.

What is not, or differs:

- The serial port works in the window only. Its bytes do not appear on pins D0 and D1.
- The program sees analog voltages change up to one time step late, 100 µs at most unless
  the step is set otherwise.
- EEPROM starts empty at each Start.
- I2C and SPI sensors are still to come.
- A chip draws a constant 10 mA, whatever its clock or sleep mode.
- A scope on a fast signal, or many pins changing thousands of times a second, runs slower than real
  time. The scope says how fast the run is.

## Which computers

The processor is [simavr](https://github.com/buserror/simavr), GPL-3.0, as compiled code. KiSim's
packages have it for Linux on x86-64. On other computers everything else works, and the
microcontroller's window says what is missing. [Build it yourself](development.md#compiled-code) with
one command.
