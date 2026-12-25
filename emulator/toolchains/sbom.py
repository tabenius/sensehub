"""Inventory the installed emulator BUILD environment as CycloneDX 1.6.

No vulnerability or license audit is implied. This is not a firmware link-map
SBOM or an inventory of the whole SenseHub product. No network access is used.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import quote

from run import DEFAULT_HOME, ROOT, environment


def output(*args, **kwargs):
    return subprocess.check_output(list(map(str, args)), text=True, **kwargs).strip()


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def component(name, version, ref, *, kind="library", purl=None, digest=None, url=None, properties=None):
    result = {"type": kind, "name": name, "version": version, "bom-ref": ref}
    if purl:
        result["purl"] = purl
    if digest:
        result["hashes"] = [{"alg": "SHA-256", "content": digest}]
    if url:
        result["externalReferences"] = [{"type": "distribution", "url": url}]
    if properties:
        result["properties"] = [{"name": key, "value": str(value)} for key, value in sorted(properties.items())]
    return result


def inventory(home):
    home = Path(home).resolve()
    pins = json.loads(Path(__file__).with_name("pins.json").read_text())
    env = environment(home)
    root_ref = "sensehub:emulator-build-environment"
    components, edges = {}, {root_ref: set()}
    lock = {"formatVersion": 1, "scope": "emulator build environment, not shipped firmware", "archives": [], "python": {}}

    def add(item, parent=root_ref):
        ref = item["bom-ref"]
        if ref in components and components[ref] != item:
            raise ValueError(f"conflicting component {ref}")
        components[ref] = item
        edges.setdefault(parent, set()).add(ref)
        edges.setdefault(ref, set())
        return ref

    for directory, pin_key, name in (("qemu", "qemu", "Espressif QEMU + SenseHub GPIO"),
                                     ("esp-idf", "esp-idf", "ESP-IDF")):
        checkout = home / directory
        commit = output("git", "-C", checkout, "rev-parse", "HEAD")
        if commit != pins[pin_key]["revision"]:
            raise ValueError(f"{name} revision differs from pins.json")
        source = add(component(name, commit, f"source:{directory}", kind="framework",
            purl=f"pkg:github/espressif/{directory}@{commit}", url=pins[pin_key]["url"],
            properties={"sensehub:role": "build-source", "sensehub:git-revision": commit}))
        if directory == "qemu":
            diff = subprocess.check_output(["git", "-C", str(checkout), "diff", "--binary", "HEAD"])
            components[source]["properties"].append({"name": "sensehub:tracked-overlay-diff-sha256",
                                                     "value": hashlib.sha256(diff).hexdigest()})
            header = checkout / "include/hw/gpio/esp32_gpio.h"
            add(component("Patched QEMU GPIO state header", "local", "overlay:esp32_gpio.h",
                          kind="file", digest=sha256(header)), source)
        status = output("git", "-C", checkout, "submodule", "status", "--recursive")
        for line in status.splitlines():
            # Uninitialized QEMU submodules are not installed components.
            if line.startswith("-"):
                continue
            match = re.match(r"[ +]?([0-9a-f]{40}) (\S+)", line)
            if not match or line.startswith("+"):
                raise ValueError(f"unexpected submodule state: {line}")
            revision, path = match.groups()
            url = output("git", "-C", checkout / path, "remote", "get-url", "origin")
            add(component(f"{directory}/{path}", revision, f"git:{directory}/{path}", url=url,
                          properties={"sensehub:git-revision": revision}), source)
        if directory == "qemu":
            for subproject in sorted((checkout / "subprojects").iterdir()):
                if subproject.is_dir() and (subproject / ".git").exists():
                    commit = output("git", "-C", subproject, "rev-parse", "HEAD")
                    url = output("git", "-C", subproject, "remote", "get-url", "origin")
                    add(component("qemu/" + subproject.name, commit,
                                  "qemu-subproject:" + subproject.name, url=url), source)

    for path in sorted((ROOT / "emulator/qemu").glob("*")):
        if path.is_file():
            add(component("SenseHub GPIO overlay/" + path.name, "local", "overlay:" + path.name,
                          kind="file", digest=sha256(path)), "source:qemu")
    # Verify that installed overlay contents match the inventoried source.
    for source, installed in (("esp32_gpio.c", "hw/gpio/esp32_gpio.c"),
                              ("sensehub_gpio_core.h", "include/hw/gpio/sensehub_gpio_core.h")):
        if sha256(ROOT / "emulator/qemu" / source) != sha256(home / "qemu" / installed):
            raise ValueError(f"installed QEMU overlay differs: {source}")

    tools = json.loads((home / "esp-idf/tools/tools.json").read_text())["tools"]
    for tool in tools:
        for version in tool["versions"]:
            if not (home / "idf-tools/tools" / tool["name"] / version["name"]).is_dir():
                continue
            archive = version.get("linux-amd64", version.get("any"))
            if not archive:
                raise ValueError(f"no Linux archive metadata for {tool['name']}")
            path = home / "idf-tools/dist" / archive["url"].split("/")[-1]
            actual = sha256(path)
            if actual != archive["sha256"]:
                raise ValueError(f"vendor archive checksum mismatch: {path.name}")
            item = component(tool["name"], version["name"], "esp-tool:" + tool["name"],
                kind="application", purl=f"pkg:generic/espressif/{tool['name']}@{quote(version['name'], safe='')}",
                digest=actual, url=archive["url"], properties={"sensehub:hash-target": "vendor distribution archive"})
            if tool.get("license"):
                item["licenses"] = [{"expression": tool["license"]}]
            add(item, "source:esp-idf")
            lock["archives"].append({"name": tool["name"], "version": version["name"],
                "url": archive["url"], "sha256": actual, "filename": path.name})

    for path in sorted((home / "host-deps/archives").glob("*.deb")):
        fields = output("dpkg-deb", "-f", path, "Package", "Version", "Architecture")
        fields = dict(line.split(": ", 1) for line in fields.splitlines())
        name, version, arch = fields["Package"], fields["Version"], fields["Architecture"]
        metadata = output("apt-cache", "show", f"{name}={version}")
        records = []
        for record in metadata.split("\n\n"):
            records.append(dict(line.split(": ", 1) for line in record.splitlines() if ": " in line and not line.startswith(" ")))
        actual = sha256(path)
        matching = next((r for r in records if r.get("Architecture") == arch and r.get("SHA256") == actual), None)
        if not matching:
            raise ValueError(f"Debian archive differs from authenticated APT metadata: {path.name}")
        url = "https://http.kali.org/kali/" + matching["Filename"]
        add(component(name, version, "deb:" + name, purl=f"pkg:deb/kali/{name}@{quote(version, safe='')}?arch={arch}",
                      digest=actual, url=url, properties={"sensehub:installation": "private extracted prefix, not system-installed"}))
        lock["archives"].append({"name": name, "version": version, "architecture": arch,
            "url": url, "sha256": actual, "filename": path.name})

    inspector = """
