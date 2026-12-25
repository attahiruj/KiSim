// KiSim example: a stress test for displays on I2C, on an Arduino Uno: a character LCD with a
// backpack at 0x27, and an OLED at 0x3C, on one bus. With pin 2 open they are a 16x2 and a 128x64,
// and with it on ground a 20x4 and a 128x32. It uses "Adafruit SSD1306" and "LiquidCrystal I2C",
// both from the Arduino IDE's Library Manager. The serial monitor tells how many times each test
// drew the screens.

#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <LiquidCrystal_I2C.h>

const byte SMALL = 2;  // the pin that says which displays
const unsigned long EACH = 3000;  // milliseconds for each test

struct Test { const char *name; void (*draw)(); unsigned int wait; bool sends; };

Adafruit_SSD1306 *oled;
LiquidCrystal_I2C *lcd;
byte columns, rows, high;
unsigned long started;
unsigned int times;

// As much text as goes on it
void text() {
  oled->clearDisplay();
  oled->setCursor(0, 0);
  for (int i = 0; i < 21 * (high / 8); i++) oled->write(33 + (i + times * 21) % 94);
}

// Half of all pixels, none beside another, then the other half
void checkers() {
  oled->clearDisplay();
  for (byte y = 0; y < high; y++) {
    for (byte x = (y + times) % 2; x < 128; x += 2) oled->drawPixel(x, y, SSD1306_WHITE);
  }
}

void flashing() {
  oled->clearDisplay();
  if (times % 2) oled->fillRect(0, 0, 128, high, SSD1306_WHITE);
}

// Lines from a corner that turns, and a ball that bounces
void lines() {
  oled->clearDisplay();
  for (byte x = 0; x < 128; x += 8) oled->drawLine(x, 0, 127 - x, high - 1, SSD1306_WHITE);
  int x = times * 5 % 220, y = times * 3 % (2 * high - 20);
  oled->fillCircle(9 + (x > 110 ? 220 - x : x), 9 + (y > high - 20 ? 2 * high - 20 - y : y) % high,
                   8, SSD1306_INVERSE);
}

// The OLED moves the picture by itself, and only its brightness is sent
void fading() {
  if (times == 0) {
    oled->clearDisplay();
    oled->setTextSize(2);
    oled->setCursor(16, high / 2 - 8);
    oled->print("KiSim :)");
    oled->setTextSize(1);
    oled->display();
    oled->startscrollleft(0, 7);
  }
  oled->ssd1306_command(SSD1306_SETCONTRAST);
  oled->ssd1306_command(times * 16);
}

const Test TESTS[] = {
  {"text", text, 100, true}, {"checkers", checkers, 150, true}, {"flashing", flashing, 200, true},
  {"lines", lines, 0, true}, {"fading", fading, 100, false},
};

// The LCD tells which test it is, how far that is, and fills up with characters
void tell(const Test &test) {
  lcd->setCursor(0, 0);
  lcd->print(test.name);
  lcd->setCursor(columns - 5, 0);
  lcd->print(times);
  for (byte row = 1; row < rows; row++) {
    lcd->setCursor(times % columns, row);
    lcd->write(row == 1 ? 0xFF : 0x20 + times % 0x5F);
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(SMALL, INPUT_PULLUP);
  bool small = digitalRead(SMALL) == LOW;
  columns = small ? 20 : 16;
  rows = small ? 4 : 2;
  high = small ? 32 : 64;
  lcd = new LiquidCrystal_I2C(0x27, columns, rows);
  lcd->init();
  lcd->backlight();
  oled = new Adafruit_SSD1306(128, high, &Wire, -1);
  if (!oled->begin(SSD1306_SWITCHCAPVCC, 0x3C)) {
    lcd->print("No memory");
    while (true) {}
  }
  oled->setTextColor(SSD1306_WHITE);
}

void loop() {
  for (const Test &test : TESTS) {
    lcd->clear();
    started = millis();
    for (times = 0; millis() - started < EACH; times++) {
      test.draw();
      if (test.sends) oled->display();
      tell(test);
      delay(test.wait);
    }
    oled->stopscroll();
    oled->ssd1306_command(SSD1306_SETCONTRAST);
    oled->ssd1306_command(0xCF);
    Serial.print(test.name);
    Serial.print(": ");
    Serial.println(times);
  }
}
