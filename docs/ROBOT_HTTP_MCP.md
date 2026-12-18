# Codex control for robot.main.cpp

`vbmd_http_robot` exposes the webserver in `robot.main.cpp` as direct Codex tools. It is separate from the existing `esp32_robot` MCP server, which expects different firmware and ultrasonic fields.

The server is registered on this machine as `vbmd_http_robot` with `VBMD_ROBOT_URL=http://192.168.1.89`. Start a new Codex session or reload MCP connections to use its tools. If DHCP changes the board address, update the `VBMD_ROBOT_URL` setting in the Codex MCP configuration and reload the connection. The launcher is [`run_robot_http_mcp.sh`](../run_robot_http_mcp.sh).

| Tool | Action |
|---|---|
| `read_sensors()` | One live `ldr_value`, `pitch`, `roll`, `yaw` snapshot |
| `watch_sensors(duration_s=5, interval_s=0.8)` | Bounded series of sensor snapshots |
| `set_pwm(pwm_a, pwm_b=None)` | Configure both motor PWM channels without movement |
| `move(direction, duration_s=0.5, pwm_a=200, pwm_b=None)` | Configure PWM, move for at most 10 seconds, then request STOP. The MCP swaps forward/backward route names for the installed chassis wiring. |
| `stop()` | Send STOP independently of a running move tool |
| `get_status()` | Report this MCP process's command history; board motor state is unavailable |

The firmware updates sensor values about every 800 ms. Its yaw value integrates gyroscope readings and drifts; it is not an absolute heading. The firmware has no motor watchdog or motor-state endpoint. An HTTP acknowledgement confirms that a handler replied, not that the wheels moved or physically stopped. If a host or network failure prevents STOP, the motors may continue running. Movement is only sent when explicitly requested by the operator.

For a direct one-shot CLI, use `robot_http.py`. For an interactive terminal session, use `robot_live_control.py`.
