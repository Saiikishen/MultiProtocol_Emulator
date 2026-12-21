"""Offline guards for physical-only load splitting and the LibreLane handoff."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.replay_electrical import (
    CELL, MAILBOX_MANIFEST, MANIFEST, PORTS, Sites, VIEWS, groups, plan,
    repair_for_build, route_metrics, select_manifest, verify_signals,
)


class ReplayTests(unittest.TestCase):
    def test_cluster_limit_and_diode_preservation(self):
        loads = [(str(i), "A") for i in range(19)] + [("ANTENNA_125", "A")]
        coords = {pin: (0, 100 * i) for i, pin in enumerate(loads)}
        result = list(groups(loads[::-1], coords.get))
        self.assertEqual([t for g in result for t in g], loads)
        self.assertTrue(all(1 <= len(g) <= 8 for g in result))

    def test_reserve_whole_sites_and_stop_at_cutout(self):
        design = """ROW ROW_1 CoreSite 2880 3780 FS DO 12 BY 1 STEP 480 0 ;
    - old sg13cmos5l_buf_4 + PLACED ( 2880 3780 ) FS ;"""
        sites = Sites(design, "MACRO sg13cmos5l_buf_4\n  SIZE 1.92 BY 3.78 ;")
        self.assertEqual(sites.reserve("buf_4", 2.88, 3.78), (4800, 3780, "MX"))
        self.assertEqual(sites.reserve("buf_4", 2.88, 3.78), (6720, 3780, "MX"))
        with self.assertRaisesRegex(ValueError, "No legal space"):
            sites.reserve("buf_4", 2.88, 3.78)

    def test_reject_missing_diode_unrelated_rewire_and_wrong_master(self):
        original = """    - n ( src X ) ( s A )
      ( ANTENNA_1 A ) + USE SIGNAL ;
    - untouched ( a Q ) ( b B ) + USE SIGNAL ;"""
        routed = """    - d10buf0 sg13cmos5l_buf_4 + PLACED ( 4800 3780 ) FS ;
    - n ( d10buf0 A ) ( src X ) + USE SIGNAL ;
    - d10net0 ( s A ) ( d10buf0 X ) ( ANTENNA_1 A ) + USE SIGNAL ;
    - untouched ( a Q ) ( b B ) + USE SIGNAL ;"""
        edits = [([("s", "A"), ("ANTENNA_1", "A")], "buf_4", 4800, 3780, "MX")]
        verify_signals(original, routed, edits)
        for wrong in (routed.replace(" ( ANTENNA_1 A )", ""), routed.replace("b B", "b C"),
                      routed.replace("buf_4", "inv_4"), routed.replace("d10net0", "d10net1")):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                verify_signals(original, wrong, edits)

    def test_require_clean_final_route_and_antenna_reports(self):
        clean = """[INFO DRT-0199] Number of violations = 31.
