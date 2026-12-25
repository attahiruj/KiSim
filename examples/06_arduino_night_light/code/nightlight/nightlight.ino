// KiSim example: a night light with a dimmer, on an Arduino Uno.
// The photoresistor on A0 sets how bright the LED on D9 is. The button on D2 turns the
// light off and on again. The board tells what it does on the serial port.

const int SENSOR = A0, LIGHT = 9, BUTTON = 2;

bool enabled = true;
bool wasPressed = false;
unsigned long reported = 0;

void setup() {
  pinMode(LIGHT, OUTPUT);
  pinMode(LED_BUILTIN, OUTPUT);
  pinMode(BUTTON, INPUT_PULLUP);
  Serial.begin(9600);
  Serial.println("Night light ready. Type + or - for on or off.");
}

void loop() {
  bool pressed = digitalRead(BUTTON) == LOW;
  if (pressed && !wasPressed) enabled = !enabled;
  wasPressed = pressed;

  if (Serial.available()) {
    char typed = Serial.read();
    if (typed == '+') enabled = true;
    if (typed == '-') enabled = false;
  }

  int dark = analogRead(SENSOR);  // more volts in the dark
  int level = enabled ? constrain(map(dark, 300, 900, 0, 255), 0, 255) : 0;
  analogWrite(LIGHT, level);
  digitalWrite(LED_BUILTIN, enabled);

  if (millis() - reported >= 500) {
    reported = millis();
    Serial.print("sensor ");
    Serial.print(dark);
    Serial.print("  light ");
    Serial.println(level);
  }
  delay(10);
}
