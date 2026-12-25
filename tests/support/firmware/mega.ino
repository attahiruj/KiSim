// An ATmega2560: each serial port says its number, port 1 answers what it hears, a TMP102 on its
// I2C pins is read, and PL0 and PF0 (as A0) are used.
#include <Wire.h>
void setup() {
  Serial.begin(115200); Serial1.begin(9600); Serial2.begin(19200); Serial3.begin(38400);
  DDRL |= 1;
  Serial.print("zero"); Serial1.print("one"); Serial2.print("two"); Serial3.print("three");
  Wire.begin();
  Wire.beginTransmission(0x48); Wire.write(0); Wire.endTransmission(false);
  Wire.requestFrom(0x48, 1);
  Serial.print(' '); Serial.print(Wire.read()); Serial.print(' '); Serial.println(analogRead(A0));
}
void loop() {
  PINL = 1; delay(1);
  if (Serial1.available()) Serial1.write(Serial1.read() + 1);
}