[INFO DRT-0199] Number of violations = 0.
[INFO DRT-0198] Complete detail routing.
Total wire length = 4312 um.
Total number of vias = 97.
[INFO ANT-0002] Found 0 net violations.
[INFO ANT-0001] Found 0 pin violations."""
        self.assertEqual(route_metrics(clean, "")["route__vias"], 97)
        for log, drc in [(clean, "short"), (clean.replace("= 0.", "= 3."), ""),
                         (clean.replace("0 pin", "2 pin"), ""), (clean[:-32], "")]:
            with self.subTest(log=log, drc=drc), self.assertRaises(ValueError):
                route_metrics(log, drc)

    def test_protection_follows_the_moved_sink(self):
        src = "    - n ( src X ) ( s A ) + USE SIGNAL ;"
        result = """    - d10buf142 sg13cmos5l_buf_4 + PLACED ( 4800 3780 ) FS ;
    - d10diode0 sg13cmos5l_antennanp + PLACED ( 9120 3780 ) FS ;
    - n ( d10buf142 A ) ( src X ) + USE SIGNAL ;
    - d10net142 ( s A ) ( d10buf142 X ) ( d10diode0 A ) + USE SIGNAL ;"""
        edits = [([("s", "A")], "buf_4", 4800, 3780, "MX")]
        diodes = [("s", "A", 9120, 3780, "MX")]
        verify_signals(src, result, edits, 142, diodes)
        misplaced = result.replace(" ( d10diode0 A )", "").replace("( src X )", "( src X ) ( d10diode0 A )")
        with self.assertRaisesRegex(ValueError, "signal connections"):
            verify_signals(src, misplaced, edits, 142, diodes)

    def test_stale_route_still_protects_sampled_inputs_without_fixed_edits(self):
        with TemporaryDirectory() as temp:
            work = Path(temp)
            (work / "routed.def").write_bytes(b"different layout")
            warnings = []
            with patch("tools.replay_electrical.replay", return_value={}) as replay:
                result = repair_for_build(work, work, work / "out", warnings.append)
            replay.assert_called_once_with(work, None, work, work / "out", None)
            self.assertIn("routed.def", warnings[0])
            self.assertEqual(result["project__electrical_repair__applied"], 0)
            self.assertEqual(result["project__sampled_input_delays__applied"], 1)

    def test_sampled_delay_plan_uses_current_sites_and_rejects_changed_inputs(self):
        design = "ROW ROW_1 CoreSite 2880 3780 FS DO 200 BY 1 STEP 480 0 ;\n"
        nets = {}
        for i, port in enumerate(PORTS):
            name = f"hold{i}"
            design += f"    - {name} {CELL} + PLACED ( {2880 + i * 2880} 3780 ) FS ;\n"
            nets[port] = [(name, "A"), ("PIN", port)]
        lef = f"MACRO {CELL}\n  SIZE 2.88 BY 3.78 ;"
        edits = plan(nets, set(), Sites(design, lef), "")
        self.assertEqual(len(edits), 11)
        self.assertEqual(len({edit[2] for edit in edits}), 11)
        self.assertTrue(all(edit[1] == "dlygate4sd3_1" for edit in edits))
        self.assertEqual(edits[PORTS.index("ui_in[1]")][0], [("hold1", "A")])
        for bad in ([], [("PIN", PORTS[0]), ("hold0", "X")],
                    [("PIN", PORTS[0]), ("unknown", "A")], nets[PORTS[0]] + [("extra", "A")]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                plan({**nets, PORTS[0]: bad}, set(), Sites(design, lef), "")

    def test_select_manifest_never_mixes_checkpoints(self):
        for path in (MANIFEST, MAILBOX_MANIFEST):
            spec = json.loads(path.read_bytes())
            hashes = [spec["input_sha256"][key] for key in VIEWS]
            with patch("tools.replay_electrical.digest", side_effect=hashes):
                self.assertEqual(select_manifest(Path("unused")), spec)
            for index in range(len(hashes)):
                mixed = hashes.copy()
                mixed[index] = "changed"
                with self.subTest(path=path, index=index), self.assertRaises(ValueError):
                    with patch("tools.replay_electrical.digest", side_effect=mixed):
                        select_manifest(Path("unused"))
            self.assertEqual(set(spec["output_sha256"]), set(VIEWS.values()))
            self.assertEqual(len(spec["checks_sha256"]), 3)

    def test_manifest_agrees_with_measured_inputs(self):
        manifest = json.loads(MANIFEST.read_bytes())
        baseline = json.loads((MANIFEST.parents[1] / "reports/day9_replay.json").read_bytes())
        self.assertEqual(manifest["input_sha256"], baseline["output_sha256"])
        self.assertEqual(len(set(manifest["nets"])), 97)
        mailbox = json.loads(MAILBOX_MANIFEST.read_bytes())
        report = json.loads((MAILBOX_MANIFEST.parents[1] / "reports/day11_gds_repair.json").read_bytes())
        self.assertEqual(len(set(mailbox["nets"])), 59)
        self.assertEqual(report["route_checks"]["output_sha256"],
                         {ext: mailbox["output_sha256"][name] for ext, name in VIEWS.items()})
        self.assertEqual(report["sampled_inputs"], list(PORTS))
        self.assertFalse(set(PORTS) & {"clk", "rst_n", "ena"})
        self.assertEqual(len(set(PORTS)), 11)
