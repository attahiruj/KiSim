// Adds one to each character it hears and sends it on, at 115200 baud.
void setup(){ Serial.begin(115200); }
void loop(){ if(Serial.available()) Serial.write(Serial.read()+1); }
