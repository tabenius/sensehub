# Portable voice-FM and FSK laboratory: implementation plan

Status: **proposed implementation**, 2026-10-16. This change adds plans only.
Linux desktop/Tauri is the primary surface; Android/Tauri is secondary. Classic
Xtensa ESP32 is a first-class embedded execution target, not just a remote GPIO
dongle. Hardware acquisition, pin assignments, band selection and on-air
transmission are not authorized or implemented by this plan.

Companion decision record: [crate assessment and OSS contribution gates](radio-crate-assessment.md).
Existing evidence: [emulator and baseband tests](../emulator/README.md),
[build-tool SBOM](../emulator/toolchains/README.md), [board capabilities](multi-board.md)
and [audio/spec reconciliation](remote-android-audio-integration.md).

## 1. Scope and decisions

Support two physical-radio families with three experiment modes:

1. **Analogue voice FM:** conditioned PCM audio carried by a documented voice-FM
   radio, or software FM I/Q on a suitable SDR.
2. **Packet data:** audio-FSK (AFSK) over that same FM audio path **and** direct
   2-FSK on a packet transceiver. Direct FSK is not AFSK passed through FM.

Start RF half-duplex and alternate voice/packets. The Android↔ESP32 Bluetooth
transport separately targets simultaneous bidirectional streaming (section 12).
No simultaneous mixed RF voice/data,
stereo broadcast-FM, repeater, digital speech codec, full-duplex RF or range promise
in the first release. A classic ESP32's built-in Wi-Fi/Bluetooth radio is not a
general analogue FM transceiver. Tauri does not run on ESP32.

Share algorithm crates, packets, experiment definitions and evidence formats;
do not pretend hardware capabilities are identical. Preserve both ESP-IDF/mixed
Rust and bare-metal Rust adapter paths. Preserve RISC-V portability in the core
and compile-smoke lane, but do not silently substitute a C3/C6 for classic ESP32
or add unselected hardware to the acceptance matrix.

### Capability matrix (targets, not existing features)

| Function | Linux/Tauri (primary) | Classic ESP32 | Android/Tauri (secondary) |
|---|---|---|---|
| Offline PCM/IQ simulation and packet tests | Full reference | Same small-block algorithms/vectors; rate constrained | Same native Rust core, replay first |
| Microphone/speaker and AFSK | CPAL, native devices / USB soundcard | External I2S codec + DMA preferred | CPAL/AAudio after permission/routing spike |
| Physical voice-FM TX/RX | Audio + separate PTT/control adapter, or suitable SDR | Audio codec + external FM radio + PTT/control | Audio/USB or remote ESP32; direct hardware gated |
| Direct-FSK TX/RX | Remote ESP32 packet service first; SDR FSK later | SPI packet-radio driver locally | Remote ESP32 packet service first |
| Bidirectional Bluetooth PCM/data transport | Optional later host adapter | Classic Bluetooth SPP/RFCOMM through IDF, qualification required | Native Tauri Android plugin; concurrent capture/playback and transport |
| Full RF I/Q processing | Optional SoapySDR hardware adapter | Limited simulated/low-IF experiments only until measured | Simulated IQ; high-rate USB SDR deferred |
| Control/plots/session logs | Existing UI inside new Tauri 2 shell | Capability/telemetry endpoint; optional local controls later | Same responsive UI and native backend contracts |

## 2. Reuse and ownership

Current `dsp/` is a host-tested, intentionally zero-dependency crate. It uses
the existing acquisition framing, not the emulator's radio-burst framing. There
is no Tauri shell yet. `emulator/burst.py` owns an SB-v1 packet/CRC and host FIFO;
its GPIO trace includes a separate clock and has a 407-byte export limit.
Neither a radio modem nor an over-air clock-recovery mechanism exists today.

Before extraction, reconcile the overlapping Phoneme analysis specification;
do not copy its LPC/STFT pipeline into a second app. This reconciliation blocks
analysis migration, not a standalone packet-core spike or toolchain checks.

Proposed repository layout (names provisional):

```text
dsp/                          existing public crate; preserve contract
crates/sensehub-signal-core/   no_std block DSP/FM/FSK building blocks
crates/sensehub-radio-core/    no_std SB framing, modem RX/TX, queues/state
crates/sensehub-lab-model/     versioned configuration/capabilities/evidence
crates/sensehub-radio-host/    audio, files, clocks, optional SDR; std only
crates/sensehub-radio-ffi/     narrow C ABI for an ESP-IDF-owned application
desktop/src-tauri/            new Linux-first Tauri shell and mobile entry
desktop/plugins/radio-io/     Android lifecycle/permissions/USB glue as needed
firmware/radio-idf/            explicit separate ESP-IDF fixture/app
firmware/radio-bare/           explicit separate esp-hal firmware
tests/radio-vectors/           versioned inputs, expected results, metadata
```

Use separate firmware build roots/toolchain files so an Xtensa compiler setting
does not break desktop cargo commands. Do not restructure existing crates just
to produce this layout. Add one crate at a time. Extract shared filters only
when needed, with existing golden tests and a documented dependency decision;
retain a compatibility API in `dsp/` instead of two drifting implementations.

No mandatory Tokio/Tauri/CPAL/SDK dependency in portable crates. Caller-owned
buffers, fixed capacities, explicit numerical errors, no allocation after
initialization, no locks/logging/files in DSP callbacks or interrupt handlers.
Use f32 baseline with portable math; measure before adding fixed-point/LUT/SIMD.
Keep runtime queues/platform atomics outside the pure algorithm boundary.

## 3. Contracts to implement first

### Samples, timing and processing

- `process(input, output)` returns consumed/produced counts and bounded progress;
  arbitrary chunk boundaries must preserve oscillator/filter/modem state.
- PCM and complex-IQ are different stream kinds. Record channel count, format,
  sample rate, sequence, sample counter/time origin, units and provenance.
- A monotonic sample counter is authoritative within a stream; host receipt time
  is observation time. Never label it RF sample time or compare unrelated clocks
  without a recorded mapping. Reset/discontinuity gets an explicit marker.
- Output-buffer exhaustion is backpressure, never silent truncation. Sample
  overflow reports a gap and resets acquisition as needed; packet overflow
  refuses the new packet without losing queued data or advancing sequence.
- Start with 16 kHz mono PCM and 160-sample/10 ms worker blocks. Hardware may use
  other rates/chunk sizes: negotiate and adapt. Use 96 ksample/s complex IQ as an
  initial offline narrowband simulation profile, not an RF hardware promise.
- Seeded channel models record noise convention (SNR per sample versus Eb/N0),
  frequency offset, sample-rate mismatch, attenuation and filter settings. Reject
  frequency/deviation/message-bandwidth combinations that exceed the chosen
  sampling guard bands; handle fades/near-zero magnitude without NaNs.

