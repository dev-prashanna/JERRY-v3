#include <Arduino.h>

// Front HC-SR04: TRIG GPIO4, ECHO GPIO27.
// Rear HC-SR04:  TRIG GPIO15, ECHO GPIO32.
constexpr uint8_t FRONT_TRIG = 4;
constexpr uint8_t FRONT_ECHO = 27;
constexpr uint8_t REAR_TRIG = 15;
constexpr uint8_t REAR_ECHO = 32;
constexpr unsigned long ECHO_TIMEOUT_US = 25000UL;
constexpr float SOUND_CM_PER_US = 0.0343f;

struct SensorPins {
  const char *name;
  uint8_t trigger;
  uint8_t echo;
};

const SensorPins sensors[] = {
  {"FRONT", FRONT_TRIG, FRONT_ECHO},
  {"REAR", REAR_TRIG, REAR_ECHO},
};

void keepMotorsStopped() {
  constexpr uint8_t motorPins[] = {5, 23, 18, 19, 21, 22};
  for (uint8_t pin : motorPins) {
    digitalWrite(pin, LOW);
    pinMode(pin, OUTPUT);
  }
}

void sampleSensor(const SensorPins &sensor) {
  digitalWrite(sensor.trigger, LOW);
  delayMicroseconds(3);
  digitalWrite(sensor.trigger, HIGH);
  delayMicroseconds(10);
  digitalWrite(sensor.trigger, LOW);

  const unsigned long echoUs = pulseIn(sensor.echo, HIGH, ECHO_TIMEOUT_US);
  Serial.printf("%s trig_gpio=%u echo_gpio=%u echo_us=%lu",
                sensor.name, sensor.trigger, sensor.echo, echoUs);
  if (echoUs == 0) {
    Serial.println(" distance_cm=NO_ECHO");
    return;
  }

  const float distanceCm = echoUs * SOUND_CM_PER_US / 2.0f;
  Serial.printf(" distance_cm=%.2f\n", distanceCm);
}

void setup() {
  keepMotorsStopped();
  for (const SensorPins &sensor : sensors) {
    digitalWrite(sensor.trigger, LOW);
    pinMode(sensor.trigger, OUTPUT);
    pinMode(sensor.echo, INPUT);
  }

  Serial.begin(115200);
  delay(500);
  Serial.println("ESP32 ultrasonic sensor-only diagnostic");
  Serial.println("Motors held disabled. Serial Monitor: 115200 baud.");
  Serial.printf("Echo timeout: %lu us; range ceiling about %.0f cm.\n",
                ECHO_TIMEOUT_US,
                ECHO_TIMEOUT_US * SOUND_CM_PER_US / 2.0f);
}

void loop() {
  for (const SensorPins &sensor : sensors) {
    sampleSensor(sensor);
    // Leave quiet time between sonar pings to reduce acoustic crosstalk.
    delay(70);
  }
}
