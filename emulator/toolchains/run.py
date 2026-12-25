"""Run the pinned local ESP32 toolchains without changing shell startup files."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_HOME = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "sensehub/toolchains"


def environment(home):
    home = Path(home).resolve()
    env = os.environ.copy()
    env["IDF_PATH"] = str(home / "esp-idf")
    env["IDF_TOOLS_PATH"] = str(home / "idf-tools")
    env["IDF_PYTHON_ENV_PATH"] = str(home / "idf-tools/python_env/idf5.5_py3.12_env")
    paths = [str(Path(env["IDF_PYTHON_ENV_PATH"]) / "bin"), str(home / "bootstrap-python/bin")]
    tools = json.loads((home / "esp-idf/tools/tools.json").read_text())["tools"]
    for tool in tools:
        for version in tool["versions"]:
            installed = home / "idf-tools/tools" / tool["name"] / version["name"]
            if not installed.is_dir():
                continue
            paths.extend(str(installed.joinpath(*parts)) for parts in tool["export_paths"])
            for key, value in tool["export_vars"].items():
                env[key] = value.replace("${TOOL_PATH}", str(installed))
    env["PATH"] = os.pathsep.join(paths + [env["PATH"]])
    lib = home / "host-deps/root/usr/lib/x86_64-linux-gnu"
    env["PKG_CONFIG_PATH"] = str(lib / "pkgconfig")
    env["C_INCLUDE_PATH"] = os.pathsep.join(filter(None, [
        str(home / "host-deps/root/usr/include/x86_64-linux-gnu"), env.get("C_INCLUDE_PATH")]))
    env["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, [str(lib), env.get("LD_LIBRARY_PATH")]))
    env["SENSEHUB_QEMU"] = str(home / "qemu/build/qemu-system-xtensa")
    env["SENSEHUB_FLASH"] = str(ROOT / "emulator/firmware/build/flash.bin")
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=DEFAULT_HOME)
    parser.add_argument("tool", choices=("idf", "qemu", "test", "python", "qemu-build", "qemu-configure"))
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    args.home = args.home.resolve()
    try:
        env = environment(args.home)
        python = str(Path(env["IDF_PYTHON_ENV_PATH"]) / "bin/python")
        if args.tool == "qemu-configure":
            pins = json.loads(Path(__file__).with_name("pins.json").read_text())
            return subprocess.call(["./configure", "--python=" + str(args.home / "bootstrap-python/bin/python")]
                + pins["qemu"]["configure"] + args.arguments, env=env, cwd=args.home / "qemu")
        command = {
            "idf": [python, str(args.home / "esp-idf/tools/idf.py")],
            "qemu": [env["SENSEHUB_QEMU"]],
            "test": [sys.executable, "-m", "unittest", "discover", "-s", str(ROOT / "emulator/tests"), "-v"],
            "python": [python],
            "qemu-build": [str(args.home / "bootstrap-python/bin/ninja"), "-C", str(args.home / "qemu/build"), "-j", "2", "qemu-system-xtensa"],
        }[args.tool]
        return subprocess.call(command + args.arguments, env=env, cwd=ROOT)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"toolchain unavailable: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