### Packets and profiles

Keep existing SB-v1 byte order, length and CRC semantics, including known test
vectors, in the first Rust codec. Keep acquisition SH framing separate.
CRC is error detection, not authentication. Use a new version if meaning changes.

AFSK adds an explicit alternating acquisition preamble and sync marker before
the SB frame, a symbol mapping and a declared symbol rate. Initial teaching
profile: the book's continuous-phase 700/900 Hz tones at **50 symbols/s**, one
bit per symbol, 16 kHz PCM; this is not Bell 202/APRS compatibility. Specify
the preamble length/sync bytes in M1's versioned profile and test false locks.
RX must acquire timing from samples, not accept the transmitter's bit boundaries
or a second GPIO clock. Add faster profiles only after passing the slow one.

Direct FSK has its own preamble/sync, modulation shaping, deviation, bit rate,
hardware length/CRC/whitening and channel configuration. Record application CRC
and modem/hardware CRC separately. Start with a **32-byte application payload**
profile and a negotiated transport MTU after all framing overhead. SB-v1's
4096-byte simulator maximum is not a promise that a hardware FIFO can hold it.
Refuse oversize first; version and test fragmentation/reassembly later.

Separate the application packet codec from PHY envelopes so two radios need not
have identical FIFO formats. Frequency and modem settings are read-back where
possible and logged, not inferred from a board marketing label.

### Commands and capabilities

Define typed capabilities (`pcm_rx`, `pcm_tx`, `iq_rx`, `iq_tx`, `packet_rx`,
`packet_tx`, `ptt`, rates/MTUs/bands) and execution placement (`local`, `remote`,
`split`). Unsupported combinations refuse explicitly; do not emulate success.
Portable control messages can use bounded postcard only after schema review;
host JSON is acceptable for low-rate UI commands. Raw PCM never travels as one
Tauri invocation per sample or as SSE JSON numbers.

One TX owner per radio. State machine: disarmed -> idle/RX -> arming -> keyed
lead-in -> TX -> tail -> RX; fault/timeout/stop always requests dekey. Profile
changes happen while idle. Explicit arming, bounded TX lease and device-side
watchdog prevent a crashed UI/network peer from holding transmit. A physical
PTT interface needs a documented normally-off design; software alone cannot
guarantee dekey after every electrical failure.

## 4. Implementation workstreams

### A. Shared modem and reference runner

Implement phase-accumulating complex FM modulation, conjugate-product frequency
discrimination, DC rejection, selectable filters and optional matched voice
pre/de-emphasis. A radio's own audio conditioning must not be applied twice.
AFSK uses tone-energy/correlation or Goertzel decisions with timing recovery;
select thresholds from measured tests, not arbitrary decoder confidence labels.
Direct-FSK reference uses a continuous-phase frequency trajectory and a separate
symbol synchronizer. No assumption that a simple discriminator is sufficient
for every GFSK/MSK mode or bandwidth.

Use crates for numerics, filters, queues and I/O; write the small missing profile,
framing and streaming state machines locally with independent tests. Evaluate
FutureSDR as a reference flowgraph/optional host adapter, not an embedded runtime
requirement. The first deliverable is a headless file/simulation runner usable
in CI; Linux UI and embedded firmware consume the same core thereafter.

Port SB-v1 to Rust against Python golden vectors. During transition Python is
an independent oracle; once parity is established, either make the Python CLI
delegate to the authoritative Rust codec or retain only an explicitly labelled
test reference, not two production protocol owners. Preserve existing tests.

### B. Linux desktop / Tauri first

Reuse `ui/` components and existing session/channel semantics. Wrap them in a
new Tauri 2 app; preserve standalone browser/proxy use. Do not silently bind an
unauthenticated network service just because desktop IPC now exists.

Use CPAL native audio with bounded SPSC buffers and a Rust worker. Start with
ALSA support and test PipeWire-native routing separately; do not reconfigure or
restart the user's sound service. Explicit device selection, rate negotiation,
gain/clipping counters, route identity, disconnect recovery and conservative
playback gain precede microphone use. Rubato handles host resampling/clock drift
outside callbacks. UI receives bounded/decimated views at a proposed 10–30 Hz;
the audio engine continues correctly if plots freeze or the window is hidden.

Tauri commands: enumerate capabilities, configure, start/stop experiment,
enqueue packet, arm/disarm and request PTT. Native permission scopes expose only
those commands to bundled content. Plot packets use batched binary channels
where practical; session recording stays in the Rust worker, not the WebView.

Voice-FM first hardware adapter is a documented audio/PTT radio with a suitable
USB sound interface; the exact radio is an M0 selection gate. Optional Linux
SoapySDR begins receive-only, verifies stream rates/gain/overload, then enables
TX only for a supported device/profile. An RTL-SDR is not a TX device.
Direct-FSK desktop control initially uses the ESP32 packet endpoint, not generic
Linux SPI availability. Every surface records where the processing executes.

### C. Classic ESP32: two firmware adapters, one core

**First route: IDF-owned app + Rust static library.** Keep C/ESP-IDF responsible
for audio/peripheral lifetime and tasks; link bounded Rust processing through a
reviewed C ABI. No unwinding across FFI; validate slice lengths, alignment,
ownership, sample formats, aliasing and return codes. A panic must not leave TX
keyed. Pin the matching Xtensa Rust compiler/target and link/ABI flags.

Use an explicit firmware app, not an unreviewed rewrite of `sensehub.ino`.
Reuse installed IDF v5.5.1 initially. A later Rust-owned IDF app can use
`esp-idf-hal`/`sys` and optionally `svc`, but only after version compatibility is
demonstrated. Both are adapters to the same portable algorithm crates.

Prefer external I2S ADC/DAC or codec for the first reproducible voice fixture;
I2S DMA ping-pong buffers, one owner per peripheral, no sample-clock bit-banging.
Exact part, voltage, pin multiplexing, DMA constraints and board revision must
be recorded. Built-in ADC/DAC is a later measured low-cost variant; do not
conflict with Wi-Fi/ADC or flash/PSRAM-owned pins. Start with networking disabled
for local audio timing measurements, then test coexistence deliberately.

Direct FSK uses SPI and radio IRQ/status with bounded timeouts. Audit CC1101
TX/FIFO/recovery before adopting; consider RFM69W if no hardware is fixed and its
spike is stronger. Two documented matched boards are needed for acceptance.
Do not implement RF with a GPIO wire or assume a packet transceiver supports
analogue voice FM. Codec and radio queues have separate budgets.

