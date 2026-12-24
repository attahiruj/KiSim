#!/bin/sh
# Compile a sketch to Intel HEX for the Arduino Uno, without the Arduino IDE:
#   ARDUINO_CORE=path/to/ArduinoCore-avr build.sh sketch.ino output.hex
# Needs avr-gcc and avr-libc. The .hex files the tests use are kept in the repository.
set -e
core=$ARDUINO_CORE/cores/arduino work=$(mktemp -d)
flags="-mmcu=atmega328p -DF_CPU=16000000L -DARDUINO=10819 -DARDUINO_AVR_UNO -DARDUINO_ARCH_AVR
  -Os -ffunction-sections -fdata-sections -flto -w -I$core -I$ARDUINO_CORE/variants/standard"
{ echo '#include <Arduino.h>'; cat "$1"; } > "$work/sketch.cpp"
for f in "$work/sketch.cpp" "$core"/*; do
  case $f in
    *.cpp) kind="-std=gnu++11 -fpermissive -fno-exceptions -fno-threadsafe-statics" ;;
    *.c) kind="-std=gnu11" ;;
    *.S) kind="-x assembler-with-cpp" ;;
    *) continue ;;
  esac
  avr-gcc $flags $kind -c "$f" -o "$work/$(basename "$f").o"
done
avr-gcc $flags -Wl,--gc-sections "$work"/*.o -lm -o "$work/sketch.elf"
avr-objcopy -O ihex -R .eeprom "$work/sketch.elf" "$2"
[ -z "$3" ] || cp "$work/sketch.elf" "$3"
rm -r "$work"
