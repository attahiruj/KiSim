// KiSim example: five sensors on an Arduino Uno, their readings on an OLED, and a night light.
// It uses "Adafruit SSD1306" and "Adafruit BME280 Library", from the Arduino IDE's Library Manager.
// The display's picture takes half of the Uno's 2 KB of memory, so there is little room to spare:
// the usual DHT library no longer fits, and readDht() does its work.

#include <Adafruit_BME280.h>
#include <Adafruit_SSD1306.h>

const int LIGHT = A0, LM35 = A1, NTC = A2;
const int DHT_DATA = 2, BUTTON = 4, LAMP = 9;

Adafruit_SSD1306 display(128, 64, &Wire, -1);
Adafruit_BME280 bme;

bool enabled = true, wasPressed = false, found = false;
byte dhtHumidity = 0, dhtCelsius = 0;
unsigned long shown = 0, asked = 0;

float lm35() {
  return analogRead(LM35) * 500.0 / 1024;  // 10 mV for each degree
}

float thermistor() {
  // 10k to 5 V above it, and 10k itself at 25 C, with B = 3950
  float ratio = analogRead(NTC) / 1024.0;
  float kelvin = 1 / (1 / 298.15 + log(ratio / (1 - ratio)) / 3950);
  return kelvin - 273.15;
}

// Hold the wire low to ask, then time the 40 high pulses of the answer: short is 0, long is 1.
void readDht() {
  byte data[5] = {0};
  pinMode(DHT_DATA, OUTPUT);
  digitalWrite(DHT_DATA, LOW);
  delay(20);
  pinMode(DHT_DATA, INPUT_PULLUP);
  pulseIn(DHT_DATA, HIGH, 1000);  // its hello
  for (byte i = 0; i < 40; i++) {
    unsigned long high = pulseIn(DHT_DATA, HIGH, 1000);
    if (high == 0) return;  // no answer
    data[i / 8] = data[i / 8] << 1 | (high > 45);
  }
  if (byte(data[0] + data[1] + data[2] + data[3]) != data[4]) return;
  dhtHumidity = data[0];
  dhtCelsius = data[2];
}

int lamp() {
  int dark = analogRead(LIGHT);  // more volts in the dark
  return enabled ? constrain(map(dark, 300, 900, 0, 255), 0, 255) : 0;
}

void draw(float celsius, int level) {
  display.clearDisplay();
  display.setTextSize(2);
  display.setCursor(0, 0);
  display.print(celsius, 1);
  display.print(F(" C"));
  display.setTextSize(1);
  display.setCursor(86, 0);
  display.print(bme.readHumidity(), 0);
  display.print(F(" %"));
  display.setCursor(86, 8);
  display.print(bme.readPressure() / 100, 0);
  display.print(F("hPa"));
  display.drawFastHLine(0, 18, 128, SSD1306_WHITE);

  display.setCursor(0, 22);
  display.print(F("DHT11  "));
  display.print(dhtCelsius);
  display.print(F(" C  "));
  display.print(dhtHumidity);
  display.print(F(" %"));
  display.setCursor(0, 32);
  display.print(F("LM35   "));
  display.print(lm35(), 1);
  display.print(F(" C"));
  display.setCursor(0, 42);
  display.print(F("NTC    "));
  display.print(thermistor(), 1);
  display.print(F(" C"));

  display.setCursor(0, 55);
  if (celsius <= 3) {
    display.fillRect(0, 53, 128, 11, SSD1306_WHITE);
    display.setTextColor(SSD1306_BLACK);
    display.print(F(" FROST!"));
    display.setTextColor(SSD1306_WHITE);
  } else {
    display.print(enabled ? F("Lamp") : F("Lamp off"));
    if (enabled) {
      display.drawRect(42, 54, 86, 9, SSD1306_WHITE);
      display.fillRect(44, 56, level * 82L / 255, 5, SSD1306_WHITE);
    }
  }
  // Sending the picture takes a while, so only a new one is sent
  static unsigned int last = 0;
  unsigned int sum = 1;
  const byte *picture = display.getBuffer();
  for (int i = 0; i < 1024; i++) sum = (sum << 5) + sum + picture[i];
  if (sum != last) display.display();
  last = sum;
}

void setup() {
  pinMode(BUTTON, INPUT_PULLUP);
  Serial.begin(9600);
  display.begin(SSD1306_SWITCHCAPVCC, 0x3C);
  display.setTextColor(SSD1306_WHITE);
  found = bme.begin(0x76);
  delay(1000);  // the DHT11 takes a second to wake up
  readDht();
  Serial.println(found ? F("Ready.") : F("No BME280 found. Is it wired to SDA and SCL?"));
}

void loop() {
  bool pressed = digitalRead(BUTTON) == LOW;
  if (pressed && !wasPressed) enabled = !enabled;
  wasPressed = pressed;

  int level = lamp();
  analogWrite(LAMP, level);

  if (millis() - shown >= 250) {
    shown = millis();
    float celsius = bme.readTemperature();
    draw(celsius, level);
  }
  if (millis() - asked >= 2000) {  // a DHT11 needs a rest between readings
    asked = millis();
    readDht();
    Serial.print(bme.readTemperature(), 1);
    Serial.println(F(" C"));
  }
  delay(10);
}
