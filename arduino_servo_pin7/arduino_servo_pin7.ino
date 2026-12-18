#include <Servo.h>

Servo servo;
int angle = 45;
int step = 1;

void setup() {
  servo.attach(7);
  servo.write(angle);
}

void loop() {
  servo.write(angle);
  angle += step;
  if (angle >= 135 || angle <= 45) {
    step = -step;
  }
  delay(20);
}
