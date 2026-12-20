"""Exact overlap coverage checks, including the Magic CIF unit conversion."""
from decimal import Decimal
import unittest

from tools.collect_day9 import check_def_update, match_overlaps


PSM = """violation type: Shorts
    srcs: inst:bank0 net:VPWR
    bbox = (1.0000, 0.0500) - (1.0500, 0.1000) on Layer Metal4
"""


def feedback(*boxes):
    return "".join(f'box {box}\nfeedback add "Illegal overlap between obsm4 and metal4 '
                   '(types do not connect)" medium\n' for box in boxes)


class TestMagicFragments(unittest.TestCase):
    def test_scaled_overlapping_fragments(self):
        log = feedback("200 10 206 20", "205 10 210 14", "205 14 210 20")
        result = match_overlaps(log, Decimal("0.005"), PSM)
        self.assertEqual(result["obsm4_metal4_fragments"], 3)
        self.assertEqual(result["matched_vpwr_boxes"], 1)

    def test_hole_inside_matching_outer_bounds(self):
        log = feedback("200 10 205 20", "206 10 210 20")
        with self.assertRaisesRegex(ValueError, "full PSM box"):
            match_overlaps(log, Decimal("0.005"), PSM)

    def test_extra_overlap_or_other_layer_rejected(self):
        for extra in [feedback("300 10 310 20"), feedback("200 10 210 20").replace("metal4", "metal3")]:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                match_overlaps(feedback("200 10 210 20") + extra, Decimal("0.005"), PSM)


class TestSupplyFlagUpdate(unittest.TestCase):
    def test_unchanged_signal_routing_required(self):
        before = "NETS 3 ;\n"
        for net, pin, use in (("VGND", "VSS", "GROUND"), ("VPWR", "VDD", "POWER")):
            pins = " ".join(f"( day9delay{i} {pin} )" for i in reversed(range(9)))
            before += f"    - {net} ( PIN {net} ) {pins} + USE {use} ;\n"
        signal = "    - signal + ROUTED Metal2 ( 200 400 ) ( 300 * ) ;\nEND NETS\n"
        after = "NETS 1 ;\n" + signal
        check_def_update(before + signal, after)
        with self.assertRaisesRegex(ValueError, "Unexpected DEF"):
            check_def_update(before + signal, after.replace("200", "210"))
