"""Exact overlap coverage checks, including the Magic CIF unit conversion."""
from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest

from tools.collect_day9 import check_def_update, check_overlaps, match_overlaps
from tools.collect_routed import digest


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


class TestSramOverlapCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.design = root / "design.def"
        self.ir = root / "ir"
        self.bridge = self.ir / "bridge-check"
        self.magic = root / "magic"
        self.bridge.mkdir(parents=True)
        self.magic.mkdir()
        for path in (self.design, self.bridge / "original.def", self.bridge / "roundtrip.def"):
            path.write_text("route")
        (self.bridge / "needs-geometry-check").touch()
        (self.bridge / "VPWR.rpt").write_text(PSM)
        (self.bridge / "power.lef").write_text("IR only")
        (self.bridge / "geometry.json").write_text(json.dumps({
            "geometry_check": "pass", "psm_boxes_explained": 1, "instances": {},
            "input_sha256": {"def": digest(self.design), "vpwr_rpt": digest(self.bridge / "VPWR.rpt")},
            "ir_only_lef_sha256": digest(self.bridge / "power.lef")}))
        nets = ("VPWR", "VGND")
        (self.ir / "state_out.json").write_text("{}")
        metrics = {f"design_powergrid__drop__worst__net:{net}__corner:nom_typ_1p20V_25C": 0 for net in nets}
        (self.ir / "or_metrics_out.json").write_text(json.dumps({"flow__errors__count": 0, **metrics}))
        (self.ir / "irdrop.rpt").write_text("".join(f"All shapes on net {net} are connected.\n" for net in nets))
        (self.magic / "cif_scale.txt").write_text("0.005")
        (self.magic / "feedback.txt").write_text(feedback("200 10 210 20"))

    def check(self, count=1):
        return check_overlaps(self.ir, self.magic, self.design, count)

    def test_only_verified_overlaps_accepted(self):
        self.assertEqual(self.check()["matched_vpwr_boxes"], 1)
        for count in (0, 2, None):
            with self.subTest(count=count), self.assertRaises(ValueError):
                self.check(count)
        (self.magic / "feedback.txt").write_text(feedback("201 10 211 20"))
        with self.assertRaises(ValueError):
            self.check()

    def test_stale_geometry_and_disconnected_ground_fail(self):
        self.design.write_text("changed")
        with self.assertRaisesRegex(ValueError, "SRAM bridge evidence"):
            self.check()
        self.design.write_text("route")
        (self.ir / "irdrop.rpt").write_text("All shapes on net VPWR are connected.\n")
        with self.assertRaisesRegex(ValueError, "VGND"):
            self.check()

    def test_unmodified_power_model_never_excuses_overlaps(self):
        (self.bridge / "needs-geometry-check").unlink()
        with self.assertRaisesRegex(ValueError, "without verified"):
            self.check()
        (self.magic / "feedback.txt").write_text("")
        self.assertIsNone(self.check(0))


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
