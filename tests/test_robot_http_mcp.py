"""Direct MCP tool behavior against a fake board; no physical motor commands."""
import asyncio

import robot_http_mcp as server
from robot_http import SensorValues


class FakeRobot:
    base_url = 'http://fake-board'

    def __init__(self):
        self.calls = []

    def sensors(self):
        self.calls.append('sensors')
        return SensorValues(123, 1.5, -2.0, 3.0)

    def set_speed(self, motor, pwm):
        self.calls.append(f'speed{motor}:{pwm}')
        return f'Speed{motor} set to {pwm}'

    def start(self, direction):
        self.calls.append(direction)
        return 'Turning Right'

    def stop(self):
        self.calls.append('stop')
        return 'Car Stopped'


def test_mcp_reads_and_bounded_move_stops(monkeypatch):
    asyncio.run(_reads_and_move(monkeypatch))


async def _reads_and_move(monkeypatch):
    board = FakeRobot()
    monkeypatch.setattr(server, 'robot', board)
    reading = await server.read_sensors()
    assert reading['sensors'] == {'ldr_value': 123, 'pitch': 1.5, 'roll': -2.0, 'yaw': 3.0}
    result = await server.move('right', .05, 170)
    assert result['stop_ack'] == 'Car Stopped'
    assert board.calls == ['sensors', 'speed1:170', 'speed2:170', 'right', 'stop']


def test_stop_preempts_active_move(monkeypatch):
    asyncio.run(_stop_preempts(monkeypatch))


async def _stop_preempts(monkeypatch):
    board = FakeRobot()
    monkeypatch.setattr(server, 'robot', board)
    task = asyncio.create_task(server.move('right', 2., 150))
    for _ in range(100):
        if 'right' in board.calls:
            break
        await asyncio.sleep(.01)
    assert 'right' in board.calls
    response = await server.stop()
    result = await asyncio.wait_for(task, 1)
    assert response['stop_ack'] == result['stop_ack'] == 'Car Stopped'
    assert board.calls.count('stop') >= 1