**Second route: esp-hal bare-metal.** Separate target `xtensa-esp32-none-elf`,
same vectors and external I/O contracts. Current 1.2.2 excludes silicon <v3.0;
inventory boards before assigning this route. For older boards test an IDF
compatibility profile or explicitly qualify a historical HAL—never silently
claim current support. Blocking and async APIs are possible; pick the simplest
that meets DMA/IRQ requirements. Add Embassy only if needed, not as a compulsory
core runtime. Unsupported I2S details are a bounded driver contribution gate.

Pure DSP processing, packet state and local voice/AFSK must run without a PC.
Remote/split operation is additional: host can execute heavier IQ analysis while
ESP32 owns timed I/O or packet-radio control. General wideband RF SDR on classic
ESP32 is not an initial performance commitment.

### D. Android / Tauri second

First establish an arm64 APK running the same offline vectors and remote ESP32
packet controls. Then add native CPAL/AAudio PCM with API 26 as the proposed
minimum for this backend. Freeze SDK/NDK/Gradle/JDK/Tauri/Rust versions together;
Tauri mobile builds are not Linux binaries copied to a phone.

Use a thin Tauri Kotlin plugin for microphone permission, audio focus/routes,
Activity context/lifetime and USB-host permission where required. Verify CPAL
context initialization and dependency-version unification; do not assume that
Tauri supplies the exact context the audio backend expects. Audio callbacks and
DSP remain native Rust; Kotlin/JS must not transport every sample.

Support foreground operation first. On interruption, permission revocation,
route loss or backgrounding, stop/dekey and record a gap. No background-mic or
background-transmit guarantee without a separately reviewed foreground-service
design. Request unprocessed capture where available and record actual processing;
phone AGC/echo cancellation/noise suppression can destroy modem tones.

First physical radio route is remote ESP32; USB audio/radio control follows on
an exact tested phone/interface. Do not assume desktop serial/SoapySDR libraries
work with Android USB permissions. Bluetooth headset audio and high-rate USB
SDR are deferred. Test touch PTT release/cancel, screen rotation and disconnect.
Custom full-duplex Bluetooth streaming to classic ESP32 is a separate explicit
track below, not Bluetooth-headset audio routing.

## 5. Milestones, dependencies and exit tests

Each row is a future bounded task, not work already implemented. Claim separate
Frog locks when starting it; no need to pre-claim the entire roadmap.

| ID / suggested task slug | Depends on | Deliverable | Exit evidence |
|---|---|---|---|
| M0 `sensehub-radio-platform-spikes` | none | Inventory silicon/boards; select voice radio, codec and packet-module candidates; crate/toolchain compatibility report | Native + Xtensa no_std compile, IDF staticlib link, v5.5.1 compatibility result, bare-metal revision decision; no RF needed. Pin only tested combinations. |
| M1 `sensehub-radio-core-vectors` | M0 core toolchain result | SB-v1 codec, bounded queues, sample/config contracts and versioned AFSK/direct-FSK profiles | Python parity, all byte values, empty/max payload, CRC failures, queue refusal, sample gaps, arbitrary chunks, no post-init allocations; core compile on native/Xtensa and RISC-V smoke. |
| M2 `sensehub-radio-offline-modems` | M1 | Headless FM voice, AFSK/FM and direct-FSK runner | Reference tone/voice fixture recovery, decoded packets without supplied timing, seeded impairment sweeps and rejection tests; numerical tolerance recorded per backend. |
| M3 `sensehub-radio-tauri-linux` | M2 | Linux Tauri shell + file replay + live CPAL audio + plots | Both radio families available as simulations; missing device/rate/permission and UI stall tests; package/install smoke in a clean Linux environment. |
| M4 `sensehub-radio-esp32-local` | M1–M2, selected I/O | IDF/Rust standalone I2S voice/AFSK and packet-radio service | Actual classic-board DMA/clock/queue measurements; same packet vectors; cold boot, stop/start, watchdog/dekey and no host dependency for local processing. |
| M5 `sensehub-radio-driver-hil` | M3 + M4, selected hardware | Voice-FM and direct-FSK conducted hardware links + Linux control | Two-endpoint payload logs, voice reference recording, bounded faults/unplug/PTT timeout; CC1101 contribution or alternative explicitly accepted. |
| M6 `sensehub-radio-esp-hal-parity` | M4; revision/I2S gate | Bare-metal Rust adapter for qualified classic boards | Same core vectors, codec DMA test and packet HIL suite; record exact supported silicon. IDF lane remains supported, not replaced. |
| M7 `sensehub-radio-tauri-android` | M3 + M4 remote contract | Android offline/local audio/remote radio surfaces | arm64 APK, physical-device mic/USB route tests as supported, permission denial/revocation, rotation, suspend/dekey, same vectors/log schema. |
| M8 `sensehub-radio-book-evidence` | corresponding tested milestone | Reproducible labs, diagrams and evidence references | Book build/verify, links to exact commits/configs/vector hashes; simulation vs hardware vs RF clearly distinguished. |
| M9 `sensehub-radio-bluetooth-duplex` | M1 framing/contracts, M4 IDF I/O, M7 native Android audio; Bluetooth spike may start earlier | Android↔classic ESP32 simultaneous bidirectional PCM/data streaming | B0-BT–B4-BT gates in section 12; physical phone/board throughput, concurrent audio, latency, fault/dekey and coexistence evidence. No full-duplex RF claim. |

M4 firmware work can proceed alongside M3 once M2's contracts are stable; Android
does not delay Linux. M6 is an explicit support track, but blocked boards must
remain labelled unsupported rather than held to an impossible current-HAL claim.

### Numerical and performance acceptance

- Noiseless simulation: at least 1000 deterministic small frames per profile,
  zero lost/corrupt accepted frames, across varied block splits and acquisition
  offsets; empty/max cases tested separately. Negative tests include truncated
  frames, missing preambles, noise-only input and wrong profile.
- FM: known-tone gain/frequency, DC/fade response and chunk continuity tests;
  voice fixture comparison compensates declared filter delay. Publish measured
  error/SNR and chosen tolerances, not just subjective intelligibility.
- Sweep SNR, carrier offset and clock mismatch independently before combinations;
  record BER before CRC and valid unique packet rate after CRC where measurable.
  Exact impairment operating envelopes are outputs of M2, not guessed guarantees.
- Initial real-time budget target: 10 ms processing block, measured p99 worker
  DSP time <5 ms at the selected profile, plus observed maximum and explicit
  underrun/overrun counts during a 30-minute bench run. This is not a hard
  worst-case bound; reject or reduce rates if deadlines are missed.
- Measure fixed memory, stack high-water marks, DMA buffers and queue depth.
  Proposed baseline core + working buffers <=64 KiB, excluding platform/SDK/UI;
  revise explicitly after M0. Do not assume PSRAM or allocate 4096-byte frames on
  an interrupt stack. Measure end-to-end voice latency separately from block time.
