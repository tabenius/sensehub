import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("overlay", ROOT / "apply_overlay.py")
overlay = importlib.util.module_from_spec(spec)
spec.loader.exec_module(overlay)


class OverlayTests(unittest.TestCase):
    def test_overlay_and_refusal_to_clobber(self):
        originals = {
            overlay.FILES[0]: b"/* Original QEMU fixture */\n",
            overlay.FILES[1]: b'#include "hw/sysbus.h"\n    uint32_t strap_mode;\n',
        }
        def git(command, **kwargs):
            if command[-2:] == ["rev-parse", "HEAD"]:
                return overlay.REVISION + "\n"
            return originals[command[-1].removeprefix("HEAD:")]

        with tempfile.TemporaryDirectory(prefix="sensehub-overlay-", dir="/tmp/opencode") as tmp:
            root = Path(tmp)
            for path, data in originals.items():
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            with patch.object(overlay.subprocess, "check_output", side_effect=git):
                # Dirty file blocks ALL writes, including the clean source.
                header = root / overlay.FILES[1]
                header.write_text("user work")
                with self.assertRaises(ValueError):
                    overlay.apply(root)
                self.assertEqual((root / overlay.FILES[0]).read_bytes(), originals[overlay.FILES[0]])
                self.assertEqual(header.read_text(), "user work")
                header.write_bytes(originals[overlay.FILES[1]])
                overlay.apply(root)
                self.assertIn("ShGpio digital;", header.read_text())
                self.assertEqual((root / overlay.FILES[0]).read_bytes(),
                                 (ROOT / "qemu/esp32_gpio.c").read_bytes())
                self.assertTrue((root / "include/hw/gpio/sensehub_gpio_core.h").exists())
                with self.assertRaises(ValueError):
                    overlay.apply(root)

    def test_wrong_revision_refused(self):
        with patch.object(overlay.subprocess, "check_output", return_value="wrong\n"):
            with self.assertRaises(ValueError):
                overlay.apply("/tmp/opencode/nonexistent-qemu-checkout")


if __name__ == "__main__":
    unittest.main()
