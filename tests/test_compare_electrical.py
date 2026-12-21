"""Check the post-fill comparison without requiring the PDK or LibreLane."""
from copy import deepcopy
import unittest

from tools.compare_electrical import CORNERS, compare, electrical


HEADER = """report_checks -unconstrained
slack (VIOLATED)
 report_check_types -max_slew -max_cap -max_fanout -violators
"""
ROWS = """max slew
bank1.sram/A_DIN[0] 0.38 0.86 -0.48 (VIOLATED)
bank0.sram/A_DIN[7] 0.38 0.48 -0.10 (VIOLATED)
cell/A 2.50 2.53 -0.03 (VIOLATED)
max fanout
buf_1/X 8 9 (VIOLATED)
buf_2/X 8 20 -12 (VIOLATED)
max capacitance
bank0.sram/A_DOUT[3] 0.064 0.073 -0.009 (VIOLATED)
"""
FOOTER = "report_parasitic_annotation -report_unannotated\n"
COUNTS = {"max_slew_violations": 3, "max_cap_violations": 1, "max_fanout_violations": 2}
ZERO = dict.fromkeys(COUNTS, 0)


class TestElectrical(unittest.TestCase):
    def test_both_banks_and_worst_excess_even_when_fanout_slack_omitted(self):
        rows = electrical(HEADER + ROWS + FOOTER, COUNTS)
        self.assertEqual(rows["max_slew"]["sram_pin_classes"], {"A_DIN": 2})
        self.assertEqual(rows["max_slew"]["worst"]["pin"], "bank1.sram/A_DIN[0]")
        self.assertEqual(rows["max_cap"]["sram_pin_classes"], {"A_DOUT": 1})
        self.assertEqual(rows["max_fanout"]["worst"], {"pin": "buf_2/X", "limit": 8, "actual": 20})

    def test_clean_run_has_explicit_zeros(self):
        rows = electrical(HEADER + FOOTER, ZERO)
        self.assertEqual(set(rows), {"max_slew", "max_cap", "max_fanout"})
        for row in rows.values():
            self.assertEqual(row, {"violations": 0, "sram_pins": 0, "sram_pin_classes": {}, "worst": None})

    def test_reject_truncated_or_stale_evidence(self):
        for raw, counts in [(HEADER, ZERO), (FOOTER, ZERO), (HEADER + FOOTER, COUNTS),
                            (HEADER + ROWS + FOOTER, ZERO),
                            (HEADER + ROWS.replace("0.073", "nan") + FOOTER, COUNTS)]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                electrical(raw, counts)

    def test_signed_delta_and_comparable_clock(self):
        before = {"design": "top", "clock_ns": 50, "pdk": "ihp-sg13cmos5l", "corners": {}}
        for corner in CORNERS:
            before["corners"][corner] = {
                **electrical(HEADER + ROWS + FOOTER, COUNTS),
                "setup": {"violations": 0, "worst_slack_ns": 20.0},
                "hold": {"violations": 1, "worst_slack_ns": -0.02},
            }
        after = deepcopy(before)
        after["corners"][CORNERS[0]].update(electrical(HEADER + FOOTER, ZERO))
        after["corners"][CORNERS[0]]["hold"] = {"violations": 0, "worst_slack_ns": 0.01}
        delta = compare(before, after)["candidate_minus_baseline"]
        self.assertEqual(delta[CORNERS[0]]["max_slew_violations"], -3)
        self.assertEqual(delta[CORNERS[0]]["hold_violations"], -1)
        self.assertEqual(delta[CORNERS[0]]["hold_worst_slack_ns"], 0.03)
        self.assertEqual(delta[CORNERS[1]]["max_cap_violations"], 0)
        with self.assertRaisesRegex(ValueError, "clock_ns"):
            compare(before, {**after, "clock_ns": 100})