- Queue/backpressure, timestamp gaps and all TX exits must be observable even
  when the surface disconnects. Never replace lost samples with unmarked zeros.

## 6. Validation boundaries and reproducibility

Host tests prove mathematics/contracts. Existing patched QEMU proves digital
GPIO/MMIO/guest loopback only: it does not validate I2S DMA, SPI radio behavior,
analogue audio quality, RF timing or performance. Use recorded samples/mocked
SPI for CI; physical boards and a reviewed conducted setup for those boundaries.
No new RF model or broad emulator peripheral rewrite is required by this plan.

Native CI: offline-after-fetch locked builds, unit/property/fuzz/vector tests,
format/lint and callback-allocation checks. Cross builds: separate toolchain
lanes for Xtensa IDF, Xtensa bare metal, Android arm64 and a RISC-V smoke target.
Host Rust and Espressif Rust need not be the same compiler; choose a compatible
portable-core language/MSRV subset and compile it on both. Latest releases in
the assessment are not a compatible compiler matrix until M0 proves one.

Extend the existing private toolchain installation/SBOM approach with `espup`,
the exact Espressif compiler release, rust-src, link tools, target libraries and
board flasher, plus desktop/Android toolchains. Record target triples/features,
Cargo.lock and published checksums, patched driver revisions, SDK/NDK/native
dependencies and vendor blobs. Generate separate build and delivered-artifact
SBOM scopes; never represent merely shortlisted crates as installed software.
Supply cached sources for repeatable offline tests; do not promise hermeticity.

## 7. Hardware decisions, operating conditions and book ownership

M0 needs the available classic ESP32 board models/silicon revisions, audio parts,
radios, SDRs and Android phone/API level. Until then, require capability-selected
adapters rather than inventing pinouts or buying modules. Select documented
voice-radio audio levels/PTT behavior and packet-radio band/variant before
wiring. Start with reviewed isolation/attenuation/load arrangements; never
connect TX directly into a receiver or soundcard input. RF remains disarmed by
default; any on-air test requires jurisdiction/equipment conditions recorded.
No universal 433 MHz permission or 30 m performance claim.

The book is in `../school-scarcity-wireless-hacking/001-opencode-draft/`:

- `content/ch07-protocols-dsp.mdx`: accumulated-phase FM, signal units, recovered
  timing and verified synthetic voice/packet examples.
- `content/ch08-scrap-laboratory.mdx`: audio/radio interface characterization and
  distinguishing generated signals, measured samples and radiated spectra.
- `content/ch09-projects.mdx`: extend project 3's 700/900 Hz example, and project
  1's radio bring-up record; keep the separate book CRC-8 example distinct from
  SenseHub SB-v1 CRC-16. Reuse explicit vectors rather than silently changing it.
- `content/ch06-regulatory.mdx`: operating-condition record for selected hardware.

SenseHub owns working algorithms/profiles and vector generators; the book owns
explanation and references immutable generated evidence. Do not copy production
modem logic into the manuscript. Book edits require its own instructions/task
and build checks; this planning task does not alter the manuscript. Likewise,
remote-android capture integration remains a separate proposal, not a dependency
on operating a native Tauri Android audio engine.

## 8. Book extensions: keep the nine-chapter teaching spine

Extend **Salvage to Signal**, rather than append an unrelated software manual.
Keep stable section IDs, the editorial outline, neutral safety guidance and the
distinction between proposals, simulation, conducted measurements and on-air
observations. The following are planned edits, not claims of completed labs.

| Manuscript unit | Planned extension | Evidence/dependency |
|---|---|---|
| Frontmatter + ch01 introduction | Three-mode lab map; Linux-first, classic ESP32 and secondary Android routes; what works today versus proposed | M0 inventory and milestone status; no unsupported hardware promises |
| ch02 bird perspective | Signal-chain diagrams separating voice FM, AFSK-through-FM and direct FSK; local/remote/split execution | M1 contracts; distinguish PCM, IQ and application packets |
| ch03 lost and found | Salvage identification checklist for ESP32 silicon, codecs, USB audio and radio modules; reuse/repair versus optional purchase | Actual M0 parts inventory, voltage/interface documentation; no invented pinout |
| ch04 scrap bench | Audio level/clipping and loopback procedures, I2S/SPI ownership, normally-off PTT and watchdog fault tests | M3–M5; reviewed isolation/load setup before physical connection |
| ch05 antennas | Explain why audio/baseband success is not an antenna/range result; selected-radio connector, load and attenuation record | Selected band/hardware; no new range claim without measurements |
| ch06 regulatory | Per-experiment jurisdiction, band, equipment, power/duty-cycle and operating-condition worksheet; simulation/conducted/on-air distinction | Conditions reviewed before any RF work; do not imply conducted testing is universally exempt |
| ch07 protocols/DSP | Accumulated-phase FM, discrimination, sample clocks, 700/900 Hz AFSK timing recovery, direct-FSK envelopes and CRC distinctions | M1–M2 seeded vectors, noise/offset sweeps and failure cases; retain book CRC-8 alongside named SB-v1 CRC-16 |
| ch08 scrap laboratory | Linux audio reference lab; standalone ESP32 timing/memory lab; comparative FM/AFSK/direct-FSK measurements; Android interruption lab later | M2–M7 exact configurations, sample files, uncertainty and explicit missing observations |
| ch09 projects | Extend project 3 from synthetic tones to acquired packets; extend project 1 with selected packet-radio bring-up; add staged voice/PTT and remote-control variants within existing projects | Offline route first, then conducted hardware; expected outputs, stop/recovery and troubleshooting for each step |
| Appendix + sources | Reproducible commands, pinned toolchains/crates, SBOM scopes, profile/MTU tables, evidence index and OSS contribution guide | Immutable commits, vector/sample hashes, licenses and known limitations |

Author narrative explanations and a small set of reusable diagrams, not a dump
of APIs. Each lab needs prerequisites, actions, expected observations, refusal
cases and recovery. Link to SenseHub-owned code and generated artifacts; do not
fork modem implementations into book snippets. Capture evidence during M2–M7,
then update the relevant chapter incrementally: M8 is not a final documentation
cleanup after implementation.

English is the initial revised edition. Swedish and Greek content must remain
buildable and retain their language/navigation behavior; mark new untranslated
material honestly rather than silently presenting old text as current. Translation
of the new material is a separately estimated workstream.

## 9. Move book rendering to ragbaz meta typesetting

### Target and inspected baseline

Use the shared **Markdoc/ragbaz document surface and sci/Tufte typesetting**,
with `meta.ragbaz` owning hosting/routing and `ragbaz-common` owning reusable
rendering. The book repository continues to own manuscripts, editorial order,
figures, sources and publication decisions. This is not a plan to introduce
Typst, a Book IR, executable MDX or a second copied renderer.

