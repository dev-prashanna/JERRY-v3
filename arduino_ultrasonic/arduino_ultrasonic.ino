// HC-SR04-style ultrasonic measurement on an Arduino Uno.
// Wiring supplied by the user: TRIG D7, ECHO D8.
constexpr uint8_t TRIG_PIN = 7;
constexpr uint8_t ECHO_PIN = 8;
constexpr unsigned long ECHO_TIMEOUT_US = 30000UL;

void setup() {
  pinMode(TRIG_PIN, OUTPUT);
  digitalWrite(TRIG_PIN, LOW);
  pinMode(ECHO_PIN, INPUT);
  Serial.begin(9600);
}

void loop() {
  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(3);
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);

  const unsigned long echoUs = pulseIn(ECHO_PIN, HIGH, ECHO_TIMEOUT_US);
  // Round-trip flight time; speed of sound approximated as 343 m/s.
  const float distanceCm = echoUs * 0.0343f / 2.0f;
  const bool valid = echoUs > 0 && distanceCm >= 2.0f && distanceCm <= 400.0f;
  Serial.print(F("{\"trig_pin\":7,\"echo_pin\":8,\"echo_us\":"));
  Serial.print(echoUs);
  Serial.print(F(",\"distance_cm\":"));
  if (valid) Serial.print(distanceCm, 2);
  else Serial.print(F("null"));
  Serial.print(F(",\"status\":\""));
  if (valid) Serial.print(F("ok"));
  else if (echoUs == 0) Serial.print(F("no_echo"));
  else Serial.print(F("out_of_range"));
  Serial.println(F("\"}"));
  delay(200);
}
