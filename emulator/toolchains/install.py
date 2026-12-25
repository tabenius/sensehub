"""Install pinned ESP32 build tools into a private Linux amd64 prefix.

Requires existing uv, git, dpkg-deb, pkg-config and a native C toolchain.
Never invokes sudo or installs/updates host OS packages. Run from any directory.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import urllib.request

from run import DEFAULT_HOME, ROOT


def call(*command, **kwargs):
    subprocess.run(list(map(str, command)), check=True, **kwargs)


def fetch_verified(url, destination, expected):
    destination = Path(destination)
    if not destination.exists():
        temporary = destination.with_suffix(destination.suffix + ".download")
        with urllib.request.urlopen(url, timeout=120) as source, temporary.open("wb") as target:
            import shutil
            shutil.copyfileobj(source, target)
        with temporary.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != expected:
            raise ValueError(f"checksum mismatch: {destination.name}; download left for inspection")
        temporary.rename(destination)
    with destination.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"checksum mismatch: {destination.name}")


def checkout(destination, pin):
    if not destination.exists():
        call("git", "clone", "--filter=blob:none", "--no-checkout", pin["url"], destination)
        call("git", "-C", destination, "switch", "--detach", pin["revision"])
    revision = subprocess.check_output(["git", "-C", str(destination), "rev-parse", "HEAD"], text=True).strip()
    if revision != pin["revision"]:
        raise ValueError(f"refusing existing checkout with another revision: {destination}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=DEFAULT_HOME)
    args = parser.parse_args()
    home = args.home.resolve()
    config = Path(__file__).resolve().parent
    try:
        pins = json.loads((config / "pins.json").read_text())
        lock = json.loads((config / "installed.lock.json").read_text())
        home.mkdir(parents=True, exist_ok=True)
        call("uv", "python", "install", pins["python"])
        python = subprocess.check_output(["uv", "python", "find", pins["python"]], text=True).strip()
        bootstrap = home / "bootstrap-python"
        if not bootstrap.exists():
            call("uv", "venv", "--python", python, bootstrap)
        bootstrap_packages = [f"{p['name']}=={p['version']}" for p in lock["python"]["bootstrap"]]
        call("uv", "pip", "install", "--python", bootstrap / "bin/python", *bootstrap_packages)

        deps = home / "host-deps"
        archives, prefix = deps / "archives", deps / "root"
        archives.mkdir(parents=True, exist_ok=True)
        prefix.mkdir(parents=True, exist_ok=True)
        for item in lock["archives"]:
            if not item["filename"].endswith(".deb"):
                continue
            path = archives / item["filename"]
            fetch_verified(item["url"], path, item["sha256"])
            call("dpkg-deb", "-x", path, prefix)
        for path in prefix.rglob("*.pc"):
            path.write_text(path.read_text().replace("prefix=/usr", "prefix=" + str(prefix / "usr")))

        checkout(home / "esp-idf", pins["esp-idf"])
        # A clean IDF checkout is expected; don't obscure unrecorded source edits.
        if subprocess.check_output(["git", "-C", str(home / "esp-idf"), "status", "--porcelain"], text=True).strip():
            raise ValueError("ESP-IDF checkout has changes; refusing to proceed")
        call("git", "-C", home / "esp-idf", "submodule", "update", "--init", "--recursive", "--depth", "1", "--jobs", "2")
        env = dict(os.environ, IDF_TOOLS_PATH=str(home / "idf-tools"))
        tool = home / "esp-idf/tools/idf_tools.py"
        call(python, tool, "install", "--targets", "esp32", env=env)
        call(python, tool, "install-python-env", env=env)
        idf_python = home / "idf-tools/python_env/idf5.5_py3.12_env/bin/python"
        packages = [f"{p['name']}=={p['version']}" for p in lock["python"]["esp-idf"]]
        call("uv", "pip", "install", "--python", idf_python, *packages)
        for item in lock["archives"]:
            if item["filename"].endswith(".deb"):
                continue
            fetch_verified(item["url"], home / "idf-tools/dist" / item["filename"], item["sha256"])

        checkout(home / "qemu", pins["qemu"])
        core = home / "qemu/include/hw/gpio/sensehub_gpio_core.h"
        if not core.exists():
            call(sys.executable, ROOT / "emulator/apply_overlay.py", home / "qemu")
        else:
            for source, target in (("sensehub_gpio_core.h", core),
                                   ("esp32_gpio.c", home / "qemu/hw/gpio/esp32_gpio.c")):
                if (ROOT / "emulator/qemu" / source).read_bytes() != target.read_bytes():
                    raise ValueError(f"existing QEMU overlay differs: {source}")
        runner = config / "run.py"
        call(sys.executable, runner, "--home", home, "qemu-configure")
        call(sys.executable, runner, "--home", home, "qemu-build")
        call(sys.executable, runner, "--home", home, "idf", "-C", "emulator/firmware", "-DIDF_TARGET=esp32", "build")
        call(sys.executable, runner, "--home", home, "idf", "-C", "emulator/firmware", "merge-bin", "-o", "flash.bin", "--fill-flash-size", "2MB")
        call(sys.executable, runner, "--home", home, "test")
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"toolchain installation stopped: {exc}\n")


if __name__ == "__main__":
    main()
