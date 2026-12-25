// Uses an Uno's I2C, SPI and serial ports, for tests/library/mcus/test_buses.py. Type a letter.
#include <Wire.h>
#include <SPI.h>
byte line[32];

void show(const byte *data, int count) {
  for (int i = 0; i < count; i++) { if (data[i] < 16) Serial.print('0'); Serial.print(data[i], HEX); }
  Serial.println();
}
void setup() {
  pinMode(10, OUTPUT); digitalWrite(10, HIGH);
  Serial.begin(9600);
  Wire.begin();
  SPI.begin();
  Serial.println("ready");
}
void loop() {
  if (!Serial.available()) return;
  char c = Serial.read();
  if (c == 's') {                       // scan the bus
    for (byte a = 8; a < 120; a++) {
      Wire.beginTransmission(a);
      if (Wire.endTransmission() == 0) { Serial.print(a, HEX); Serial.print(' '); }
    }
    Serial.println();
  } else if (c == 'n') {                // what a missing device gives
    Wire.beginTransmission(0x20);
    Serial.println(Wire.endTransmission());
  } else if (c == 't' || c == 'T') {    // a TMP102's temperature, at 100 or 400 kHz
    Wire.setClock(c == 'T' ? 400000 : 100000);
    Wire.beginTransmission(0x48); Wire.write(0); Wire.endTransmission(false);
    Wire.requestFrom(0x48, 2);
    int n = 0; while (Wire.available()) line[n++] = Wire.read();
    show(line, n);
  } else if (c >= '0' && c <= '3') {    // a BME280's number, in this SPI mode, at 8 MHz to 1 MHz
    SPI.beginTransaction(SPISettings(8000000 >> (c - '0'), MSBFIRST, c == '3' ? SPI_MODE3 : SPI_MODE0));
    digitalWrite(10, LOW);
    SPI.transfer(0xD0); line[0] = SPI.transfer(0);
    digitalWrite(10, HIGH);
    SPI.endTransaction();
    show(line, 1);
  } else if (c == 'l') {                // an echo through a wire from MOSI to MISO, both bit orders
    SPI.beginTransaction(SPISettings(4000000, LSBFIRST, SPI_MODE1));
    line[0] = SPI.transfer(0xA7); line[1] = SPI.transfer(0x01);
    SPI.endTransaction();
    SPI.beginTransaction(SPISettings(125000, MSBFIRST, SPI_MODE2));
    line[2] = SPI.transfer(0xA7);
    SPI.endTransaction();
    show(line, 3);
  } else Serial.write(c);
}
