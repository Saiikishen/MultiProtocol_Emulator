"""Offline guards for physical-only load splitting and the LibreLane handoff."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.collect_routed import digest
from tools.replay_electrical import (
    CELL, CORNERS, MAILBOX_MANIFEST, MANIFEST, MONITOR_MANIFEST, PORTS, SNAPSHOT_MANIFEST,
    Sites, TOP, VIEWS,
    check_electrical_repair, groups, plan,
    repair_for_build, replay_checkpoint, route_metrics, select_manifest, verify_signals,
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

    def test_clock_splits_keep_clock_routing(self):
        original = "    - clknet ( clkbuf X ) ( leaf A ) + USE CLOCK ;"
        routed = """    - d10buf0 sg13cmos5l_buf_4 + PLACED ( 4800 3780 ) FS ;
    - clknet ( clkbuf X ) ( d10buf0 A ) + USE CLOCK ;
    - d10net0 ( leaf A ) ( d10buf0 X ) + USE CLOCK ;"""
        edits = [([("leaf", "A")], "buf_4", 4800, 3780, "MX")]
        verify_signals(original, routed, edits)
        with self.assertRaisesRegex(ValueError, "Clock net classification"):
            verify_signals(original, routed.replace("X ) + USE CLOCK", "X ) + USE SIGNAL"), edits)

    def test_clock_repair_splits_all_four_trunks_evenly(self):
        design = "ROW ROW_1 CoreSite 2880 3780 FS DO 1000 BY 1 STEP 480 0 ;\n"
        nets = {}
        for i, port in enumerate(PORTS):
            design += f"    - hold{i} {CELL} + PLACED ( {2880 + i * 2880} 3780 ) FS ;\n"
            nets[port] = [("PIN", port), (f"hold{i}", "A")]
        for i in range(4):
            driver = f"clkbuf_2_{i}_0_clk_regs"
            sinks = [f"clkbuf_6_{j}_0_clk_regs" for j in range(i * 16, i * 16 + 16)]
            nets[f"clknet_2_{i}_0_clk_regs"] = [(driver, "X")] + [(s, "A") for s in sinks]
            for j, name in enumerate([driver, *sinks]):
                x = 48000 + (i * 17 + j) * 4800
                design += f"    - {name} sg13cmos5l_buf_8 + PLACED ( {x} 3780 ) FS ;\n"
        lef = f"MACRO {CELL}\n  SIZE 2.88 BY 3.78 ;\n"
        for size in (4, 8):
            lef += f"MACRO sg13cmos5l_buf_{size}\n  SIZE 1.92 BY 3.78 ;\n"
        clocks = set(nets) - set(PORTS)
        edits = plan(nets, clocks, Sites(design, lef), "")
        groups = [g for g, cell, *_ in edits if cell == "buf_4"]
        self.assertEqual([len(g) for g in groups], [8] * 8)
        self.assertCountEqual([t for g in groups for t in g], [t for n in clocks for t in nets[n][1:]])
        with self.assertRaisesRegex(ValueError, "Unexpected clock tree"):
            plan(nets, {"clknet_2_0_0_clk_regs"}, Sites(design, lef), "")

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

    def test_replay_older_unrepaired_build_uses_original_views(self):
        with TemporaryDirectory() as temp:
            step = Path(temp)
            state = {"metrics": {"project__electrical_repair__applied": 0}}
            (step / "state_out.json").write_text(json.dumps(state))
            with patch("tools.replay_electrical.select_manifest") as select, \
                 patch("tools.replay_electrical.replay", return_value={}) as replay:
                replay_checkpoint(step, "reports", "pdk", "trial")
                select.assert_called_once_with(step, TOP)
                replay.assert_called_once_with(step, "reports", "pdk", "trial", select.return_value, False)

    def test_replay_input_only_build_starts_before_sampled_delays(self):
        with TemporaryDirectory() as temp:
            step = Path(temp)
            state = {"metrics": {"project__electrical_repair__applied": 0,
                                 "project__sampled_input_delays__applied": 1}}
            (step / "state_out.json").write_text(json.dumps(state))
            initial = step / "incremental"
            initial.mkdir()
            (initial / "routed.def").write_text("initial")
            spec = {"nets": ["a"]}
            with patch("tools.replay_electrical.select_manifest", return_value=spec) as select, \
                 patch("tools.replay_electrical.failed_nets", return_value={"a"}) as failed, \
                 patch("tools.replay_electrical.replay", return_value={}) as replay:
                result = replay_checkpoint(step, "reports", "pdk", "trial")
                select.assert_called_once_with(initial)
                replay.assert_called_once_with(initial, None, "pdk", "trial", spec, False)
                self.assertEqual(result["project__electrical_repair__applied"], 1)
                limited = replay_checkpoint(step, "reports", "pdk", "limited", True)
                self.assertEqual(limited["project__electrical_repair__applied"], 0)
                failed.return_value = {"b"}
                with self.assertRaisesRegex(ValueError, "Pinned net list"):
                    replay_checkpoint(step, "reports", "pdk", "mismatch")
                self.assertEqual(replay.call_count, 2)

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
        for path in (MANIFEST, MAILBOX_MANIFEST, SNAPSHOT_MANIFEST, MONITOR_MANIFEST):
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

    def check_measured_repair(self, manifest, day, net_count):
        spec = json.loads(manifest.read_bytes())
        report = json.loads((manifest.parents[1] / f"reports/day{day}_gds_repair.json").read_bytes())
        route = report["route_checks"]
        self.assertEqual(len(set(spec["nets"])), net_count)
        self.assertEqual(route["target_nets"], len(spec["nets"]))
        self.assertEqual(report["sampled_inputs"], list(PORTS))
        self.assertEqual(route["delays"], len(PORTS))
        self.assertEqual(route["input_sha256"], spec["input_sha256"])
        self.assertEqual(route["output_sha256"],
                         {ext: spec["output_sha256"][name] for ext, name in VIEWS.items()})
        self.assertEqual(route["route__drc_errors"], 0)
        selected = report["post_fill"]["selected"]
        self.assertEqual(set(selected), set(CORNERS))
        for corner in selected.values():
            for kind in ("setup", "hold", "max_slew", "max_cap", "max_fanout"):
                self.assertEqual(corner[kind + "_violations"], 0)
            for kind in ("setup", "hold"):
                self.assertGreaterEqual(corner[kind + "_ns"], 0)
        return report

    def test_snapshot_repair_agrees_with_post_fill_measurements(self):
        self.check_measured_repair(SNAPSHOT_MANIFEST, 12, 64)

    def test_monitor_repair_agrees_with_post_fill_measurements(self):
        report = self.check_measured_repair(MONITOR_MANIFEST, 18, 69)
        self.assertTrue(report["route_checks"]["project_check_verified"])
        self.assertEqual(report["route_checks"]["antenna_nets"], 0)
        self.assertEqual(report["route_checks"]["antenna_pins"], 0)
        timing = report["record_timing"]
        self.assertEqual(timing["period_ns"], 50)
        self.assertEqual(timing["record_bits"], 109)
        self.assertEqual(timing["pin_sync_bits"], 8)
        self.assertEqual(timing["input_sha256"][TOP + ".nom.spef"], report["spef_sha256"])
        self.assertEqual(timing["input_sha256"][TOP + ".nl.v"], report["netlist_sha256"])
        for corner in CORNERS:
            paths = timing["slack_ns"][corner]
            for delay, kind in (("max", "setup"), ("min", "hold")):
                self.assertGreater(paths["to_record"][delay]["slack_ns"], 0)
                self.assertGreater(paths["pin_sync_to_record"][delay]["slack_ns"], 0)
                self.assertAlmostEqual(paths["top"][delay], report["post_fill"]["selected"][corner][kind + "_ns"],
                                       delta=1e-5)


class ElectricalBuildTests(unittest.TestCase):
    """Exercise the post-STA check with independent, miniature route and timing files."""

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run_dir = Path(temp.name)
        self.route = self.run_dir / "40-openroad-detailedrouting"
        self.repair = self.run_dir / "41-project-inputholdrepair"
        self.sta = self.run_dir / "50-openroad-stapostpnr"
        initial = self.repair / "incremental"
        for path in (self.route, initial, self.sta):
            path.mkdir(parents=True)
        (self.route / f"{TOP}.odb").write_bytes(b"original")
        (initial / "original.odb").write_bytes(b"original")
        manifest = {"input_sha256": {}, "output_sha256": {}}
        for ext, name in VIEWS.items():
            before, after = initial / f"routed.{name}", self.repair / f"{TOP}.{ext}"
            before.write_text(f"initial {ext}")
            after.write_text(f"repaired {ext}")
            manifest["input_sha256"][ext] = digest(before)
            manifest["output_sha256"][name] = digest(after)
        spec = self.run_dir / "test_manifest.json"
        spec.write_text(json.dumps(manifest))
        self.enterContext(patch("tools.replay_electrical.MANIFEST", spec))

        self.metrics = {
            "project__sampled_input_delays__applied": 1, "project__electrical_repair__applied": 1,
            "route__drc_errors": 0, "route__wirelength": 350, "route__vias": 8,
        }
        (self.repair / "state_out.json").write_text(json.dumps({"metrics": self.metrics}))
        (self.sta / "state_in.json").write_text(json.dumps({
            "spef": {"nom_*": "test.spef"}, "metrics": self.metrics}))
        (self.sta / "config.json").write_text(json.dumps({
            "PDK": "ihp-sg13cmos5l", "DESIGN_NAME": TOP, "CLOCK_PERIOD": 50, "STA_CORNERS": CORNERS}))
        for corner in CORNERS:
            folder = self.sta / corner
            folder.mkdir()
            (folder / "violator_list.rpt").write_text("")
            (folder / "checks.rpt").write_text(
                "report_check_types -max_slew -max_cap -max_fanout -violators\n"
                "report_parasitic_annotation -report_unannotated\n"
                "max cap violation count 0\nmax slew violation count 0\nmax fanout violation count 0\n"
                "check_setup -verbose -unconstrained_endpoints -no_clock\n")
            values = {
                "design__max_cap_violation__count": 0, "design__max_slew_violation__count": 0,
                "design__max_fanout_violation__count": 0, "timing__unannotated_net__count": 5,
                "timing__unannotated_net_filtered__count": 0,
            }
            for kind, suffix in (("setup", "max"), ("hold", "min")):
                (folder / f"ws.{suffix}.rpt").write_text(f"{corner}: 0.1\n")
                values[f"timing__{kind}__ws"] = values[f"timing__{kind}_r2r__ws"] = 0.1
                values[f"timing__{kind}_vio__count"] = values[f"timing__{kind}_r2r_vio__count"] = 0
                values[f"timing__{kind}__tns"] = 0
            self.metrics.update({key + "__corner:" + corner: value for key, value in values.items()})

    def test_clean_build_and_required_flow_step(self):
        config = json.loads((MANIFEST.parents[1] / "src/config.json").read_bytes())
        self.assertEqual(config["meta"]["substituting_steps"]["+OpenROAD.STAPostPNR"],
                         "Project.CheckElectricalRepair")
        check_electrical_repair(self.run_dir, self.metrics)

    def test_missing_or_skipped_repair_stops_the_build(self):
        for key in ("project__sampled_input_delays__applied", "project__electrical_repair__applied"):
            for metrics in ({**self.metrics, key: 0}, {k: v for k, v in self.metrics.items() if k != key}):
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, key):
                    check_electrical_repair(self.run_dir, metrics)

    def test_changed_placement_views_or_stale_metrics_rejected_even_with_both_flags(self):
        paths = [self.route / f"{TOP}.odb", self.repair / "incremental/routed.def"]
        paths.extend(self.repair / f"{TOP}.{ext}" for ext in VIEWS)
        for path in paths:
            original = path.read_bytes()
            path.write_bytes(original + b"changed")
            with self.subTest(path=path), self.assertRaises(ValueError):
                check_electrical_repair(self.run_dir, self.metrics)
            path.write_bytes(original)
        with self.assertRaisesRegex(ValueError, "route__vias"):
            check_electrical_repair(self.run_dir, {**self.metrics, "route__vias": 7})

    def test_fanout_violation_and_stale_zero_count(self):
        corner = CORNERS[-1]
        report = self.sta / corner / "checks.rpt"
        report.write_text(report.read_text().replace("fanout violation count 0", "fanout violation count 1")
                          .replace("report_parasitic", "max fanout\nload/X 8 9 (VIOLATED)\nreport_parasitic"))
        with self.assertRaisesRegex(ValueError, "mismatched fanout"):
            check_electrical_repair(self.run_dir, self.metrics)
        self.metrics[f"design__max_fanout_violation__count__corner:{corner}"] = 1
        with self.assertRaisesRegex(ValueError, f"max_fanout violation at {corner}"):
            check_electrical_repair(self.run_dir, self.metrics)

    def test_incomplete_annotation_or_unconstrained_endpoint(self):
        corner = CORNERS[1]
        key = f"timing__unannotated_net_filtered__count__corner:{corner}"
        with self.assertRaisesRegex(ValueError, f"annotation at {corner}"):
            check_electrical_repair(self.run_dir, {**self.metrics, key: 1})
        with (self.sta / corner / "checks.rpt").open("a") as report:
            report.write("Warning: 1 unconstrained endpoint.\n")
        with self.assertRaisesRegex(ValueError, f"constraints .*{corner}"):
            check_electrical_repair(self.run_dir, self.metrics)
