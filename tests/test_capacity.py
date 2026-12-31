"""Check the capacity scoreboards with deliberate address and data errors."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.check_capacity import Transfer, rejected_counts
from tools.firmware_io import write_words
from tools.run_capacity_rtl import fixtures


class CapacityTests(unittest.TestCase):
    def test_rejected_lengths_do_not_touch_payload(self):
        cases = rejected_counts()
        self.assertEqual(cases["cases"], 35)
        self.assertEqual(cases["uart_tx_and_rx_each_format"], [0, 254, 65535])
        self.assertEqual(cases["spi_each_mode"], [0, 255, 65535])
        self.assertEqual(cases["i2c_tx_rx"], [[0, 0], [126, 1], [1, 126], [65535, 1], [1, 65535]])

    def test_same_value_store_is_visible_even_with_perfect_readback(self):
        run = Transfer()
        run.load(0, "LDI R1, 255\nLD R0, R1\nST R0, R1\nHALT", [])
        run.start()
        for _ in range(12):
            run.step(0)
        with self.assertRaisesRegex(AssertionError, "write address mismatch"):
            run.verify(0, [255], [])
        with self.assertRaisesRegex(AssertionError, "read address mismatch"):
            run.verify(0, [254], [255])
        self.assertEqual(run.verify(0, [255], [255])["data_words_used"], 1)

    def test_readback_checks_untouched_words(self):
        run = Transfer()
        run.load(1, "HALT", [])
        run.start()
        run.step(0)
        run.step(0)
        self.assertEqual(run.verify(1, [], [])["data_words_free"], 256)
        write_words(run.host, 1, [*run.expected[1][:255], 0])
        with self.assertRaisesRegex(AssertionError, r"Core 1 data\[255\]"):
            run.verify(1, [], [])

    def test_rtl_expected_data_at_payload_boundaries(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            cases, sizes = fixtures(path)
            self.assertEqual(len(cases), 7)
            self.assertEqual(sizes["SDA_RISES"], 9 * (125 + 125 + 2) + 2)
            for name, (_, legal) in cases.items():
                with self.subTest(name=name):
                    bank = name + "_rx" if name.startswith("uart") else name
                    words = [int(w, 16) for w in (path / f"{bank}.hex").read_text().splitlines()]
                    self.assertEqual(len(words), 512)
                    before, after = words[:256], words[256:]
                    if name.startswith("uart"):
                        first, status = 1, [0, 253 if legal else 0]
                    elif name.startswith("spi"):
                        first, status = 1, [254 if legal else 0]
                    else:
                        first, status = 128, [125, 125, 0] if legal else [0, 0, 5]
                    self.assertEqual(after[-len(status):], status)
                    self.assertEqual(before[:first], after[:first])
                    for i in range(first, 256 - len(status)):
                        self.assertEqual(before[i] != after[i], legal)


if __name__ == "__main__":
    unittest.main()