Inspection on 2026-10-16:

- The book currently parses declarative MDX directly into semantic HTML, with
  local SVGs, MathML, cross-references, chapter navigation, language editions and
  whole-book A5/A4 browser printing. Its active instructions explicitly require
  this path today. Migration must deliberately amend those instructions at
  cutover, not silently break them.
- `../meta.ragbaz/renderer.lock.json` pins shared renderer commit
  `6b2861713d2fea269248fa1d082704481c8f6611`; its build requires an exact clean
  shared checkout. The current working `ragbaz-common` tree differs from that
  pin. Assess the pinned source via Git; do not reset the working tree or assume
  a feature absent there is absent from the published dependency.
- At that pin, `src/content/markdoc-ragbaz.js` provides data-only frontmatter,
  semantic dialects, bounded parsing, source/asset integrity and diagnostics.
  The package builder produces template surfaces, **not a demonstrated full-book
  build**. Image nodes are inert, relative links are made inert, heading IDs are
  positional, and the built-in dialect vocabulary is smaller than the book's.
  Math/figure/whole-book parity therefore remains to be implemented or proved;
  a similar visual appearance is not parity.

### Ownership and compatibility contract

Keep `book.yml` authoritative for order/languages initially. Add a book-owned,
deterministic AST-based conversion from the restricted MDX vocabulary to
declarative Markdoc; generated Markdoc is disposable, not a second editable
manuscript. Reject unknown constructs with source locations. Do not convert with
regex substitutions or execute imports/expressions. Once the entire book passes
parity, choose in an explicit editorial decision either to retain this adapter
or move canonical authoring to Markdoc and retire it. Never maintain two
authoritative manuscripts.

Shared renderer additions must be content-neutral and separately reviewed:

- Stable caller-declared IDs and safe chapter/whole-book link resolution, including
  existing public anchors and cross-language references. Do not weaken general
  URL/resource policy to admit arbitrary relative resources.
- Explicit verified local figure embedding with alt/caption/numbering, bounded
  SVG handling and no scripts, external references or network fetches. Preserve
  local/offline assets rather than making authors depend on live remote images.
- Declarative lab/outcomes/model/safety/law/voice blocks, units/terms, source
  references and sidenotes with linear, accessible print/mobile fallbacks.
  Safety and law must remain in the main reading path.
- MathML or an equivalently accessible reviewed local math path, fenced code,
  tables, figure references and deterministic numbering. Fail publication on
  unsupported content/diagnostics rather than dropping it.
- Chapter and collected-book layouts, language menus, reader controls, responsive
  navigation, sci/Tufte notes and A5/A4 print profiles without clipped code/tables.

These belong in `ragbaz-common` only when generally reusable. Book-specific
ordering, labels and conversion stay in the book; deployment prefixes, headers
and routing stay in `meta.ragbaz`. Update the renderer pin only to an intentionally
reviewed compatible commit. Publication and deployment require their own task;
this plan does not authorize deployment or select a permanent book URL.

### Migration slices and acceptance gates

| Slice | Work | Exit gate |
|---|---|---|
| B0 inventory/parity fixture | Count chapter/section anchors, figures, sources, math, boxes and links across languages; capture old outputs and representative print proofs | Checked-in compatibility checklist and small fixtures with expected semantics; decide permanent route/redirect contract before cutover |
| B1 pilot | Convert ch07 and a short lab/figure/sidenote fixture; exercise the pinned sci/Tufte surface | Equivalent visible text, working math/figures/references, zero unexplained diagnostics; desktop/mobile and A5/A4 proof |
| B2 shared gaps | Implement/test generic ID, resource, semantic-block and layout gaps above, with refusal/security tests | Shared offline test suite passes; verified assets and stable links; no executable manuscript path or copied renderer |
| B3 complete book | Adapt all nine chapters, frontmatter/appendix and existing language editions; generate chapter pages and one printable book | Inventory parity for text/anchors/figures/math/sources; no broken internal links; language navigation and keyboard reading pass |
| B4 package/cutover | Reproducible book package with renderer/source/asset hashes, provenance and license inventory; meta routing/headers/smoke tests; redirects and rollback | Old public anchors resolved; clean pinned renderer build and local Worker smoke; reviewed visual/print proofs and explicit publication approval |

Keep the old publisher runnable during B0–B4 for comparison and rollback; this
is a temporary migration harness, not permission for permanent duplicate
production pipelines. Retire the old render path only after parity and the
publication decision, preserving historical sources/provenance. Continue
`npm run build` / `npm run verify` under current book instructions; introduce
equivalent migrated verification before changing those instructions. A browser
print proof is the initial print acceptance: automatic PDF production, press-ready
pagination/indexing and a new paged-media engine are out of scope.

## 10. Effort estimate and delivery order

**Planning ranges, not measured velocity or fixed-price commitments.** One
person-day means roughly six focused engineering/editorial hours. Assume an
experienced Rust/embedded/web developer, existing prototype reuse, two available
matched radio endpoints, one classic ESP32 revision qualified for each promised
lane, one Linux machine and one Android test phone. The ranges include ordinary
tests, review, reproducibility and lab write-up; exclude purchasing/shipping,
regulatory approvals, translation, upstream review latency and extended field
campaigns. No autonomous parallel staffing is assumed.

| Radio slice | Person-days | Main uncertainty |
|---|---:|---|
| M0 platform/toolchain/hardware spikes | 3–6 | Xtensa staticlib/IDF compatibility and silicon inventory |
| M1 contracts/codec/vectors | 3–5 | Bounded API/profile decisions and cross-target parity |
| M2 offline voice-FM/AFSK/direct-FSK | 8–14 | Timing acquisition and impairment qualification |
| M3 Linux Tauri/audio | 6–10 | Audio routing, recovery and packaging |
| M4 standalone classic ESP32/IDF | 8–14 | Codec DMA, memory/timing and peripheral integration |
| M5 two-radio hardware links | 6–12 | Driver TX/recovery and actual analogue interfaces |
| M6 esp-hal parity | 5–10 | Revision support and I2S driver completeness |
| M7 Android secondary | 7–12 | JNI/context, lifecycle, phone audio/USB behavior |
| Cross-cutting delivered SBOM/CI/release qualification | 3–5 | Native dependency closure and install tests |
| **Radio implementation subtotal** | **49–88** | Includes both firmware lanes and Android, not just desktop |

