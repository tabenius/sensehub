"""Apply the GPIO overlay to a clean, explicitly selected Espressif QEMU checkout."""
import argparse
from pathlib import Path
import subprocess

REVISION = "febae182e132e4055529be423a818225ebddaa3a"
FILES = ("hw/gpio/esp32_gpio.c", "include/hw/gpio/esp32_gpio.h")


def apply(root):
    root = Path(root).resolve()
    revision = subprocess.check_output(
        ["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    if revision != REVISION:
        raise ValueError(f"requires Espressif QEMU revision {REVISION}")
    # Check contents, not just the index; never overwrite somebody's edits.
    for name in FILES:
        original = subprocess.check_output(
            ["git", "-C", str(root), "show", f"HEAD:{name}"])
        if (root / name).read_bytes() != original:
            raise ValueError(f"refusing to overwrite modified {name}")
    core = root / "include/hw/gpio/sensehub_gpio_core.h"
    if core.exists():
        raise ValueError(f"refusing to overwrite {core}")
    header = (root / FILES[1]).read_text()
    anchor = "    uint32_t strap_mode;"
    if header.count(anchor) != 1:
        raise ValueError("unexpected GPIO header layout")
    header = header.replace('#include "hw/sysbus.h"',
                            '#include "hw/sysbus.h"\n#include "hw/gpio/sensehub_gpio_core.h"')
    header = header.replace(anchor, anchor + "\n    ShGpio digital;\n    qemu_irq pins[80];")
    source = Path(__file__).parent / "qemu"
    (root / FILES[0]).write_bytes((source / "esp32_gpio.c").read_bytes())
    (root / FILES[1]).write_text(header)
    core.write_bytes((source / "sensehub_gpio_core.h").read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    args = parser.parse_args()
    try:
        apply(args.checkout)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"overlay refused: {exc}\n")
