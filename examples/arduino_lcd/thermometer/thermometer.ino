// KiSim example: a thermometer, on an Arduino Uno with a LM35 sensor and a 16x2 character LCD.
// It uses LiquidCrystal, which comes with the Arduino IDE.

#include <LiquidCrystal.h>

LiquidCrystal lcd(12, 11, 5, 4, 3, 2);  // RS, E, D4 to D7

// Characters of our own: a thermometer, and bars of one to five columns
byte bulb[8] = {0b00100, 0b01010, 0b01010, 0b01110, 0b01110, 0b11111, 0b11111, 0b01110};

void setup() {
  lcd.begin(16, 2);
  lcd.createChar(0, bulb);
  for (byte wide = 1; wide <= 5; wide++) {
    byte bar[8];
    for (byte &row : bar) row = 0b11111 << (5 - wide) & 0b11111;
    lcd.createChar(wide, bar);
  }
}

void loop() {
  long sum = 0;
  for (byte i = 0; i < 16; i++) sum += analogRead(A0);
  float volts = sum / 16.0 * 5 / 1023;
  float celsius = volts * 100;  // the LM35 gives 10 mV for each degree

  lcd.setCursor(0, 0);
  lcd.write(byte(0));
  lcd.print(' ');
  byte wide = 2 + lcd.print(celsius, 1);
  wide += lcd.print("\xDF" "C");  // 0xDF is the degree sign
  while (wide++ < 16) lcd.print(' ');

  // A bar from 0 to 80 C, a column for each degree
  int columns = constrain(round(celsius), 0, 80);
  lcd.setCursor(0, 1);
  for (byte i = 0; i < 16; i++, columns -= 5) {
    if (columns <= 0) lcd.print(' ');
    else lcd.write(byte(min(columns, 5)));
  }
  delay(250);
}