| Book/publishing slice | Person-days | Scope |
|---|---:|---|
| Chapter extensions / M8 | 10–18 | ch01–06: 2–4; ch07–09: 6–10; frontmatter/appendix/source/evidence index: 2–4 |
| B0 inventory | 1–2 | All current editions and compatibility fixtures |
| B1 pilot | 2–3 | Representative content and print proof |
| B2 shared gaps | 5–9 | Content-neutral renderer work and security/refusal tests |
| B3 full-book adaptation | 3–5 | Nine-chapter spine, existing translations, assets/links |
| B4 packaging/cutover qualification | 2–4 | Provenance, routing, rollback and final proofs |
| **Meta migration subtotal (B0–B4)** | **13–23** | Existing translations preserved; new prose translated separately |
| **Book extensions + migration** | **23–41** | No double-counting M8 in the radio subtotal |
| **Combined baseline** | **72–129** | About 14–26 full-time five-day weeks for one person |

Reserve a further **20–30%** for hardware/driver and migration unknowns: budget
approximately **86–168 person-days**, or **17–34 full-time weeks**. At two focused
days per hobby week that is roughly **43–84 weeks**, before calendar waits. These
are scenario ranges, not statistical confidence intervals. A new missing radio
driver, unsupported old silicon, or a requirement for professional pagination
triggers re-estimation rather than silently spending this reserve.

Useful smaller commitments:

- **First headless laboratory, M0–M2:** 14–25 days; both radio families simulated,
  no RF hardware required.
- **Linux audio/Tauri laboratory, M0–M3:** 20–35 days before shared release work;
  still not a validated physical radio system.
- **Linux + standalone IDF ESP32 + two-radio acceptance, M0–M5:** 34–61 days
  before the bare-metal/Android tracks, release qualification and book work.
- B0–B1 can start alongside core work once separately staffed/claimed; B2–B4
  depend on renderer parity, not radio completion. Chapter evidence publication
  depends on the corresponding tested radio milestone. With one person these
  are interleavable tracks, not a reason to subtract effort totals.

Recommended order: M0 plus B0, M1–M2 plus B1, then Linux M3 alongside standalone
M4, followed by HIL M5. With separate ownership, B2–B4 can proceed alongside
radio implementation rather than wait for M5. Publish evidence-backed English
labs incrementally. Preserve explicit M6 and M7 follow-on commitments, but do not
let secondary Android delay Linux. Re-estimate after M0/B1 (compatibility), M2
(modem quality) and M5 (hardware). The execution graph below refines this order.

## 11. Parallel delivery and AI orchestration

**Yes: develop the book and radio in parallel, but gate claims on evidence.**
The book is both a teaching product and an acceptance-test customer. Drafting a
lab early exposes missing observability, unclear profiles and unreproducible
commands before those become firmware/UI assumptions. Renderer migration is a
third track, not a prerequisite for writing or testing the radio chapters.

Three independent readiness states must remain visible:

1. **Implementation:** proposed, simulated, host-tested, board-tested or conducted
   link tested, with exact target/configuration. Never infer one from another.
2. **Editorial:** outline, draft, technically checked or evidence-backed lab.
3. **Publishing:** old-publisher verified, meta parity verified or approved cutover.

A chapter can be editorially ready before the meta migration finishes. A working
meta book can contain clearly labelled proposed hardware labs. Neither event
means the radio is hardware-qualified. Migration must not freeze the manuscript
for weeks: capture a baseline revision, then rerun conversion/parity for each
subsequent manuscript change.

### Dependency waves and executable task slices

Each package below is a suggested future Frog task, not a preclaimed task or
authorization to implement it now. Keep individual slices small enough for one
reviewable result, usually about 0.5–2 focused person-days; split larger rows.

| Wave / gate | Radio packages | Book / publishing packages in parallel | Join condition |
|---|---|---|---|
| W0 discover | M0 native/Xtensa link spike; separate board/codec/radio inventory and driver audit | B0 vocabulary/anchor/asset inventory; outline Linux/offline/ESP32 labs and required evidence | Toolchain result, supported-board decision, compatibility checklist; human hardware decisions recorded |
| W1 freeze contracts | M1 packet codec/vectors, sample/profile contracts, capability/TX state specification | B1 ch07 conversion pilot; draft signal-chain explanation and lab acceptance criteria against the proposed profiles | Reviewed versioned contracts/vectors; pilot identifies renderer gaps; no hardware claim |
| W2 prove algorithms | M2 FM reference and AFSK/direct-FSK decoder slices; independent vector/impairment tests | B2 shared renderer gaps; ch07 offline narrative, diagrams and exact reference commands | Headless runner passes M2; ch07 examples reproducible; renderer changes pass separate security tests |
| W3 implement adapters | M3 Linux replay/audio/Tauri **alongside** M4 IDF/I2S/SPI firmware after M2 | B3 full-book adaptation after B2; ch04/ch08 bench procedures and Linux lab evidence | Linux reference usable; board timing/queues measured independently; meta full-book parity reviewed |
| W4 join physical paths | M5 conducted voice/packet links and Linux-to-ESP32 integration | B4 packaging/route/rollback qualification when B3 passes; ch08/ch09 measured results and troubleshooting when M5 passes | Two-endpoint evidence and fault/dekey tests; separate approval for publishing/deployment |
| W5 broaden support | M6 bare-metal parity and M7 Android after their own gates; separate owners if available | Corresponding platform lab variants, appendix/support matrix and final English technical review | Target-specific acceptance; no inherited support claim from Linux/IDF |

The graph, rather than wave numbering alone, controls when work can start:

```text
M0 toolchain -> M1 contracts -> M2 offline proof -> M3 Linux ----+
                                         +----> M4 IDF -------+-> M5 integrated HIL
                                                |                 |
                                                +-> M6 esp-hal    +-> measured book labs
M3 + M4 remote contract ----------------------------> M7 Android

B0 inventory -> B1 pilot -> B2 renderer gaps -> B3 all editions -> B4 cutover gate
      |             |                              |
      +-> early lab drafts <- M1 contracts         +-> independent parity review
                   |
M2/M3/M4/M5/M6/M7 evidence -> relevant chapter technical check -> publishable lab
```

M4 also requires selected I/O; M5 requires both M3's control path and M4's device
path for integrated acceptance. M6 requires the silicon/peripheral qualification
gate. Android implementation is lower priority, even when dependency-ready.
Early Tauri scaffolding or mocked firmware adapters may be separate experiments,
but do not count as M3/M4 completion or force the core API before M1–M2 stabilize.

### Safe division of work

Use a small team shape: **one integrator plus two implementation agents**, with
a reviewer brought in at joins. These are roles, not a requirement to run four
agents continuously. Start with radio/toolchains and book inventory/pilot as the
two workers; later split Linux and ESP32, then use a bounded publishing or test
worker only when files/contracts are independent. A solo human can supervise
agents, but hardware operation and acceptance remain explicit human gates.