import hashlib, importlib.metadata as m, json, re, sys
from pathlib import Path
packages=[]
seen=set()
for d in m.distributions():
    normalized=re.sub(r'[-_.]+', '-', d.metadata['Name']).lower()
    if normalized in seen:
        continue
    seen.add(normalized)
    metadata=d.read_text('METADATA') or ''
    packages.append({'name': d.metadata['Name'], 'version': d.version,
        'metadata_sha256':hashlib.sha256(metadata.encode()).hexdigest(),
        'requires':d.requires or []})
build=Path(sys.base_prefix)/'BUILD'
print(json.dumps({'python':sys.version.split()[0], 'packages':packages,
    'base_executable':sys._base_executable, 'build':build.read_text().strip() if build.exists() else 'unknown'}))
"""
    for name, python in (("bootstrap", home / "bootstrap-python/bin/python"),
                         ("esp-idf", Path(env["IDF_PYTHON_ENV_PATH"]) / "bin/python"),
                         ("qemu", home / "qemu/build/pyvenv/bin/python")):
        data = json.loads(output(python, "-c", inspector))
        parent = add(component("Python environment/" + name, data["python"], "python-env:" + name,
                               kind="application", properties={"sensehub:role": "build-tool-environment"}))
        add(component("CPython (python-build-standalone)", data["python"] + "+" + data["build"],
                      "runtime:cpython", kind="application", digest=sha256(data["base_executable"]),
                      url="https://github.com/astral-sh/python-build-standalone/releases/tag/" + data["build"],
                      properties={"sensehub:hash-target": "installed base interpreter executable, not distribution archive"}), parent)
        lock["python"][name] = sorted(data["packages"], key=lambda p: p["name"].lower())
        for package in lock["python"][name]:
            normalized = re.sub(r"[-_.]+", "-", package["name"]).lower()
            add(component(package["name"], package["version"], f"python:{name}:{normalized}",
                purl=f"pkg:pypi/{normalized}@{package['version']}",
                properties={"sensehub:installed-metadata-sha256": package["metadata_sha256"],
                            "sensehub:requires-dist": json.dumps(package["requires"])}), parent)

    for name in ("gcc-16", "binutils", "libc6", "libc6-dev", "zlib1g", "zlib1g-dev",
                 "libcapstone5", "libcapstone-dev", "libgmp10", "libgmp-dev", "libncurses-dev",
                 "libncursesw6", "libtinfo6", "libatomic1", "pkgconf", "git"):
        version = output("dpkg-query", "-W", "-f=${Version}", name)
        add(component(name, version, "host:" + name,
                      purl=f"pkg:deb/debian/{name}@{quote(version, safe='')}?arch=amd64",
                      properties={"sensehub:role": "observed host build prerequisite; not a portable install pin"}))

    for name, path, parent in (("qemu-system-xtensa", home / "qemu/build/qemu-system-xtensa", "source:qemu"),
                                ("ESP32 ROM", home / "qemu/pc-bios/esp32-v3-rom.bin", "source:qemu"),
                                ("gpio-loopback ELF", ROOT / "emulator/firmware/build/sensehub_gpio_echo.elf", root_ref),
                                ("gpio-loopback flash image", ROOT / "emulator/firmware/build/flash.bin", root_ref)):
        add(component(name, "observed-build", "artifact:" + name, kind="file", digest=sha256(path)), parent)

    sbom = {"$schema": "http://cyclonedx.org/schema/bom-1.6.schema.json", "bomFormat": "CycloneDX",
        "specVersion": "1.6", "version": 1,
        "metadata": {"component": component("SenseHub emulator build environment", "1", root_ref, kind="application"),
            "properties": [{"name": "sensehub:scope", "value": lock["scope"]},
                           {"name": "sensehub:coverage", "value": "Installed toolchain inventory with source revisions and archive hashes. Incomplete transitive host OS closure; not a vulnerability scan, full product SBOM, or firmware link-map SBOM."}]},
        "components": sorted(components.values(), key=lambda c: c["bom-ref"]),
        "dependencies": [{"ref": ref, "dependsOn": sorted(children)} for ref, children in sorted(edges.items())],
        "compositions": [{"aggregate": "incomplete", "assemblies": [root_ref]}]}
    lock["archives"].sort(key=lambda a: a["name"])
    return sbom, lock


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=DEFAULT_HOME)
    parser.add_argument("--output", type=Path, default=Path(__file__).with_name("toolchains.cdx.json"))
    parser.add_argument("--lock", type=Path, default=Path(__file__).with_name("installed.lock.json"))
    args = parser.parse_args()
    try:
        sbom, lock = inventory(args.home)
        args.output.write_text(json.dumps(sbom, indent=2) + "\n")
        args.lock.write_text(json.dumps(lock, indent=2) + "\n")
        print(f"Inventoried {len(sbom['components'])} components: {args.output}")
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"SBOM generation refused: {exc}\n")


if __name__ == "__main__":
    main()
