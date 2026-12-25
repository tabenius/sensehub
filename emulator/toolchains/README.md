# Pinned ESP32 build tools and SBOM

The project toolchain prefix defaults to
`~/.local/share/sensehub/toolchains/` (or `$XDG_DATA_HOME/sensehub/toolchains`).
No shell startup files, system Python, desktop services or installed OS packages
are changed. The initial setup refreshed APT indexes, then **downloaded and
extracted** development/runtime `.deb` files into `host-deps/root/`; it did not
run an APT package installation or OS upgrade.

## Run the installed tools

From the SenseHub root:

```sh
python3 emulator/toolchains/run.py qemu --version
python3 emulator/toolchains/run.py idf --version
python3 emulator/toolchains/run.py idf -C emulator/firmware -DIDF_TARGET=esp32 build
python3 emulator/toolchains/run.py idf -C emulator/firmware merge-bin -o flash.bin --fill-flash-size 2MB
python3 emulator/toolchains/run.py test
```

`test` enables both the real-QEMU MMIO test and the firmware boot/burst-loopback
test. These are headless, use private temporary sockets and copy-on-write flash,
and stop only their own child emulator. No board is flashed or radio enabled.

`run.py --home /another/prefix …` selects a different installation. Environment
variables apply only to the child command, not to your shell. The runner adds
the installed compiler tools, IDF Python environment, CMake/Ninja and private
library/header/pkg-config paths. The main firmware/Arduino project is separate
from this small ESP-IDF fixture.

## Pins and inventory

- `pins.json`: ESP-IDF **v5.5.1**, exact SDK/QEMU Git revisions, Python **3.12.12**,
  bootstrap package versions and QEMU configure flags.
- `installed.lock.json`: observed Python package versions/metadata fingerprints,
  vendor tool archives and private Debian archive URLs + SHA-256 digests.
- `toolchains.cdx.json`: **CycloneDX 1.6 build-environment SBOM**. Includes SDK
  and initialized recursive submodules, QEMU and fetched subprojects, the local
  GPIO overlay, Espressif tool distributions (including Xtensa GCC/GDB, ULP
  tools and OpenOCD), Python environments, selected host prerequisites, emulator
  ROM and built executable/firmware artifacts.

Hashes are labelled by their actual target: vendor/deb **archive**, installed
interpreter **executable**, overlay **file**, built **artifact**, or installed
Python **METADATA**. A Python metadata fingerprint is **not** a wheel checksum.
The QEMU source revision is upstream; the SBOM separately fingerprints its local
tracked diff, modified header and added/overlaid files.

This is deliberately **not** a full-product SenseHub SBOM, firmware linked-code
inventory, exhaustive OS dependency closure, vulnerability scan, or license
clearance. Checked-out SDK modules include unused/target-specific and binary-only
vendor modules; inventory does not mean they were linked into the fixture.
Dependency edges show environment/source containment and known build inputs;
they do not claim a complete transitive package dependency resolution. CycloneDX
composition is explicitly `incomplete`. Vendor-declared tool licenses are
included where supplied; missing license assertions are not invented.

## Reinstall

Tested platform: Linux amd64, Kali rolling, native GCC 16. The installer expects
`uv`, `git`, `dpkg-deb`, `pkg-config`, a working native compiler and ordinary
system build prerequisites. It never invokes `sudo`:

```sh
python3 emulator/toolchains/install.py
```

It fetches exact Git revisions, restores the recorded Python package versions,
verifies archive hashes, extracts private build dependencies, builds QEMU,
builds the fixture and runs integration tests. Existing checkouts at different
revisions or differing overlays are refused rather than reset. Pin updates are
deliberate edits, not automatic upgrades.

The interpreter comes from `uv`'s python-build-standalone distribution. Its
observed build release and executable fingerprint are in the SBOM; requesting a
Python version via `uv` is not itself a byte-for-byte distribution build pin.
Python package **versions** are restored, not hash-locked wheels. Rolling Debian
mirrors may eventually remove the recorded packages, so retain the verified
archive cache. Source/configuration and build inputs are recorded, but builds
are **not hermetic or claimed byte-reproducible** across machines.

The headless QEMU build uses libgcrypt, Pixman, GLib and libslirp. The Espressif
ESP32 target forces the slirp backend on even with `--disable-slirp`; the pin
therefore explicitly enables it. Tests use `-nic none`. A narrowly scoped
`-Wno-error=discarded-qualifiers` accommodates GCC 16/header const-correctness
changes in QEMU's older DTC subproject without editing third-party sources.

## Regenerate / validate

After a successful build:

```sh
python3 emulator/toolchains/sbom.py
~/.local/share/sensehub/toolchains/bootstrap-python/bin/python \
  emulator/toolchains/validate_sbom.py
```

Generation checks installed SDK/QEMU revisions, compares overlay contents,
verifies vendor archive hashes against pinned `tools.json` and Debian archives
against APT metadata. It refuses mismatches instead of producing a best-effort
SBOM that conceals missing inputs. Review generated changes before committing.

Validation uses `jsonschema` and cached official schemas, with no network calls.
The initial schemas are from CycloneDX specification tag `1.6`, files
`schema/bom-1.6.schema.json`, `schema/spdx.schema.json` and
`schema/jsf-0.82.schema.json`, cached in the toolchain prefix's `schemas/`.
On another installation, download those three official files to that directory
before running the validator. It also checks duplicate/dangling dependency refs.
