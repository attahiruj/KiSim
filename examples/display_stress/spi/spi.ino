// KiSim example: a stress test for a bare OLED panel on SPI, on an ATmega328P at 3.3 V and 8 MHz. It
// uses "Adafruit SSD1306", from the Arduino IDE's Library Manager. The serial output, on PD1, tells
// how many times each test drew the screen.

#include <SPI.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>

const byte RES = 8, DC = 9, CS = 10;  // PB0 to PB2. Its clock and data are on PB5 and PB3
const unsigned long EACH = 3000;  // milliseconds for each test

Adafruit_SSD1306 oled(128, 64, &SPI, DC, RES, CS);
unsigned long started;
unsigned int times;

// A cube that turns
void cube() {
  int x[8], y[8];
  float turn = times * 0.12, c = cos(turn), s = sin(turn);
  for (byte i = 0; i < 8; i++) {
    float a = i & 1 ? 1 : -1, b = i & 2 ? 1 : -1, d = i & 4 ? 1 : -1;
    float across = a * c - d * s, away = a * s + d * c;
    float down = b * 0.9 - away * 0.35, size = 78 / (4 + away);
    x[i] = 64 + across * size;
    y[i] = 32 + down * size;
  }
  oled.clearDisplay();
  for (byte i = 0; i < 8; i++) {
    for (byte bit = 1; bit < 8; bit <<= 1) {
      if (!(i & bit)) oled.drawLine(x[i], y[i], x[i | bit], y[i | bit], SSD1306_WHITE);
    }
  }
  oled.setCursor(0, 0);
  oled.print(times);
}

// Noise: about a pixel in four, at random
void noise() {
  byte *memory = oled.getBuffer();
  for (int i = 0; i < 1024; i++) memory[i] = random(256) & random(256);
}

// Stripes that move, one pixel on and one off
void stripes() {
  byte *memory = oled.getBuffer();
  for (int i = 0; i < 1024; i++) {
    memory[i] = i % 128 < 64 ? (times % 2 ? 0x55 : 0xAA) : ((i + times) % 2 ? 0xFF : 0);
  }
}

// Boxes in boxes, growing
void boxes() {
  oled.clearDisplay();
  for (byte i = times % 4; i < 32; i += 4) {
    oled.drawRect(2 * i, i, 128 - 4 * i, 64 - 2 * i, SSD1306_WHITE);
  }
}

struct Test { const char *name; void (*draw)(); unsigned int wait; };
const Test TESTS[] = {
  {"cube", cube, 0}, {"noise", noise, 100}, {"stripes", stripes, 150}, {"boxes", boxes, 60},
};

void setup() {
  Serial.begin(38400);
  if (!oled.begin(SSD1306_SWITCHCAPVCC)) {
    Serial.println("No memory for the display.");
    while (true) {}
  }
  oled.setTextColor(SSD1306_WHITE);
}

void loop() {
  for (const Test &test : TESTS) {
    started = millis();
    for (times = 0; millis() - started < EACH; times++) {
      test.draw();
      oled.display();
      delay(test.wait);
    }
    Serial.print(test.name);
    Serial.print(": ");
    Serial.println(times);
  }
}
