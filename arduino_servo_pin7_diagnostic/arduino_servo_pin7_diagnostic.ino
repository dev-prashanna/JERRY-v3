#include <Servo.h>

Servo servo;

void setup() {
  servo.attach(7);
  servo.write(90);
  delay(750);
  servo.detach();
}

void loop() {}
