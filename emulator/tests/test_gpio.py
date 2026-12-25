import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("gpio", ROOT / "gpio.py")
gpio = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gpio)


class FakeQtest:
    """Socket protocol fixture, NOT an ESP32 emulator."""
    def __init__(self, responses):
        self.temp = tempfile.TemporaryDirectory(prefix="sensehub-", dir="/tmp/opencode")
        self.path = Path(self.temp.name) / "qtest.sock"
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.server.bind(str(self.path))
        self.server.listen(1)
        self.server.settimeout(5)
        self.responses = responses
        self.commands = []
        self.error = None
        self.thread = threading.Thread(target=self.run)

    def run(self):
        try:
            with self.server.accept()[0] as conn:
                reader = conn.makefile("rb")
                try:
                    for response in self.responses:
                        line = reader.readline()
                        if not line:
                            break
                        self.commands.append(line.decode().strip())
                        conn.sendall(response)
                finally:
                    reader.close()
        except BaseException as exc:
            self.error = exc

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.thread.join(6)
        self.server.close()
        self.temp.cleanup()
        if self.thread.is_alive():
            raise AssertionError("qtest fixture failed to finish")
        if self.error:
            raise self.error


class ControlTests(unittest.TestCase):
    def test_real_socket_interleaved_events_and_commands(self):
        events = []
        with FakeQtest([b"OK\n", b"IRQ raise 19\nIRQ raise 59\nOK\n",
                        b"IRQ lower 19\nOK\n"]) as peer:
            with gpio.QTest(peer.path, emit=events.append) as client:
                client.intercept()
                client.drive(18, 1)
                client.drive(18, 0)
        self.assertEqual(peer.commands, ["irq_intercept_out /machine/soc/gpio",
            "set_irq_in /machine/soc/gpio unnamed-gpio-in 18 1",
            "set_irq_in /machine/soc/gpio unnamed-gpio-in 18 0"])
        self.assertEqual([(e["pin"], e["signal"], e["value"]) for e in events],
                         [(19, "level", 1), (19, "enable", 1), (19, "level", 0)])

    def test_snapshot_two_banks(self):
        with FakeQtest([b"OK 0x1\n", b"OK 0x80\n", b"OK 0x2\n",
                        b"OK 0x1\n", b"OK 0x4\n", b"OK 0x2\n"]) as peer:
            with gpio.QTest(peer.path) as client:
                snapshot = client.snapshot()
        self.assertEqual(snapshot["input"], 1 | (0x80 << 32))
        self.assertEqual(snapshot["output"], 2 | (1 << 32))
        self.assertEqual(snapshot["enable"], 4 | (2 << 32))

    def test_failures_and_disconnect(self):
        for response in (b"FAIL Unknown device\n", b"", b"IRQ raise 80\n",
                         b"X" * 4097):
            with self.subTest(response=response[:30]):
                with FakeQtest([response]) as peer:
                    with gpio.QTest(peer.path) as client:
                        with self.assertRaises(ConnectionError):
                            client.drive(18, 1)

    def test_replay_validates_before_any_drive(self):
        calls = []
        client = object.__new__(gpio.QTest)
        client.drive = lambda *args: calls.append(args)
        trace = [{"at_ms": 0, "pin": 18, "level": 1},
                 {"at_ms": 1, "pin": 24, "level": 0}]
        with self.assertRaises(ValueError):
            client.replay(trace)
        self.assertEqual(calls, [])

    def test_replay_order_and_pacing(self):
        calls, delays = [], []
        client = object.__new__(gpio.QTest)
        client.drive = lambda *args: calls.append(args)
        client.replay(json.loads((ROOT / "examples/pulse.json").read_text()),
                      sleep=delays.append, clock=lambda: 10)
        self.assertEqual(calls, [(18, 0), (18, 1), (18, 0), (18, 1), (18, 0)])
        self.assertAlmostEqual(delays[-1], 0.4)

    def test_refusals(self):
        for pin, level in [(20, 1), (-1, 0), (40, 1), (True, 1), (18, True), (18, 2)]:
            with self.assertRaises(ValueError):
                gpio.validate_pin(pin, level)
        for at in (-1, float("nan"), float("inf"), 3600001, True):
            with self.assertRaises(ValueError):
                gpio.validate_trace([{"at_ms": at, "pin": 18, "level": 1}])
        with self.assertRaises(ValueError):
            gpio.QTest("unused", device="/machine/gpio\nquit")
        with self.assertRaises(ValueError):
            gpio.validate_trace([{"at_ms": 10, "pin": 18, "level": 1},
                                 {"at_ms": 0, "pin": 18, "level": 0}])

    @unittest.skipUnless(shutil.which("cc"), "C compiler not installed")
    def test_portable_register_model(self):
        with tempfile.TemporaryDirectory(prefix="sensehub-core-", dir="/tmp/opencode") as tmp:
            binary = Path(tmp) / "gpio-core-test"
            subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            str(ROOT / "tests/gpio_core_test.c"), "-o", str(binary)], check=True)
            subprocess.run([str(binary)], check=True)


