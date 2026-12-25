// KiSim example: a stress test for character LCDs, on an Arduino Uno. Three of them share RS and
// four data lines, and each has an E of its own. It uses LiquidCrystal, which comes with the
// Arduino IDE. The serial monitor tells how many times each test wrote the screens.

#include <LiquidCrystal.h>

LiquidCrystal lcds[] = {  // RS, E, D4 to D7
  LiquidCrystal(12, 11, 5, 4, 3, 2),
  LiquidCrystal(12, 10, 5, 4, 3, 2),
  LiquidCrystal(12, 9, 5, 4, 3, 2),
};
const byte COLUMNS[] = {16, 16, 20}, ROWS[] = {2, 2, 4};
const unsigned long EACH = 3000;  // milliseconds for each test

unsigned long started;
unsigned int times;

// Fill every place of a screen with what `what` says for it
void fill(byte i, byte (*what)(byte place)) {
  for (byte row = 0; row < ROWS[i]; row++) {
    lcds[i].setCursor(0, row);
    for (byte column = 0; column < COLUMNS[i]; column++) {
      lcds[i].write(what(row * COLUMNS[i] + column));
    }
  }
}

byte everyCode(byte place) { return 0x20 + (times * 16 + place) % 0xE0; }
byte onAndOff(byte place) { return (place + times) % 2 ? 0xFF : ' '; }
byte allOn(byte) { return times % 2 ? 0xFF : ' '; }
byte ownShapes(byte place) { return place % 8; }
byte digits(byte place) { return '0' + (times + place) % 10; }

void characters(byte i) { fill(i, everyCode); }
void flashing(byte i) { fill(i, allOn); }
void checkers(byte i) { fill(i, onAndOff); }
void counting(byte i) { fill(i, digits); }

// The screen is written once. After that only the eight shapes change, and it changes with them
void waves(byte i) {
  for (byte shape = 0; shape < 8; shape++) {
    byte rows[8];
    for (byte y = 0; y < 8; y++) rows[y] = 0b1000010000 >> ((y + shape + times) % 5) & 0b11111;
    lcds[i].createChar(shape, rows);
  }
  if (times == 0) fill(i, ownShapes);
}

// The LCD moves its text by itself, with its cursor blinking
void moving(byte i) {
  if (times == 0) {
    lcds[i].clear();
    lcds[i].print("KiSim display stress test");
    lcds[i].setCursor(3, 1);
    lcds[i].print("\xF7 \xF4 \xE0 \xE4 \xDF");
    lcds[i].blink();
  }
  lcds[i].scrollDisplayLeft();
}

struct Test { const char *name; void (*draw)(byte); unsigned int wait; };
const Test TESTS[] = {
  {"every character", characters, 150}, {"flashing", flashing, 250}, {"checkers", checkers, 200},
  {"own shapes", waves, 60}, {"counting", counting, 0}, {"moving", moving, 200},
};

void setup() {
  Serial.begin(115200);
  for (byte i = 0; i < 3; i++) lcds[i].begin(COLUMNS[i], ROWS[i]);
}

void loop() {
  for (const Test &test : TESTS) {
    started = millis();
    for (times = 0; millis() - started < EACH; times++) {
      for (byte i = 0; i < 3; i++) test.draw(i);
      delay(test.wait);
    }
    for (LiquidCrystal &lcd : lcds) {
      lcd.noBlink();
      lcd.clear();
    }
    Serial.print(test.name);
    Serial.print(": ");
    Serial.println(times);
  }
}
