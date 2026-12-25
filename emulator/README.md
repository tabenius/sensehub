# ESP32 digital GPIO emulation and baseband bursts

This directory adds a **classic ESP32** digital GPIO overlay for Espressif QEMU,
a Python qtest controller, and a buffered baseband burst simulator. No physical
board, microphone, RF transmitter or host audio configuration is touched.

## Status and boundaries

- Implemented and host-tested: register core, socket controller, bounded burst
  FIFO, framing/CRC, deterministic ideal-wire simulation and input trace export.
- Built and integration-tested here: pinned Espressif QEMU 9.2.2 with the GPIO
  overlay and ESP-IDF v5.5.1 polling fixture. Real-QEMU MMIO and guest binary
  burst loopback/CRC tests pass. See [toolchains and build SBOM](toolchains/README.md)
  for the private installation, exact pins, checksums and CycloneDX inventory.
- This does **not** run the existing Arduino `firmware/sensehub.ino` unchanged.
  Its Wi-Fi/Bluetooth/ADC dependencies need separate emulator support/adapters.
- No Tauri shell or browser/proxy connection is added by this slice.
- No RF modulation, FM/FSK radio, antenna, or 30 m propagation/range claim.
  Future radio work needs a suitable external transceiver and explicit band,
  modulation, hardware and regional constraints. GPIO bursts here are baseband.

## 1. Try baseband bursts without QEMU

From the SenseHub repository root:

```sh
python3 emulator/burst.py simulate --text 'hello'
python3 emulator/burst.py simulate --hex 00ff53 --qtest-trace /tmp/opencode/burst-input.json
python3 -m unittest discover -s emulator/tests -v
```

The simulator queues a packet, sends its bits over two digital GPIO lines,
routes them through ideal wires, samples rising clock edges and verifies the
received CRC and payload. The result includes `"rf": false`. Simulation is
virtual-time event ordering, not wall-clock sleeping or a model of an ESP32 CPU.
`BurstQueue` can buffer multiple packets; each `encode`/`decode` transaction is
one complete packet, not a continuously resynchronising serial receiver.

### Baseband contract (separate from SenseHub's SH acquisition protocol)

| Field | Encoding |
|---|---|
| Magic/version | `53 42 01` (`SB`, v1) |
| Sequence | uint16 big-endian, wraps at 65535 |
| Payload length | uint16 big-endian, 0..4096 bytes |
| Payload | original bytes |
| CRC | uint16 big-endian CRC-16/CCITT, poly 0x1021, init 0xffff, over header + payload |

Bytes are MSB-first, clock idles LOW. Data is established half a period before
each rising sampling edge and held through the falling edge. Defaults:
GPIO18=data, GPIO23=clock; simulated wires lead to GPIO19=data, GPIO22=clock.
These describe separate endpoints, not a claim about board wiring or pin safety.
The FIFO defaults to 16 frames / 16384 encoded bytes. Overflow explicitly refuses
the new burst without dropping queued data or advancing its sequence number.
CRC detects corruption; it provides neither authentication nor confidentiality.

Export refuses existing files. qtest traces are limited to 10000 transitions /
one hour, so this three-event-per-bit encoding exports at most **407 payload
bytes** per trace. The simulator itself supports full 4096-byte payloads.

## 2. Prepare Espressif QEMU

For this host's installed tools, use `python3 emulator/toolchains/run.py test`.
For a pinned private installation, see [toolchains/README.md](toolchains/README.md).
The manual alternative below is useful on other systems.

Stock Espressif GPIO at the pinned revision only models boot strapping; neither
ordinary upstream QEMU nor the unmodified Espressif fork offers this pin bridge.
The overlay extends that model; it does not pretend an unsupported QMP GPIO API
exists.

Use an explicitly selected checkout, outside this repository:

```sh
git clone https://github.com/espressif/qemu.git /tmp/opencode/sensehub-qemu
git -C /tmp/opencode/sensehub-qemu switch --detach febae182e132e4055529be423a818225ebddaa3a
python3 emulator/apply_overlay.py /tmp/opencode/sensehub-qemu
```

The installer checks the exact revision and refuses modified target files or
an existing core header. It does not reset, revert or discard checkout changes.
Review `git diff` there before building. The QEMU overlay is GPL-2.0-or-later;
see SPDX notices. It is based on Espressif's GPIO device skeleton.

Install QEMU's documented build prerequisites separately, then, **in that
checkout**, build the Xtensa system target (for example):

```sh
./configure --target-list=xtensa-softmmu --disable-werror
ninja -C build
```

