# Rust radio laboratory: crate assessment

Status: **planning assessment, not dependency approval or a working radio**.
Checked 2026-10-16 against crates.io package metadata and the primary sources
below. Versions are **spike candidates**, not a tested compatible lockfile.
No dependencies were installed by this planning task.

## Selection policy

Prefer a small portable core and existing OSS building blocks over a new radio
framework. A crate is good enough to adopt only after a bounded spike establishes:

1. Required features work on the actual target, with defaults disabled where
   appropriate; inspect the resolved feature tree, allocations and native links.
2. License and transitive/native dependencies are acceptable; record notices,
   advisories, unsafe boundaries, MSRV and source/checksums. A permissive wrapper
   does not relicense its native libraries or vendor firmware blobs.
3. Malformed input, timeout, unplug, overflow and shutdown have tested outcomes.
4. A reproducible release/commit can be pinned and built from a cached source
   set. Recent publication alone is not evidence of quality; age alone is not
   evidence of failure.
5. We can maintain a narrowly scoped patch if necessary, with an upstream issue,
   tests, license compliance and an explicit owner. Do not promise a merge.

## Initial shortlist

License shorthand: **dual** = MIT OR Apache-2.0. Target restrictions below are
deliberate: desktop DSP dependencies must not enter embedded feature graphs.

