"""Regression inventory checks for reproducibility and stale evidence."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.regression_manifest import COCOTB_SEED, REPORT, ROOT, manifest


class RegressionManifestTests(unittest.TestCase):
    def test_saved_manifest_and_little_endian_program(self):
        saved = json.loads(REPORT.read_text(encoding="utf-8"))
        self.assertEqual(manifest(), saved)
        self.assertEqual(saved["seeds"]["COCOTB_RANDOM_SEED"], COCOTB_SEED)
        self.assertEqual(saved["seeds"]["python_in_source_order"]["tools/run_timing_rules.py"],
                         [0x5a16, 0x5a17])
        # PIN 0 HIGH, WAIT 1 HIGH 16, PIN 0 LOW, HALT as sent by the SPI host.
        image = bytes.fromhex("0000011b 10001116 0000001b 00000001")
        self.assertEqual(saved["examples"]["firmware/examples/request_ack.asm"],
                         {"words": 4, "bytes": 16, "sha256": sha256(image).hexdigest()})
        self.assertEqual({name: entry["words"] for name, entry in saved["generated"].items()},
                         {"uart_tx": 31, "uart_rx": 55, "i2c": 158, "spi_mode0": 56,
                          "spi_mode1": 53, "spi_mode2": 56, "spi_mode3": 53})

    def test_source_and_seed_drift_in_an_isolated_tree(self):
        saved = manifest()
        with TemporaryDirectory() as folder:
            root = Path(folder)
            paths = [*saved["source_files_sha256"], *saved["seeds"]["python_in_source_order"],
                     *saved["seeds"]["xorshift32"]]
            for path in paths:
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_bytes((ROOT / path).read_bytes())
            self.assertEqual(manifest(root), saved)
            name = "firmware/examples/request_ack.asm"
            (root / name).write_text("HALT\n", encoding="utf-8")
            changed = manifest(root)
            for field in ("source_files_sha256", "examples"):
                self.assertNotEqual(changed[field][name], saved[field][name])
            source = root / "tests/test_spi.py"
            source.write_text("import random\nrng = random.Random(7)\n", encoding="utf-8")
            self.assertEqual(manifest(root)["seeds"]["python_in_source_order"]["tests/test_spi.py"], [7])
            source.write_text("import random\nrng = random.Random()\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "integer seed"):
                manifest(root)


if __name__ == "__main__":
    unittest.main()
