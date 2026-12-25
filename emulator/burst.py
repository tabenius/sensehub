"""Bounded, framed baseband GPIO bursts. Digital simulation only; no RF modulation."""
import argparse
import binascii
from collections import deque
import json
from pathlib import Path
import struct

from gpio import validate_pin, validate_trace

MAX_PAYLOAD = 4096


def pack(payload, sequence):
    if not isinstance(payload, bytes) or len(payload) > MAX_PAYLOAD:
        raise ValueError("payload must be bytes, at most 4096")
    if type(sequence) is not int or not 0 <= sequence <= 65535:
        raise ValueError("sequence must be uint16")
    body = b"SB\x01" + struct.pack(">HH", sequence, len(payload)) + payload
    return body + struct.pack(">H", binascii.crc_hqx(body, 0xffff))


def unpack(frame):
    if len(frame) < 9 or frame[:3] != b"SB\x01":
        raise ValueError("invalid baseband frame header")
    sequence, size = struct.unpack(">HH", frame[3:7])
    if size > MAX_PAYLOAD or len(frame) != size + 9:
        raise ValueError("invalid baseband frame length")
    if binascii.crc_hqx(frame[:-2], 0xffff) != int.from_bytes(frame[-2:], "big"):
        raise ValueError("baseband CRC mismatch")
    return sequence, frame[7:-2]


class BurstQueue:
    """Explicit backpressure: overflow refuses, never drops an older burst."""
    def __init__(self, max_bytes=16384, max_frames=16):
        if type(max_bytes) is not int or type(max_frames) is not int or min(max_bytes, max_frames) < 1:
            raise ValueError("queue limits must be positive integers")
        self.max_bytes, self.max_frames = max_bytes, max_frames
        self.frames = deque()
        self.bytes_pending = 0
        self.sequence = 0

    def enqueue(self, payload):
        frame = pack(payload, self.sequence)
        if len(self.frames) >= self.max_frames or self.bytes_pending + len(frame) > self.max_bytes:
            raise BufferError("baseband burst queue full")
        self.frames.append(frame)
        self.bytes_pending += len(frame)
        sequence = self.sequence
        self.sequence = (self.sequence + 1) & 0xffff
        return sequence

    def pop(self):
        frame = self.frames.popleft()
        self.bytes_pending -= len(frame)
        return frame


def encode(frame, data_pin=18, clock_pin=23, half_period_us=10000):
    validate_pin(data_pin, 0)
    validate_pin(clock_pin, 0)
    if data_pin == clock_pin:
        raise ValueError("data and clock pins must differ")
    if type(half_period_us) is not int or not 1 <= half_period_us <= 1000000:
        raise ValueError("half_period_us must be an integer in 1..1000000")
    unpack(frame)
    events = [{"at_us": 0, "pin": clock_pin, "level": 0}]
    at = 0
    for byte in frame:
        for shift in range(7, -1, -1):
            events.extend([
                {"at_us": at, "pin": data_pin, "level": (byte >> shift) & 1},
                {"at_us": at + half_period_us, "pin": clock_pin, "level": 1},
                {"at_us": at + 2 * half_period_us, "pin": clock_pin, "level": 0},
            ])
            at += 2 * half_period_us
    return events


def loopback(events, wires=None):
    """Ideal, zero-delay wires; this is NOT a model of radio propagation."""
    wires = {18: 19, 23: 22} if wires is None else wires
    if len(set(wires.values())) != len(wires):
        raise ValueError("multiple drivers are not supported")
    for source, target in wires.items():
        validate_pin(source, 0)
        validate_pin(target, 0)
    return [dict(event, pin=wires[event["pin"]]) for event in events if event["pin"] in wires]


def decode(events, data_pin=19, clock_pin=22):
    """Decode one complete burst; also accepts gpio.py output-transition JSONL."""
    validate_pin(data_pin, 0)
    validate_pin(clock_pin, 0)
    if data_pin == clock_pin:
        raise ValueError("data and clock pins must differ")
    data, clock, byte, bits = None, 0, 0, 0
    result = bytearray()
    for event in events:
        if event.get("type") == "snapshot":
            # qtest reports transitions only; an initially LOW data pin may never
            # generate an IRQ. Its initial driven level comes from the snapshot.
            if event["enable"] & (1 << data_pin):
                data = int(bool(event["output"] & (1 << data_pin)))
            clock = int(bool(event["output"] & event["enable"] & (1 << clock_pin)))
            continue
        if event.get("signal", "level") != "level":
            continue
        pin = event["pin"]
        level = event["value"] if "value" in event else event["level"]
        validate_pin(pin, level)
        if pin == data_pin:
            data = level
        elif pin == clock_pin:
            if level and not clock:
                if data is None:
                    raise ValueError("missing initial data level")
                byte = (byte << 1) | data
                bits += 1
                if bits == 8:
                    result.append(byte)
                    if len(result) > MAX_PAYLOAD + 9:
                        raise ValueError("burst exceeds maximum frame length")
                    byte, bits = 0, 0
            clock = level
    if bits:
        raise ValueError("incomplete baseband byte")
    return unpack(bytes(result))


def qtest_trace(events):
    trace = [dict(at_ms=e["at_us"] / 1000, pin=e["pin"], level=e["level"]) for e in events]
    return validate_trace(trace)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    sim = commands.add_parser("simulate")
    source = sim.add_mutually_exclusive_group(required=True)
    source.add_argument("--text")
    source.add_argument("--hex")
    sim.add_argument("--half-period-us", type=int, default=10000)
    sim.add_argument("--qtest-trace", type=Path, help="export host-paced input trace for gpio.py replay")
    receiver = commands.add_parser("decode", help="decode one captured output burst")
    receiver.add_argument("capture", type=Path, help="gpio.py replay output JSONL")
    args = parser.parse_args()
    try:
        if args.action == "simulate":
            payload = args.text.encode() if args.text is not None else bytes.fromhex(args.hex)
            queue = BurstQueue()
            queue.enqueue(payload)
            events = encode(queue.pop(), half_period_us=args.half_period_us)
            sequence, received = decode(loopback(events))
            if args.qtest_trace:
                trace = qtest_trace(events)
                # Export is deliberately explicit and refuses to clobber files.
                with args.qtest_trace.open("x") as out:
                    json.dump(trace, out)
        else:
            if args.capture.stat().st_size > 16 * 1024 * 1024:
                raise ValueError("capture exceeds 16 MiB")
            events = [json.loads(line) for line in args.capture.read_text().splitlines() if line.strip()]
            sequence, received = decode(events)
        print(json.dumps({"sequence": sequence, "payload_hex": received.hex(),
                          "bytes": len(received), "crc": "ok", "rf": False}))
    except (ValueError, OSError, BufferError, KeyError, TypeError) as exc:
        parser.exit(1, f"baseband burst refused: {exc}\n")


if __name__ == "__main__":
    main()