@unittest.skipUnless(os.environ.get("SENSEHUB_QEMU"), "set SENSEHUB_QEMU to patched Espressif QEMU")
class EmulatorTests(unittest.TestCase):
    def test_guest_firmware_burst_loopback(self):
        flash = os.environ.get("SENSEHUB_FLASH")
        if not flash:
            self.skipTest("set SENSEHUB_FLASH to the ESP-IDF merged 2 MiB image")
        import time
        import burst
        with tempfile.TemporaryDirectory(prefix="sensehub-guest-", dir="/tmp/opencode") as tmp:
            path = Path(tmp) / "qtest.sock"
            with open(Path(tmp) / "qemu.log", "w+") as log:
                proc = subprocess.Popen([os.environ["SENSEHUB_QEMU"], "-machine", "esp32",
                    "-display", "none", "-serial", "stdio", "-monitor", "none", "-nic", "none",
                    "-drive", f"file={Path(flash).resolve()},if=mtd,format=raw,snapshot=on",
                    "-qtest", f"unix:{path},server=on,wait=off"], stdout=log, stderr=log)
                try:
                    deadline = time.monotonic() + 15
                    while not path.exists() and proc.poll() is None and time.monotonic() < deadline:
                        time.sleep(0.02)
                    if not path.exists():
                        log.seek(0)
                        self.fail("guest QEMU failed to start: " + log.read())
                    events = []
                    with gpio.QTest(path, emit=events.append) as client:
                        client.intercept()
                        mask = (1 << 19) | (1 << 22)
                        while time.monotonic() < deadline:
                            snapshot = client.snapshot()
                            if snapshot["enable"] & mask == mask:
                                break
                            time.sleep(0.02)
                        else:
                            log.seek(0)
                            self.fail("guest never initialized GPIO: " + log.read())
                        events.clear()
                        events.append(snapshot)
                        payload = b"\x00\xffok"
                        trace = burst.qtest_trace(burst.encode(burst.pack(payload, 17), half_period_us=20000))
                        client.replay(trace)
                        time.sleep(0.05)
                        events.append(client.snapshot())
                        self.assertEqual(burst.decode(events), (17, payload))
                finally:
                    if proc.poll() is None:
                        # Enumerate only our directly owned child before signalling.
                        subprocess.run(["ps", "-p", str(proc.pid), "-o", "pid=,ppid=,args="], check=False,
                                       stdout=subprocess.DEVNULL)
                        proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        subprocess.run(["ps", "-p", str(proc.pid), "-o", "pid=,ppid=,args="], check=False,
                                       stdout=subprocess.DEVNULL)
                        proc.kill()
                        proc.wait(timeout=5)

    def test_real_qemu_gpio(self):
        # CPU stopped: tests actual device MMIO + qtest GPIO, not firmware boot.
        with tempfile.TemporaryDirectory(prefix="sensehub-qemu-", dir="/tmp/opencode") as tmp:
            path = Path(tmp) / "qtest.sock"
            with open(Path(tmp) / "qemu.log", "w+") as log:
                proc = subprocess.Popen([os.environ["SENSEHUB_QEMU"], "-machine", "esp32",
                    "-display", "none", "-serial", "null", "-monitor", "none", "-nic", "none", "-S",
                    "-qtest", f"unix:{path},server=on,wait=off"], stdout=log, stderr=log)
                try:
                    import time
                    deadline = time.monotonic() + 10
                    while not path.exists() and proc.poll() is None and time.monotonic() < deadline:
                        time.sleep(0.02)
                    if not path.exists():
                        log.seek(0)
                        self.fail("QEMU did not start: " + log.read())
                    events = []
                    with gpio.QTest(path, emit=events.append) as client:
                        client.intercept()
                        client.drive(18, 1)
                        client.drive(39, 1)
                        self.assertEqual(client.snapshot()["input"], (1 << 18) | (1 << 39))
                        client.command(f"writel {gpio.GPIO_BASE + 0x24:#x} {1 << 19:#x}")
                        client.command(f"writel {gpio.GPIO_BASE + 0x08:#x} {1 << 19:#x}")
                        snapshot = client.snapshot()
                        self.assertTrue(snapshot["output"] & (1 << 19))
                        self.assertTrue(any(e["pin"] == 19 and e["signal"] == "level"
                                            and e["value"] == 1 for e in events))
                        client.command(f"writel {gpio.GPIO_BASE + 0x0c:#x} {1 << 19:#x}")
                        self.assertFalse(client.snapshot()["output"] & (1 << 19))
                finally:
                    if proc.poll() is None:
                        subprocess.run(["ps", "-p", str(proc.pid), "-o", "pid=,ppid=,args="], check=False,
                                       stdout=subprocess.DEVNULL)
                        proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        subprocess.run(["ps", "-p", str(proc.pid), "-o", "pid=,ppid=,args="], check=False,
                                       stdout=subprocess.DEVNULL)
                        proc.kill()
                        proc.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
