# JERRY v3

This is the corrected version of the web controlled sketch with LDR and MPU6050 telemetry. The front and rear sensor assignments follow the corrected physical orientation supplied by the user. Verify every connection against the actual robot before flashing. The 15 cm threshold is a detection threshold; physical stopping distance depends on speed and traction.

## Wiring

| Device | Signal | ESP32 GPIO |
|---|---|---:|
| Motor driver, motor A | ENA (PWM) | 5 |
| Motor driver, motor A | IN1 / IN2 | 18 / 19 |
| Motor driver, motor B | ENB (PWM) | 23 |
| Motor driver, motor B | IN3 / IN4 | 21 / 22 |
| Front HC-SR04 | TRIG / ECHO | 15 / 4 |
| Rear HC-SR04 | TRIG / ECHO | 13 / 14 |
| MPU6050 | SDA / SCL | 26 / 25 |
| LDR divider output | Analog input | 33 |

The `JERRY-v3` forward and backward motor polarity is reversed from the earlier safety firmware, matching the physical drivetrain direction reported by the operator. `/forward` drives motor A IN1 low / IN2 high and motor B IN3 low / IN4 high. `/backward` drives both motors with the opposite polarity. Left and right pivot wiring and commands are unchanged. The front sonar still guards `/forward`, and the rear sonar guards `/backward`.

- Connect both HC-SR04 VCC pins to 5 V and their GND pins to common ground. **Level shift each 5 V ECHO signal to 3.3 V** before connecting it to GPIO 4 or 14. A resistor divider with 1 kΩ from ECHO to the GPIO and 2 kΩ from GPIO to GND gives about 3.3 V.
- Connect MPU6050 VCC to 3.3 V, GND to common ground, and keep I2C pull-ups at 3.3 V. The firmware expects its default I2C address, `0x68` (AD0 low).
- Make the LDR divider from 3.3 V and GND. Its output must stay within 0–3.3 V at GPIO 33.
- Connect the motor driver logic ground and the ESP32 ground together. Power motors from a suitable separate motor supply through the driver; do not power them from an ESP32 GPIO. If using an L298N board, remove its ENA and ENB jumpers so the PWM wires control those pins.
- GPIO 4 and 15 are ESP32 boot strapping pins. If the board fails to boot after sensor wiring, inspect those signal levels at reset.

## Build and use

Copy `include/secrets.example.h` to `include/secrets.h` and enter the Wi-Fi credentials. The secrets file is ignored by Git. Keep the robot still and flat for the MPU6050 calibration at startup.

```bash
pio run
pio run -t upload --upload-port /dev/ttyUSB0
```

The Serial Monitor runs at 115200 baud and prints the robot IP address. Open that IP in a browser. `/getSensorData` reports `null` for a sonar with no valid echo and includes the raw distance and echo pulse duration for diagnosis. Dashboard distances use the median of up to five valid pings; the safety cutoff uses each raw reading immediately on a FreeRTOS task pinned to core 0. The web server and IMU run in the Arduino loop on core 1. The task alternates sensors with a 35 ms gap after each echo wait and never uses a clearance reading older than 180 ms to start or continue motion. Telemetry includes `safetyCore` and each sensor's most recent sample gap. The dashboard is served from flash and never starts another telemetry poll while one is pending.

A valid reading at or below 15 cm immediately disables both motor enables when moving toward that obstacle. A front obstacle blocks forward while allowing backward and turns if the rear sensor is clear; a rear obstacle blocks backward while allowing forward and turns if the front sensor is clear. Turns are blocked when both directions are unsafe. A known close obstacle remains blocked for at least one second and needs three valid readings above 20 cm to clear. One missed echo is tolerated; if the last valid reading is over 180 ms old, that direction blocks. If both sensors show no echo, the robot will not drive. After an automatic stop, issue a new movement command; the robot does not restart by itself.

Dashboard direction buttons are press and hold controls. Release sends STOP. Every movement request has a board enforced lease: 900 ms by default, or `duration_ms=100..5000` for a client that explicitly supplies it. If the web connection stalls, the safety task stops the motors when the lease expires. Dashboard requests include a sequence number so a delayed direction request cannot override a newer STOP. Refreshing the dashboard source requires `python3 build_dashboard.py` before rebuilding the firmware; the generated gzip page is about 2.2 KB.

If the dashboard reports `No echo` and `0 µs`, the ESP32 saw no ECHO pulse. Verify the sensor's 5 V power, shared ground, TRIG and ECHO pins, and both ECHO level shifters. Try a large flat target about 10 cm from the sensor; a hand can give inconsistent reflections. Filtering cannot recover an echo that never reaches the ESP32.

Test the readings with the wheels lifted off the floor before driving. Check that front and rear are not swapped and that each blocked direction cuts both motor outputs.
