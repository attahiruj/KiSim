// Exercises what KiSim's microcontrollers must get right, for tests/library/mcus.
void setup() {
  Serial.begin(115200);
  pinMode(13, OUTPUT);             // square wave from loop()
  pinMode(2, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(3), []() { digitalWrite(8, digitalRead(3)); }, CHANGE);
  pinMode(8, OUTPUT);              // copies D3, by interrupt
  analogWrite(9, 64);              // PWM, a quarter high, 490 Hz
  pinMode(4, OUTPUT);
  pinMode(5, INPUT_PULLUP);
  digitalWrite(4, LOW);            // wired to D5: read back at once, as a keypad scan does
  int low = digitalRead(5);
  digitalWrite(4, HIGH);
  int high = digitalRead(5);
  Serial.print("hello "); Serial.print(low); Serial.println(high);
}
void loop() {
  static unsigned long next = 0;
  if (micros() >= next) { next += 1000; digitalWrite(13, !digitalRead(13)); }
  if (Serial.available()) {
    char c = Serial.read();
    if (c == 'a') Serial.println(analogRead(A0));
    else if (c == 'b') Serial.println(digitalRead(2));
    else if (c == 't') Serial.println(millis());
    else if (c == 'x') { asm("jmp 0x7f00"); }
    else Serial.write(c + 1);
  }
}
