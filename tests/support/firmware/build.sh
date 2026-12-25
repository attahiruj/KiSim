#!/bin/sh
# Compile a sketch to Intel HEX without the Arduino IDE:
#   ARDUINO_CORE=path/to/ArduinoCore-avr build.sh sketch.ino output.hex [output.elf]
# For the Arduino Uno, or with CHIP=atmega2560 or CHIP=attiny85; the last has no Arduino core, so
# its sketch has a main() of its own. LIBRARIES lists the folders of more libraries.
# Needs avr-gcc and avr-libc. The .hex files the tests use are kept in the repository.
set -e
chip=${CHIP:-atmega328p} core=$ARDUINO_CORE/cores/arduino work=$(mktemp -d) clock=16000000L
case $chip in
  attiny85) clock=8000000L core=/nowhere variant=standard board=NONE ;;
  atmega2560) variant=mega board=MEGA2560 ;;
  *) variant=standard board=UNO ;;
esac
flags="-mmcu=$chip -DF_CPU=$clock -DARDUINO=10819 -DARDUINO_AVR_$board -DARDUINO_ARCH_AVR
  -Os -ffunction-sections -fdata-sections -flto -w -I$core -I$ARDUINO_CORE/variants/$variant"
sources="$work/sketch.cpp $core/*"
if [ "$chip" = attiny85 ]; then
  cp "$1" "$work/sketch.cpp"
else
  { echo '#include <Arduino.h>'; cat "$1"; } > "$work/sketch.cpp"
  for library in "$ARDUINO_CORE/libraries/Wire/src" "$ARDUINO_CORE/libraries/SPI/src" $LIBRARIES; do
    flags="$flags -I$library"
    [ ! -d "$library/utility" ] || flags="$flags -I$library/utility"
    sources="$sources $library/* $library/utility/*"
  done
fi
for f in $sources; do
  case $f in
    *.cpp) kind="-std=gnu++11 -fpermissive -fno-exceptions -fno-threadsafe-statics" ;;
    *.c) kind="-std=gnu11" ;;
    *.S) kind="-x assembler-with-cpp" ;;
    *) continue ;;
  esac
  [ -f "$f" ] || continue
  avr-gcc $flags $kind -c "$f" -o "$work/$(echo "$f" | tr / _).o"
done
avr-gcc $flags -Wl,--gc-sections "$work"/*.o -lm -o "$work/sketch.elf"
avr-objcopy -O ihex -R .eeprom "$work/sketch.elf" "$2"
[ -z "$3" ] || cp "$work/sketch.elf" "$3"
rm -r "$work"
