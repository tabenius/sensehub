import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / "toolchains"
sys.path.insert(0, str(TOOLS))
spec = importlib.util.spec_from_file_location("toolchain_install", TOOLS / "install.py")
install = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install)


class ToolchainTests(unittest.TestCase):
    def test_verified_download_and_existing_file(self):
        payload = b"verified tool archive"
        digest = hashlib.sha256(payload).hexdigest()
        with tempfile.TemporaryDirectory(prefix="sensehub-tools-", dir="/tmp/opencode") as tmp:
            destination = Path(tmp) / "tool.deb"
            with patch.object(install.urllib.request, "urlopen", return_value=io.BytesIO(payload)):
                install.fetch_verified("https://example.invalid/tool.deb", destination, digest)
            with patch.object(install.urllib.request, "urlopen") as request:
                install.fetch_verified("https://example.invalid/tool.deb", destination, digest)
                request.assert_not_called()
            destination.write_bytes(b"user file")
            with self.assertRaises(ValueError):
                install.fetch_verified("unused", destination, digest)
            self.assertEqual(destination.read_bytes(), b"user file")

    def test_bad_download_not_installed(self):
        with tempfile.TemporaryDirectory(prefix="sensehub-tools-", dir="/tmp/opencode") as tmp:
            destination = Path(tmp) / "tool.deb"
            with patch.object(install.urllib.request, "urlopen", return_value=io.BytesIO(b"bad")):
                with self.assertRaises(ValueError):
                    install.fetch_verified("https://example.invalid/tool.deb", destination, "0" * 64)
            self.assertFalse(destination.exists())

    def test_qemu_revision_matches_overlay(self):
        pins = json.loads((TOOLS / "pins.json").read_text())
        source = (TOOLS.parent / "apply_overlay.py").read_text()
        self.assertIn(pins["qemu"]["revision"], source)
        self.assertEqual(pins["target"], "esp32")

    def test_sbom_references_and_scope(self):
        path = TOOLS / "toolchains.cdx.json"
        if not path.exists():
            self.skipTest("generate the installed build SBOM first")
        bom = json.loads(path.read_text())
        refs = {bom["metadata"]["component"]["bom-ref"]}
        for item in bom["components"]:
            self.assertNotIn(item["bom-ref"], refs)
            refs.add(item["bom-ref"])
        for edge in bom["dependencies"]:
            self.assertIn(edge["ref"], refs)
            self.assertLessEqual(set(edge["dependsOn"]), refs)
        self.assertEqual(bom["compositions"][0]["aggregate"], "incomplete")
        self.assertIn("source:qemu", refs)
        self.assertIn("source:esp-idf", refs)
        self.assertIn("esp-tool:xtensa-esp-elf", refs)


if __name__ == "__main__":
    unittest.main()
