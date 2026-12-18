#include <Servo.h>

Servo servo;
const int positions[] = {60, 75, 90, 105, 120, 105, 90, 75};

void setup() {
  servo.attach(7);
  servo.write(90);
  delay(1000);
}

void loop() {
  for (unsigned int i = 0; i < sizeof(positions) / sizeof(positions[0]); ++i) {
    servo.write(positions[i]);
    delay(700);
  }
}