| Crate / observed release | License | Proposed use | Decision and gate |
|---|---|---|---|
| [`tauri` 2.12.4](https://crates.io/crates/tauri/2.12.4) | dual | Linux-first shell; Android shell later | Adopt after Linux packaging spike; declared MSRV 1.90. Native microphone/USB privileges are not conferred by a WebView or Tauri ACL. |
| [`cpal` 0.18.2](https://crates.io/crates/cpal/0.18.2) | Apache-2.0 | Native audio capture/playback | Preferred. Linux ALSA plus optional native PipeWire; Android AAudio, API 26+. Validate routing, actual sample rates, device removal and lifecycle. |
| [`rtrb` 0.4.0](https://crates.io/crates/rtrb/0.4.0) | dual | Preallocated host SPSC sample queues | Preferred host queue; test overflow/underrun and allocate before starting callbacks. Not a multi-producer mailbox. |
| [`rubato` 5.0.1](https://crates.io/crates/rubato/5.0.1) | dual | Host rate conversion / independent audio clocks | Preferred host resampler after latency/ratio-change spike; preallocate processing buffers. Not the embedded default. |
| [`num-complex` 0.4.6](https://crates.io/crates/num-complex/0.4.6) | dual | Shared complex sample representation | Preferred with default features disabled; select `libm` support only where needed. |
| [`libm` 0.2.16](https://crates.io/crates/libm/0.2.16) | MIT | Portable floating-point math | Preferred `no_std` baseline; benchmark phase discriminator/oscillator costs on Xtensa. |
| [`biquad` 0.6.0](https://crates.io/crates/biquad/0.6.0) | dual | New voice/modem filters | Candidate. Compare numerical response/state transitions to existing `dsp/filter.rs`; do not silently replace existing analysis. |
| [`heapless` 0.9.3](https://crates.io/crates/heapless/0.9.3) | dual | Embedded bounded packets and buffers | Preferred after Xtensa atomic/critical-section review; MSRV 1.87. Never select unsafe single-core assumptions on a dual-core classic ESP32. |
| [`rustfft` 6.4.1](https://crates.io/crates/rustfft/6.4.1) | dual | Host spectrum/STFT displays and reference tests | Preferred host-only backend; plan/allocate outside processing. No need for FFT just to demodulate two tones. |
| [`microfft` 0.6.0](https://crates.io/crates/microfft/0.6.0) | MIT | Optional embedded small spectrum | Candidate, disabled until needed. Fixed-size `no_std`/no-alloc transforms; disable default size-4096 tables and enable only required sizes. Check packing/scaling against host reference. |
| [`embedded-hal` 1.0.0](https://crates.io/crates/embedded-hal/1.0.0) | dual | Portable SPI/GPIO driver seam | Adopt. Keep timing/interrupt policy outside chip drivers; use a shared-bus adapter if needed. |
| [`esp-idf-hal` 0.47.0](https://crates.io/crates/esp-idf-hal/0.47.0), [`esp-idf-svc` 0.53.0](https://crates.io/crates/esp-idf-svc/0.53.0) | dual | Classic ESP32 IDF drivers and optional services | Preferred first embedded adapter. Establish compatibility with the existing IDF v5.5.1 pin before choosing versions; otherwise select compatible Rust wrappers, not an unannounced SDK upgrade. `svc` only when services are required. |
| [`esp-hal` 1.2.2](https://crates.io/crates/esp-hal/1.2.2) | dual | Second, bare-metal firmware adapter | Candidate. MSRV 1.95; documented classic ESP32 support excludes silicon below v3.0. I2S is listed as partial support. Require exact-board I2S/DMA proof, not just GPIO compilation. |
| [`cc1101` 0.1.3](https://crates.io/crates/cc1101/0.1.3) | Apache-2.0 | Direct-FSK transceiver driver | **Contribution candidate, not ready-made TX/RX acceptance.** Uses embedded-hal 1.0. README lists sending as TODO. Low-level TX methods exist; complete packet TX/FIFO/state recovery still needs audit and two-board evidence. |
| [`rfm69` 0.6.0](https://crates.io/crates/rfm69/0.6.0) | dual | Alternative direct-FSK hardware family | Candidate if hardware is not fixed. `no_std`, embedded-hal 1.0, source has send/recv APIs; README reports RPi4 + RFM69W testing, not our ESP32. Do not select high-power variants by default. |
| [`soapysdr` 0.5.1](https://crates.io/crates/soapysdr/0.5.1) | BSL-1.0 OR Apache-2.0 | Optional Linux SDR RX/TX adapter | Candidate, feature-gated. Requires native SoapySDR and device modules; check each device's real TX/RX/rate/duplex capability. Not an Android/ESP32 dependency. |
| [`hound` 3.5.1](https://crates.io/crates/hound/3.5.1) | Apache-2.0 | Minimal WAV fixtures/export | Candidate for deterministic PCM files; fuzz malformed headers and bound file sizes. No codec framework needed for first milestone. |
| [`symphonia` 0.6.1](https://crates.io/crates/symphonia/0.6.1) | MPL-2.0 | Later compressed-file import | Optional, host-only, selected codecs. Review MPL obligations; do not assume it decodes Opus. Resolve existing remote-android file-decoding requirements independently. |
| [`serde` 1.0.229](https://crates.io/crates/serde/1.0.229), [`postcard` 1.1.3](https://crates.io/crates/postcard/1.1.3) | dual | Versioned control/telemetry schema | Serde preferred for host control. Postcard conditional for embedded transport, bounded and defaults off; do not replace the existing packet wire format with implicit Rust layout or serialization. |
| [`futuresdr` 0.9.0](https://crates.io/crates/futuresdr/0.9.0) | Apache-2.0 | Reference flowgraphs / optional Linux integration | Evaluate as an external reference, not the shared ESP32 runtime. Declared MSRV 1.98.1; Android support does not establish classic-ESP32/no-alloc suitability. Avoid a second scheduler on the callback path. |

Use standard Rust test infrastructure, property tests/fuzzing and embedded-hal
transaction mocks as development dependencies; resolve their exact crates in the
spike rather than assuming the entire shortlist compiles together.

## Primary-source findings that change the design

### Classic ESP32 is not one silicon revision

The [esp-hal 1.2.2 README](https://github.com/esp-rs/esp-hal/blob/esp-hal-v1.2.2/esp-hal/README.md)
states for ESP32: **“Revisions below v3.0 are not supported.”** It also documents
blocking as well as async traits. Thus bare-metal does not inherently require
rewriting every driver asynchronously. Keep an ESP-IDF compatibility lane for
older boards, but establish the supported IDF/Kconfig/chip-revision combination
with a real build and board test before promising any particular old board.

The [esp-idf-hal 0.47.0 README](https://github.com/esp-rs/esp-idf-hal/blob/v0.47.0/README.md)
documents I2S/SPI/GPIO and the `xtensa-esp32-espidf` target. It calls the wrapper
crates a community effort and notes missing HIL tests. Adding reproducible I2S
and shutdown tests is a more useful contribution than a product-specific fork.

### CC1101 support is a bounded upstream-work opportunity

The [driver README](https://github.com/dsvensson/cc1101/blob/master/README.md)
reports reception and lists **“Sending data”** as TODO. Its
[manifest](https://github.com/dsvensson/cc1101/blob/master/Cargo.toml) already
uses embedded-hal 1.0. The [source](https://github.com/dsvensson/cc1101/blob/master/src/lib.rs)
has `enable_tx`, FIFO access and status methods: don't equate those with a
complete bounded packet transmitter. First audit release 0.1.3 against the
current source, datasheet and errata; then propose the missing smallest change.

The [RFM69 alternative](https://github.com/almusil/rfm69) has send/receive APIs
and matching HAL traits. It is an alternative hardware decision, not a claim
that its packets interoperate with a CC1101 by default.

### Android audio backend is AAudio, not an assumed Oboe stack

The [CPAL 0.18.2 README](https://github.com/RustAudio/cpal/blob/v0.18.2/README.md)
lists Android AAudio with API 26 minimum, Linux ALSA, and optional PipeWire/JACK/
PulseAudio. It says Linux ALSA development files are required even with other
backends. Current [CPAL development documentation](https://github.com/RustAudio/cpal#compiling-for-android)
also describes Android VM/Activity context initialization for non-cargo-apk
harnesses. Treat Tauri embedding, matching `ndk-context` versions, JNI lifetime,
permission and teardown as a spike; do not blindly copy HEAD APIs into 0.18.2.

### Tauri is the surface, not the audio scheduler

Follow the official [mobile plugin](https://v2.tauri.app/develop/plugins/develop-mobile/),
[IPC channels](https://v2.tauri.app/develop/calling-frontend/#channels),
[permissions](https://v2.tauri.app/security/permissions/) and
[prerequisites](https://v2.tauri.app/start/prerequisites/) documentation at
implementation time. These are implementation references, not evidence we have
tested Android audio integration. Native audio remains in Rust; Kotlin handles
Android-only lifecycle/permissions and USB host access where needed.

## Contribution queue, in order of demonstrated need

| Upstream | Small useful deliverable | Acceptance before depending on it |
|---|---|---|
| cc1101 | Bounded packet TX, SPI error propagation, FIFO-underflow recovery, timeout/cancel example | Transaction tests plus two-module conducted TX/RX; no stuck transmission; document hardware/errata. |
| esp-idf-hal | Reproducible classic-ESP32 I2S DMA/stop-start example or fix | Minimal reproducer, original SDK version recorded, board test with counters; no app/UI dependency. |
| CPAL | Tauri Android embedding/lifecycle example or narrowly demonstrated defect | Physical Android microphone and USB-audio routing tests, context validity, stream stop/restart and denial handling. |
| rfm69 | Only missing behavior found during spike, e.g. bounded FIFO/status handling | Verify release source first; API presence alone does not prove bounded progress. |
| portable DSP crate | Streaming-state or no_std regression exposed by shared vectors | Minimal failing numerical test, benchmark, compatible feature design. |

Ask maintainers about the intended API before a substantial patch. For each
temporary fork, record base revision, patch hash, purpose, tests, license and
exit condition in the SBOM/provenance record. A small patch is reasonable; an
unowned radio stack is not. If upstream work exceeds the bounded spike, keep
the hardware milestone blocked or choose a better-supported board explicitly.

## Evidence and repeatability

Registry fields were checked through `https://crates.io/api/v1/crates/<name>`:
version, declared license, MSRV, release date and repository. Those declarations
are not an audit of all source or transitive packages. Main/master links are
time-sensitive reconnaissance; versioned references above are preferred where
available. At adoption, inspect the published crate archive, retain checksums,
resolve actual feature graphs and pin commits for any unreleased patches.

Do not add these proposed dependencies to the existing emulator SBOM as if
installed. Generate per-target application/firmware SBOMs only from successful
resolved builds, including native libraries, SDKs, device modules and blobs.
