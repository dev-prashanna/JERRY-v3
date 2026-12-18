#!/usr/bin/env python3
"""Read an Arduino's serial output without sending commands."""
import argparse
import json
from pathlib import Path
import time

import serial


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', default='/dev/ttyACM0')
    parser.add_argument('--baud', type=int, nargs='+', default=[9600, 115200])
    parser.add_argument('--seconds', type=float, default=6)
    args = parser.parse_args()
    result = []
    for baud in args.baud:
        print(f'Reading {args.port} at {baud} baud', flush=True)
        with serial.Serial(args.port, baud, timeout=.4, exclusive=True) as connection:
            # An Uno may reset on serial-open; allow its bootloader to finish.
            time.sleep(2)
            connection.reset_input_buffer()
            until = time.monotonic() + args.seconds
            lines = []
            while time.monotonic() < until:
                raw = connection.readline(256)
                if raw:
                    line = raw.decode('utf-8', errors='replace').strip()
                    if line:
                        lines.append(line)
                        if len(lines) <= 30:
                            print(line, flush=True)
            result.append({'port': args.port, 'baud': baud, 'lines': lines,
                           'captured_at_local': time.strftime('%Y-%m-%dT%H:%M:%S%z')})
    target = Path(__file__).resolve().parent / 'serial_readings.json'
    target.write_text(json.dumps(result, indent=2))
    print(f'Saved {target}', flush=True)


if __name__ == '__main__':
    main()
