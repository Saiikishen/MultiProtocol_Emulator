"""Offline checks on the input-delay placement and pin matching rules."""
import unittest

from tools.replay_input_eco import CELL, PORTS, targets


def fixture():
    # Put all endpoints in one row so new placements must avoid each other.
    lines = ['ROW ROW_1 CoreSite 2880 699300 FS DO 2691 BY 1 STEP 480 0 ;']
    for i, port in enumerate(PORTS):
        x = 120000 + i * 4800
        lines.extend([
            f"    - hold{i} {CELL} + PLACED ( {x} 699300 ) FS ;",
            f"    - {port} ( PIN {port} ) ( hold{i} A ) + USE SIGNAL",
            f"      + ROUTED Metal4 ( {x} 709000 ) ( * 701000 ) ;",
        ])
    return "\n".join(lines), f"MACRO {CELL}\n  SIZE 4.8 BY 3.78 ;"


class InputRepairTests(unittest.TestCase):
    def test_no_overlaps_or_clocks(self):
        result = targets(*fixture())
        self.assertEqual(len(result), 9)
        self.assertNotIn("clk", result)
        self.assertIn("ena", result)
        self.assertIn("rst_n", result)
        busy = set(range(120000, 120000 + 9 * 4800, 480))
        for name, x, y, orientation in result.values():
            self.assertEqual((y, orientation), (699300, "FS"))
            self.assertEqual(x % 480, 0)
            sites = set(range(x, x + 4800, 480))
            self.assertFalse(busy & sites)
            busy |= sites

    def test_reject_extra_load(self):
        design, lef = fixture()
        with self.assertRaises(ValueError):
            targets(design.replace("( hold2 A )", "( hold2 A ) ( alt A )"), lef)

    def test_reject_unexpected_cell(self):
        design, lef = fixture()
        other = 'sg13cmos5l_buf_1'
        with self.assertRaises(ValueError):
            targets(design.replace(CELL, other, 1), lef + "\n" + lef.replace(CELL, other))