| Role | Owns | Must not change without coordination |
|---|---|---|
| Integrator / contract owner | Task DAG, profile/API versions, shared vectors, workspace manifests/locks, integration evidence and milestone decisions | Hardware/publication scope or acceptance thresholds merely to make tests green |
| Radio-core worker | One bounded codec/DSP/state-machine slice with tests | UI/firmware copies of the protocol; unrelated analysis extraction |
| Platform worker | Linux, IDF, esp-hal or Android adapter, one per package | Shared contracts, another adapter's files or host-wide audio/toolchain settings |
| Book/editorial worker | Assigned chapters, figures, lab instructions and evidence references | Production DSP, claimed measurements or renderer security policy |
| Renderer worker | Generic ragbaz-common fixes and tests under its own repository task | Manuscript content, production route/pin changes or book-specific policy in shared code |
| Reviewer / evidence checker | Independent reproduction, refusal/fault tests, semantic/print parity | Quietly relaxing author tests or approving claims without artifacts |

Do not assign two agents to the same chapter, Cargo.lock, root manifest,
renderer pin, vocabulary definition or generated evidence index. Assign those
to a single owner and integrate contributor patches serially. Renderer work,
meta hosting work and manuscript work require separate owning-repository tasks
and locks; a SenseHub lock cannot authorize changes in those repositories.

### AI work-package and handoff contract

The orchestrator should give every worker a bounded brief containing:

```text
Task / owning repo / base commit:
Goal and explicit non-goals:
Allowed files and exclusive lock:
Depends on: contract/profile version + accepted predecessor artifacts
Input fixtures and source/provenance references:
Deliverable and exact acceptance commands:
Forbidden side effects: no flashing/RF/deploy/purchase unless separately approved
Stop conditions: contract mismatch, locked file, unsupported hardware, scope growth
Return: patch/commit, test results, artifact hashes, limitations and next dependency
```

Read the repository instructions first. Claim Frog tasks/locks before edits;
use separate branches/worktrees for concurrent writers, respecting host session
safety rules. Give workers a specific base revision, not just “use latest.”
Worktrees isolate edits, not shared hardware, daemons, caches or deployment
credentials. Serialize access to physical boards, audio devices and toolchain
installation; read-only source audits and offline tests can proceed independently.

At each handoff, require a concise evidence bundle: exact revision/diff, target,
toolchain/profile, commands and exit results, fixture/sample hashes, observed
limits and unresolved failures. Store bulky recordings as referenced artifacts
with licenses/provenance, not unreviewed binary commits. An AI-written summary is
not a substitute for logs, vectors or measured samples. Missing hardware evidence
returns **blocked/not tested**, never invented success.

The integrator runs the join tests on the combined tree; worker-local green
tests are insufficient. Changed contracts return to M1 review and notify all
consumers. Update canonical fixtures first, then adapters, then explanations;
do not let several agents resolve a mismatch by independently changing profiles.
An independent reviewer should examine decoder acquisition/negative tests,
FFI boundaries, PTT/fault exits, resource refusal behavior and publication claims.

### Practical orchestration policy and schedule expectations

- Maintain a ready/blocked/in-progress/reviewed task board. Dispatch only tasks
  whose predecessors are accepted; limit initial work in progress to two worker
  packages plus one integration/review package. More agents are useful only when
  the dependency graph exposes independent work, not when the core is unstable.
- Use an integration checkpoint after each accepted slice and before changing a
  contract, renderer pin or supported-target matrix. Stop dispatching downstream
  work when a gate fails; let unrelated book/rendering work continue.
- Ask agents to propose source-backed crate/driver fixes with minimal reproductions.
  Upstream submission/review is separate from local qualification; record any
  temporary pinned fork and a removal criterion. Never gate the whole book on an
  upstream maintainer's response.
- Human approval owns parts selection/wiring, flashing, RF setup/transmission,
  microphone capture where applicable and public deployment. An orchestration
  role does not grant these actions automatically.
- The 72–129 baseline person-days remain an effort budget, not a parallel wall-clock
  prediction. Two agents do not imply half the duration. Track actual slice cycle
  time, reviewer availability, integration/rework and hardware waits through W1;
  then forecast the remaining critical path and workload per owner. Report AI
  execution time/cost separately from human review and bench time.

**First dispatch when implementation is requested:** (A) M0 native/Xtensa/IDF
compatibility and inventory report; (B) B0 book inventory plus a ch07 pilot fixture
specification. Integrator reconciles their results into M1 and B1 briefs. This
gets both products moving without asking a chapter author to guess an API or a
firmware worker to guess which evidence the book will need.

## 12. Android Tauri ↔ classic ESP32 full-duplex Bluetooth streaming

Status: **additional proposed scope**, not implemented support. Here full duplex
means Android can send microphone PCM/data while simultaneously receiving ESP32
PCM/data, with native playback/capture and independent stream state. Bluetooth
may time-share its radio internally; the application requires concurrent flows,
not simultaneous physical-layer transmission. External voice/packet RF remains
half-duplex under the existing TX owner/watchdog contract.

### Transport choice and platform boundaries

First qualify **Bluetooth Classic SPP over RFCOMM**, using ESP-IDF's supported
Classic stack on actual classic ESP32 and an Android-native socket plugin.
This is a custom application transport, not an A2DP source/sink or HFP headset
implementation. BLE GATT is not the default PCM transport and must not be used
as an unmeasured fallback with an assumed equivalent throughput. ESP32-family
chips without Classic Bluetooth cannot satisfy this lane merely by sharing the
ESP32 name. Confirm silicon, IDF configuration, memory budget and API availability
in the compatibility spike; the esp-hal lane does not inherit IDF Bluetooth
support and is not a promised standalone Bluetooth implementation.

Use an ESP-IDF-owned firmware app with the same Rust core/FFI. The existing
Arduino SPP proposal is an input to reconciliation, not a second protocol owner
or proof of concurrent audio support. Audit actual native APIs before choosing
new crates: Android framework Bluetooth APIs and ESP-IDF callbacks can be thin
platform bindings, rather than adding a cross-platform wrapper that omits flow
control/lifecycle features. Record any added Rust/JNI/SDK dependencies and their
licenses/checksums in the corresponding SBOM scope.

Android Tauri needs a native Kotlin plugin for bonded-device selection,
connection/permissions and socket lifecycle. No Web Bluetooth dependency and no
raw PCM through per-sample JavaScript IPC. Start with user-initiated pairing and
an explicit selected device/service UUID; never silently connect to an arbitrary
nearby board. Review Android-version-specific Bluetooth permissions (including
Android 12+ connect/scan rules where applicable), denial/revocation and discovery
requirements on the exact SDK/device matrix. Keep audio permission independent.
Use authenticated/encrypted pairing where available; bonding alone does not
complete SenseHub's unfinished application authentication. Untrusted peers must
not gain RF arming privileges; live RF control stays blocked until its separate
authorization contract passes review and tests.

