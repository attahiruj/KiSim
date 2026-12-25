// KiSim example: a voltmeter that draws, on an Arduino Uno with a potentiometer and an OLED display.
// It uses Adafruit's SSD1306 and GFX libraries: install "Adafruit SSD1306" in the Arduino IDE's
// Library Manager, which brings the other along.

#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>

const byte FIRST = 20, BOTTOM = 63;  // the graph's top and bottom lines
Adafruit_SSD1306 display(128, 64, &Wire, -1);
byte history[128];  // a line of the screen for each column, the newest last

void setup() {
  Serial.begin(9600);
  if (!display.begin(SSD1306_SWITCHCAPVCC, 0x3C)) {
    Serial.println("No memory for the display.");
    while (true) {}
  }
  display.setTextColor(SSD1306_WHITE);
  memset(history, BOTTOM, sizeof history);
}

void loop() {
  int reading = analogRead(A0);
  memmove(history, history + 2, sizeof history - 2);
  history[127] = history[126] = map(reading, 0, 1023, BOTTOM, FIRST);

  display.clearDisplay();
  display.setTextSize(2);
  display.setCursor(0, 0);
  display.print(reading * 5.0 / 1023, 2);
  display.print(" V");
  display.drawRect(76, 2, 52, 11, SSD1306_WHITE);
  display.fillRect(78, 4, map(reading, 0, 1023, 0, 48), 7, SSD1306_WHITE);
  for (byte x = 0; x < 128; x += 4) display.drawPixel(x, (FIRST + BOTTOM) / 2, SSD1306_WHITE);
  for (byte x = 1; x < 128; x++) {
    display.drawLine(x - 1, history[x - 1], x, history[x], SSD1306_WHITE);
  }
  display.display();
  delay(50);
}
