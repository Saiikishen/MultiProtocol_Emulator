"""Check firmware sizes and the coverage behind the grouped capacity report."""
from itertools import product
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from emulator import i2c, spi
from tools.program_capacity import program_capacity


def budget(used):
    return {"used_words": used, "spare_words": 256 - used}


class ProgramCapacityTests(unittest.TestCase):
    def test_static_examples_and_wait_benchmark(self):
        result = program_capacity()
        path = Path(__file__).resolve().parents[1] / "reports/day23_manifest.json"
        examples = json.loads(path.read_text(encoding="utf-8"))["examples"]
        self.assertEqual(result["examples"], {Path(k).name: budget(v["words"]) for k, v in examples.items()})
        self.assertEqual(result["wait_benchmark"], {
            "peer": budget(3), "wait": budget(6), "wait_batch": budget(13),
            "counted": budget(10), "counted_batch": budget(17),
            "unrolled": budget(39), "unrolled_batch": budget(46),
        })
        self.assertEqual(result["words_per_core"], 256)
        self.assertEqual(result["profiles_checked"], 11 + 18 + 40 + 3 + 7)
        self.assertEqual(result["largest_image"], {"name": "i2c", **budget(158)})
        self.assertEqual(json.loads(json.dumps(result)), program_capacity())

    def test_protocol_profiles_include_mixed_spi_extremes(self):
        with patch.object(spi, "controller_source", wraps=spi.controller_source) as generate:
            result = program_capacity()
        intervals = set(product((40, 65535), (6, 65535), (20, 65535)))
        intervals.update({(50, 50, 50), (50, 63, 57)})
        self.assertEqual({call.args for call in generate.call_args_list},
                         {(mode, *ticks) for mode in range(4) for ticks in intervals})
        self.assertEqual(result["spi"]["modes"],
                         {str(mode): budget(n) for mode, n in enumerate([56, 53, 56, 53])})
        self.assertEqual(result["uart"]["all_bauds"], [9600, 19200, 115200])
        self.assertEqual(result["uart"]["formats"], {
            "8N1": {"tx": budget(29), "rx": budget(49)},
            "8E1": {"tx": budget(31), "rx": budget(55)},
            "8N2": {"tx": budget(29), "rx": budget(52)},
        })
        self.assertEqual(result["i2c"], {"sampled_timeout_ticks": [1, 256, 65535], **budget(158)})

    def test_exact_fit_overflow_and_timing_dependent_growth(self):
        full = "NOP\n" * 255 + "HALT"
        with patch.object(i2c, "controller_source", return_value=full):
            self.assertEqual(program_capacity()["largest_image"], {"name": "i2c", **budget(256)})
        with patch.object(i2c, "controller_source", return_value="NOP\n" + full):
            with self.assertRaisesRegex(ValueError, "i2c: .*exceeds capacity of 256"):
                program_capacity()
        with patch.object(i2c, "controller_source", side_effect=lambda t: full if t == 65535 else "HALT"):
            with self.assertRaisesRegex(ValueError, "i2c: timing parameters"):
                program_capacity()


if __name__ == "__main__":
    unittest.main()
