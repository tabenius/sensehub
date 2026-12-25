"""Local qtest GPIO control for the SenseHub classic-ESP32 QEMU overlay."""
import argparse
import json
import math
from pathlib import Path
import re
import socket
import sys
import time

VALID_PINS = frozenset(range(20)) | {21, 22, 23, 25, 26, 27} | frozenset(range(32, 40))
GPIO_BASE = 0x3FF44000
DEFAULT_DEVICE = "/machine/soc/gpio"


def validate_pin(pin, level):
    if type(pin) is not int or pin not in VALID_PINS:
        raise ValueError("pin must be a valid classic ESP32 GPIO number")
    if type(level) is not int or level not in (0, 1):
        raise ValueError("level must be integer 0 or 1")


def validate_trace(trace):
    if not isinstance(trace, list) or not 1 <= len(trace) <= 10000:
        raise ValueError("trace must contain 1..10000 transitions")
    previous = 0
    for event in trace:
        if not isinstance(event, dict) or set(event) != {"at_ms", "pin", "level"}:
            raise ValueError("each transition needs exactly at_ms, pin, level")
        validate_pin(event["pin"], event["level"])
        at = event["at_ms"]
        if type(at) not in (float, int) or not math.isfinite(at) or not previous <= at <= 3600000:
            raise ValueError("at_ms must be finite, ordered and within one hour")
        previous = at
    return trace


class QTest:
    def __init__(self, path, device=DEFAULT_DEVICE, timeout=5, emit=None):
        if not re.fullmatch(r"/[A-Za-z0-9_./-]+", device):
            raise ValueError("invalid QOM device path")
        self.device = device
        self.emit = emit or (lambda event: None)
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.socket.settimeout(timeout)
            self.socket.connect(str(path))
            self.reader = self.socket.makefile("rb")
        except BaseException:
            self.socket.close()
            raise

    def close(self):
        self.reader.close()
        self.socket.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def receive(self):
        line = self.reader.readline(4097)
        if not line:
            raise ConnectionError("QEMU closed the qtest connection")
        if len(line) > 4096 or not line.endswith(b"\n"):
            raise ConnectionError("overlong or incomplete qtest response")
        line = line.decode("ascii").strip()
        match = re.fullmatch(r"IRQ (raise|lower) (\d+)", line)
        if match:
            number = int(match[2])
            if number >= 80:
                raise ConnectionError("unexpected GPIO line; wrong QEMU model?")
            self.emit({"type": "transition", "pin": number % 40,
                       "signal": "level" if number < 40 else "enable",
                       "value": int(match[1] == "raise"),
                       "observed_ns": time.monotonic_ns(), "clock": "host-monotonic"})
            return None
        return line

    def command(self, command):
        self.socket.sendall((command + "\n").encode("ascii"))
        while True:
            response = self.receive()
            if response is None:
                continue
            if response != "OK" and not response.startswith("OK "):
                raise ConnectionError(f"qtest refused command: {response}")
            return response[2:].strip()

    def drive(self, pin, level):
        validate_pin(pin, level)
        self.command(f"set_irq_in {self.device} unnamed-gpio-in {pin} {level}")

    def snapshot(self):
        def bank(low, high):
            return int(self.command(f"readl {GPIO_BASE + low:#x}"), 16) | (
                int(self.command(f"readl {GPIO_BASE + high:#x}"), 16) << 32)
        return {"type": "snapshot", "input": bank(0x3c, 0x40),
                "output": bank(0x04, 0x10), "enable": bank(0x20, 0x2c),
                "observed_ns": time.monotonic_ns(), "clock": "host-monotonic"}

    def intercept(self):
        self.command(f"irq_intercept_out {self.device}")

    def watch(self):
        # No outstanding command: safe to switch to an unbounded observation wait.
        self.socket.settimeout(None)
        while True:
            response = self.receive()
            if response is not None:
                raise ConnectionError(f"unexpected qtest response: {response}")

    def replay(self, trace, sleep=time.sleep, clock=time.monotonic):
        validate_trace(trace)  # Validate the ENTIRE trace before changing any pin.
        start = clock()
        for event in trace:
            sleep(max(0, start + event["at_ms"] / 1000 - clock()))
            self.drive(event["pin"], event["level"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", required=True, type=Path)
    parser.add_argument("--device", default=DEFAULT_DEVICE)
    commands = parser.add_subparsers(dest="action", required=True)
    drive = commands.add_parser("drive", help="set an externally driven input level")
    drive.add_argument("pin", type=int)
    drive.add_argument("level", type=int, choices=(0, 1))
    commands.add_parser("read", help="read GPIO register snapshot (not atomic)")
    commands.add_parser("watch", help="emit output/enable changes as JSONL")
    replay = commands.add_parser("replay", help="apply a JSON input trace, wall-clock paced")
    replay.add_argument("trace", type=Path)
    args = parser.parse_args()

    def emit(event):
        print(json.dumps(event), flush=True)

    try:
        trace = None
        if args.action == "drive":
            validate_pin(args.pin, args.level)
        if args.action == "replay":
            if args.trace.stat().st_size > 1024 * 1024:
                raise ValueError("trace exceeds 1 MiB")
            trace = validate_trace(json.loads(args.trace.read_text()))
        with QTest(args.socket, args.device, emit=emit) as client:
            if args.action == "drive":
                client.drive(args.pin, args.level)
            elif args.action == "read":
                emit(client.snapshot())
            else:
                client.intercept()
                emit(client.snapshot())
                if args.action == "watch":
                    client.watch()
                else:
                    client.replay(trace)
                    emit(client.snapshot())
    except KeyboardInterrupt:
        return 0
    except (ValueError, OSError, ConnectionError) as exc:
        parser.exit(1, f"GPIO control failed: {exc}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