Follow [Espressif's build/run guidance](https://docs.espressif.com/projects/esp-idf/en/stable/esp32/api-guides/tools/qemu.html)
for prerequisites and ROM lookup paths. Source contract inspected:
[GPIO model](https://github.com/espressif/qemu/blob/febae182e132e4055529be423a818225ebddaa3a/hw/gpio/esp32_gpio.c),
[qtest protocol](https://github.com/espressif/qemu/blob/febae182e132e4055529be423a818225ebddaa3a/system/qtest.c).

## 3. Drive inputs and observe outputs

Start the patched emulator in a foreground terminal, without guest execution:

```sh
/tmp/opencode/sensehub-qemu/build/qemu-system-xtensa \
  -machine esp32 -display none -serial null -monitor none -S \
  -qtest unix:/tmp/opencode/sensehub-gpio.sock,server=on,wait=off
```

In another terminal:

```sh
python3 emulator/gpio.py --socket /tmp/opencode/sensehub-gpio.sock drive 18 1
python3 emulator/gpio.py --socket /tmp/opencode/sensehub-gpio.sock read
python3 emulator/gpio.py --socket /tmp/opencode/sensehub-gpio.sock watch
```

`drive` changes an external input; guest firmware reads it via `GPIO_IN`.
Guest writes to `GPIO_OUT` and `GPIO_ENABLE` produce observable output events.
`watch` writes JSONL with separate `level` and `enable` transitions. Disabled
outputs are **not** asserted LOW: consumers must use the enable signal too.
The initial register snapshot is not atomic. Transition timestamps are **host
observation time**, not sample timestamps or QEMU virtual time. Separate
register reads may straddle a guest update. No durable/lossless history is
provided; a disconnected observer misses changes.

The socket is a privileged local test interface with full guest memory access,
not an authenticated network service. Keep it in a private directory on shared
machines; never expose qtest over a public TCP socket. There is **one qtest
client at a time**: stop `watch` before using another command. `replay` combines
input driving and output capture in that one connection.

For guest-independent MMIO/pin smoke testing:

```sh
SENSEHUB_QEMU=/tmp/opencode/sensehub-qemu/build/qemu-system-xtensa \
  python3 -m unittest discover -s emulator/tests -v
```

Without that environment variable, the real-QEMU test is explicitly skipped.
The portable C tests and real Unix-socket protocol fixtures are not evidence of
QEMU integration or guest firmware boot.

## 4. Slow burst loopback through guest GPIO

`firmware/` is a small **ESP-IDF**, not Arduino, fixture. It polls GPIO18/data
and GPIO23/clock and mirrors them to GPIO19/data and GPIO22/clock, data first.
It does not decode packets, buffer them in guest RAM or implement a radio driver.
The **host** currently owns the burst FIFO/framing. A future high-rate device
backend should use an ESP32 peripheral such as SPI/RMT/DMA, not host sleeps.

With a separately installed ESP-IDF environment, in `emulator/firmware/`:

```sh
idf.py set-target esp32
idf.py build
idf.py merge-bin -o flash.bin --fill-flash-size 2MB
```

Start patched QEMU with the image (adjust its path if your IDF version emits it
elsewhere); omit `-S` so the guest runs:

```sh
/tmp/opencode/sensehub-qemu/build/qemu-system-xtensa \
  -machine esp32 -display none -serial stdio -monitor none -nic none \
  -drive file=emulator/firmware/build/flash.bin,if=mtd,format=raw,snapshot=on \
  -qtest unix:/tmp/opencode/sensehub-gpio.sock,server=on,wait=off
```

Wait for firmware initialization, then, from the SenseHub root:

```sh
python3 emulator/burst.py simulate --text 'hello' --half-period-us 20000 \
  --qtest-trace /tmp/opencode/hello-input.json
python3 emulator/gpio.py --socket /tmp/opencode/sensehub-gpio.sock \
  replay /tmp/opencode/hello-input.json > /tmp/opencode/hello-output.jsonl
python3 emulator/burst.py decode /tmp/opencode/hello-output.jsonl
```

The pinned toolchain test now builds/boots this fixture and verifies a binary
burst through its GPIO loopback with CRC. Run `python3 emulator/toolchains/run.py test`
after building the padded flash image to repeat that integration check.
Replay uses best-effort wall-clock pacing: 20 ms half-period is deliberately
slow and still not guaranteed under load. It is not a high-rate burst engine;
missed clock edges or partial captures fail framing/CRC rather than yielding
trusted data. The receiver requires initially enabled output pins in the
snapshot and one complete captured burst. The ideal-wire simulator remains the
deterministic verification path; guest tests depend on host scheduling.

## GPIO model limits

Classic ESP32 only: pins 0–19, 21–23, 25–27 and 32–39. Pins 34–39 are input-only.
Flash-reserved pins remain numbered but are not recommended application pins.
The overlay models OUT/ENABLE low/high banks, their W1TS/W1TC aliases, IN low/high
banks and the original STRAP property. Enabled GPIO outputs feed the digital
input readback; otherwise external injected input is read. Reset clears digital
state. Other registers read zero and ignore writes.

There is no IO-mux/GPIO-matrix routing, interrupt delivery, pull-resistor model,
open-drain contention, analog/ADC, PWM peripheral routing, RF, migration state
or electrical timing model. qtest output lines 0–39 are levels; 40–79 are enable
flags. These are test hooks, not physical RF pins. Use polling fixtures only.
