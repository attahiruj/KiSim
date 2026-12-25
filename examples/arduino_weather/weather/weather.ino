// KiSim example: a weather station, on an Arduino Uno with a BME280 on its I2C pins.
// It prints temperature, pressure and humidity each second, and lights the LED on D9 at 3 C or
// below. It needs no extra library. With one, such as Adafruit's for the BME280, a sketch is
// shorter, and runs in KiSim as well.

#include <Wire.h>

const byte SENSOR = 0x76, FROST_LIGHT = 9;

// Each sensor's own constants, by which its raw numbers become real ones
uint16_t T1, P1;
int16_t T2, T3, P2, P3, P4, P5, P6, P7, P8, P9, H2, H4, H5;
uint8_t H1, H3;
int8_t H6;

void write(byte reg, byte value) {
  Wire.beginTransmission(SENSOR);
  Wire.write(reg);
  Wire.write(value);
  Wire.endTransmission();
}

// Ask for registers, from `reg` on. Wire.read() then gives them. False if nothing answers.
bool ask(byte reg, byte count) {
  Wire.beginTransmission(SENSOR);
  Wire.write(reg);
  if (Wire.endTransmission() != 0) return false;
  return Wire.requestFrom(SENSOR, count) == count;
}

uint16_t word16() {
  byte low = Wire.read();
  return low | Wire.read() << 8;
}

void setup() {
  pinMode(FROST_LIGHT, OUTPUT);
  Serial.begin(9600);
  Wire.begin();
  while (!ask(0xD0, 1) || Wire.read() != 0x60) {
    Serial.println("No BME280 found. Is it wired to SDA and SCL, with pull-ups?");
    delay(1000);
  }
  ask(0x88, 26);
  T1 = word16(); T2 = word16(); T3 = word16();
  P1 = word16(); P2 = word16(); P3 = word16(); P4 = word16(); P5 = word16();
  P6 = word16(); P7 = word16(); P8 = word16(); P9 = word16();
  Wire.read();
  H1 = Wire.read();
  ask(0xE1, 7);
  H2 = word16();
  H3 = Wire.read();
  byte a = Wire.read(), b = Wire.read(), c = Wire.read();
  H4 = (int8_t)a * 16 + (b & 15);
  H5 = (int8_t)c * 16 + (b >> 4);
  H6 = Wire.read();
  write(0xF5, 0xA0);  // measure each second
  write(0xF2, 1);     // humidity, once each time
  write(0xF4, 0x27);  // and temperature and pressure, over and over
  delay(20);
  Serial.println("Weather station ready.");
}

void loop() {
  if (!ask(0xF7, 8)) {
    Serial.println("The BME280 does not answer.");
    delay(1000);
    return;
  }
  byte d[8];
  for (byte &x : d) x = Wire.read();
  float rawP = (unsigned long)d[0] << 12 | (unsigned)d[1] << 4 | d[2] >> 4;
  float rawT = (unsigned long)d[3] << 12 | (unsigned)d[4] << 4 | d[5] >> 4;
  float rawH = (unsigned)d[6] << 8 | d[7];

  // The sums in the BME280's datasheet, section 8.1
  float x = rawT / 131072 - T1 / 8192.0;
  float fine = (rawT / 16384 - T1 / 1024.0) * T2 + x * x * T3;
  float celsius = fine / 5120;

  float v = fine / 2 - 64000;
  float w = v * v * P6 / 32768 + v * P5 * 2;
  w = w / 4 + P4 * 65536.0;
  v = (1 + (P3 * v * v / 524288 + P2 * v) / 524288 / 32768) * P1;
  float pascals = (1048576 - rawP - w / 4096) * 6250 / v;
  pascals += (P9 * pascals * pascals / 2147483648.0 + pascals * P8 / 32768 + P7) / 16;

  float h = fine - 76800;
  h = (rawH - (H4 * 64.0 + H5 / 16384.0 * h)) *
      (H2 / 65536.0 * (1 + H6 / 67108864.0 * h * (1 + H3 / 67108864.0 * h)));
  float percent = constrain(h * (1 - H1 * h / 524288), 0, 100);

  digitalWrite(FROST_LIGHT, celsius <= 3);
  Serial.print(celsius, 1);
  Serial.print(" C  ");
  Serial.print(pascals / 100, 0);
  Serial.print(" hPa  ");
  Serial.print(percent, 0);
  Serial.println(celsius <= 3 ? " %  frost!" : " %");
  delay(1000);
}