### Native data path and bounded protocol

```text
Android mic -> native audio queue -> framed RFCOMM writer -> ESP32 RX queue -> I2S out / DSP
Android out <- native audio queue <- framed RFCOMM reader <- ESP32 TX queue <- I2S in / DSP
                                      control/status frames share the connection
```

Choose the smallest safe Kotlin/JNI↔Rust buffer boundary during the spike. Keep
socket blocking I/O off the UI/audio threads, with concurrent reader/writer tasks
and bounded queues. ESP32 Bluetooth callbacks only enqueue/copy bounded work;
DSP, I2S DMA and transport workers have separate ownership and budgets.

- Negotiate a versioned session with channel IDs, PCM format/rate, frame size,
  maximum frame length, capabilities and per-direction credits. RFCOMM is a byte
  stream: implement incremental length-delimited parsing and arbitrary read
  splits/coalescing. Reject malformed lengths before allocation. Do not overload
  SB-v1 packet framing or acquisition SH framing with new sample-stream semantics.
- Baseline spike: **16 kHz mono signed 16-bit PCM in each direction**. That is
  32,000 payload bytes/s per direction, **64,000 bytes/s combined** before framing,
  control and retransmissions. Treat this as a qualification target, not an
  achieved SPP rate. Start with 20 ms frames (640 PCM bytes), adapting to measured
  scheduling and buffering rather than assuming one socket read equals one frame.
- Each direction has its own sequence/sample counter, clock domain, gap/reset
  markers, credits and jitter buffer. Measure drift and use bounded host
  resampling where needed; receipt timestamps are not shared ADC sample times.
  Expose queue age/high-water marks, throughput, drops and playback underflows.
- Multiplex control, telemetry, application packets and audio with bounded frame
  sizes and a fair scheduler. Stop/disarm/watchdog traffic takes priority; neither
  writer may queue seconds of audio ahead of control. Reserve control capacity;
  keep the device-local TX lease authoritative even if RFCOMM stalls.
- Audio deadlines use bounded buffering and explicit stale-frame drops/gap
  markers, not unbounded reliable backlog. Packet/control overflow refuses
  explicitly. Reconnect starts a new session, flushes stale audio/commands and
  requires fresh arming; never replay queued PTT automatically.
- If raw PCM misses budgets, explicitly negotiate a reduced-rate profile and
  measure again. A speech codec can be a later licensed/OSS-reviewed voice option,
  but must not silently encode AFSK/modem PCM: lossy speech processing may destroy
  tones. Preserve raw/modem-safe and voice profiles as distinct capabilities.

### Execution order, parallel packages and acceptance

Use `B0-BT` etc. to distinguish these packages from book migration B0–B4.

| Package | Dependencies / parallel work | Acceptance evidence |
|---|---|---|
| B0-BT feasibility | After M0 board inventory; alongside M1/B1. Android socket worker and IDF SPP worker can use a frozen synthetic-stream fixture | Actual phone/board concurrent sequence-tagged traffic at target load; measured per-direction and combined throughput, queue growth and disconnect recovery; exact stack/SDK configuration |
| B1-BT framing | M1 sample/control contract plus B0-BT findings; one protocol owner | Chunking/length/credit/fairness tests, fuzz/refusal cases, synthetic duplex replay, bounded memory and explicit session reset |
| B2-BT embedded audio | M4 codec/DMA and B1-BT; parallel with Android audio glue | Simultaneous board I2S capture/playback plus transport, memory/stack/underrun measurements; no host DSP dependency for local core |
| B3-BT Android audio | M7 audio/lifecycle and B1-BT; joins B2-BT | Concurrent capture/playback with socket traffic; route/focus/permission/background handling, queue/drift telemetry, stable native buffering |
| B4-BT integrated qualification | B2-BT + B3-BT | 30-minute duplex bench run with no unbounded backlog; measured p50/p95/p99 latency and discontinuities; stop/dekey and phone/board reboot/disconnect tests |

Initial qualification target: sustain the baseline payload concurrently in both
directions for 30 minutes with no observed audio underruns/overruns in the nominal
bench condition. Publish failures rather than masking them. A provisional
one-way transport-plus-buffering p95 budget is **150 ms**, excluding codec/DSP
group delay; measure end-to-end acoustic latency separately. Revisit this budget
after B0-BT; it is not low-latency monitoring or a guaranteed wireless bound.

Test Wi-Fi disabled first, then deliberate Wi-Fi/Bluetooth coexistence with
actual ESP32 CPU/memory/I2S load. Log environment and interruption behavior; no
range guarantee. Use synthetic/recorded audio before human microphone capture.
Acoustic echo/feedback can make simultaneous mic/speaker operation unusable even
when transport passes: qualify a headset/isolated loopback first, and treat
speakerphone echo cancellation as separate work. For AFSK preserve unprocessed
PCM where available and record any unavoidable phone processing.

Extend ch02 with the duplex transport diagram, ch07 with framing/clock domains,
ch08 with a reproducible bidirectional Bluetooth bench, and ch09 with Android
remote-operation steps after B4-BT. Distinguish transport duplex from RF duplex in
all diagrams and UI labels. The AI orchestrator can dispatch synthetic Android
and IDF endpoints in parallel only after their framing fixture is frozen; one
owner integrates the protocol and serializes access to the phone/board pair.

### Incremental effort and priority

Beyond the existing M4/M7 audio foundations, budget **9–16 person-days** for M9:
feasibility 2–3, framing/queues 2–3, native endpoint integration 3–6, integrated
fault/performance qualification 2–4. Add **1–2 days** for the Bluetooth book lab.
These are incremental, not another estimate of all Android/I2S work. A missing
SPP/API feature, codec requirement or new application-security design triggers
re-estimation. Background streaming/service support remains excluded.

The combined baseline therefore rises from 72–129 to **82–147 person-days**;
with the same 20–30% contingency, approximately **98–191 person-days**. Parallel
agents do not directly convert this effort to elapsed time. Run B0-BT early to
retire throughput risk, but keep full M9 integration behind the Linux-first
reference and M4/M7 foundations. Hardware shortages must not block book/meta
work or offline radio progress.

## Next executable slice

Start M0 with **native + classic-Xtensa portable-core build spikes and an IDF
Rust static-library link against the installed SDK**, then select hardware from
the actual parts inventory. Resolve the revision-3 bare-metal constraint and
the CC1101 TX gap before advertising either as supported. M1–M2 deliver the first
usable radio laboratory without requiring RF hardware or a GUI rewrite.
