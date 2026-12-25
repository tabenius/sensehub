from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import burst


class BurstTests(unittest.TestCase):
    def test_binary_roundtrip(self):
        for payload in (b"", b"hello", bytes(range(256)), b"\x00\xff" * 2048):
            with self.subTest(size=len(payload)):
                frame = burst.pack(payload, 65535)
                events = burst.encode(frame, half_period_us=1)
                self.assertEqual(burst.decode(burst.loopback(events)), (65535, payload))

    def test_fifo_limits_no_loss_and_sequence_wrap(self):
        queue = burst.BurstQueue(max_bytes=20, max_frames=2)
        queue.sequence = 65535
        self.assertEqual(queue.enqueue(b"a"), 65535)
        self.assertEqual(queue.enqueue(b"b"), 0)
        with self.assertRaises(BufferError):
            queue.enqueue(b"c")
        self.assertEqual(queue.sequence, 1)
        self.assertEqual(queue.bytes_pending, 20)
        self.assertEqual(burst.unpack(queue.pop()), (65535, b"a"))
        self.assertEqual(burst.unpack(queue.pop()), (0, b"b"))
        self.assertEqual(queue.bytes_pending, 0)

    def test_crc_and_length_refusals(self):
        frame = burst.pack(b"test", 4)
        for broken in (frame[:-1], frame[:7] + b"X" + frame[8:], b"x" + frame[1:]):
            with self.assertRaises(ValueError):
                burst.unpack(broken)
        with self.assertRaises(ValueError):
            burst.pack(b"x" * 4097, 1)

    def test_lost_clock_and_missing_data_refused(self):
        events = burst.loopback(burst.encode(burst.pack(b"test", 0)))
        with self.assertRaises(ValueError):
            burst.decode(events[:-2])
        with self.assertRaises(ValueError):
            burst.decode([{"pin": 22, "level": 1}])

    def test_pin_timing_and_export_refusals(self):
        frame = burst.pack(b"test", 0)
        for kwargs in ({"data_pin": 20}, {"clock_pin": 18}, {"half_period_us": 0},
                       {"half_period_us": True}):
            with self.assertRaises(ValueError):
                burst.encode(frame, **kwargs)
        with self.assertRaises(ValueError):
            burst.loopback([], {18: 19, 23: 19})
        events = burst.encode(frame)
        trace = burst.qtest_trace(events)
        self.assertEqual(trace[2]["at_ms"], 10)
        with self.assertRaises(ValueError):
            burst.qtest_trace(burst.encode(burst.pack(b"x" * 408, 0)))

    def test_qtest_capture_with_initial_low_data(self):
        source = burst.loopback(burst.encode(burst.pack(b"hello", 7)))
        capture = [{"type": "snapshot", "output": 0,
                    "enable": (1 << 19) | (1 << 22)}]
        state = {19: 0, 22: 0}
        for event in source:
            pin, level = event["pin"], event["level"]
            if state[pin] != level:
                capture.append({"type": "transition", "signal": "level",
                                "pin": pin, "value": level})
                state[pin] = level
        self.assertEqual(burst.decode(capture), (7, b"hello"))


if __name__ == "__main__":
    unittest.main()
