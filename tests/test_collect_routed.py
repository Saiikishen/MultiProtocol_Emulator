"""Offline regression tests for the routed CMOS5L report collector."""
import json
from pathlib import Path
import tempfile
import unittest

from tools.collect_routed import collect, digest, routing_passes, timing


LOG = """[INFO DRT-0194] Start detail routing.
[INFO DRT-0199]   Number of violations = 19.
[INFO DRT-0199]   Number of violations = 1.
[INFO DRT-0199]   Number of violations = 0.
[INFO ANT-0002] Found 2 net violations.
[INFO ANT-0001] Found 3 pin violations.
[INFO GRT-0015] Inserted 4 diodes.
[INFO DRT-0194] Start detail routing.
[INFO DRT-0199]   Number of violations = 5.
[INFO DRT-0199]   Number of violations = 0.
"""


class RouterEvidence(unittest.TestCase):
    def test_fresh_history_for_each_repair(self):
        passes = routing_passes(LOG, {"route__drc_errors": 0, "route__drc_errors__iter:8": 101})
        self.assertEqual(passes[0], {"router_violations": [19, 1, 0], "antenna_nets": 2,
                                     "antenna_pins": 3, "diodes_added": 4})
        self.assertEqual(passes[1], {"router_violations": [5, 0]})

    def test_truncated_or_inconsistent_result(self):
        for log in ("", LOG + "[INFO DRT-0194] Start detail routing.", LOG.rsplit("\n", 2)[0]):
            with self.subTest(log=log), self.assertRaises(ValueError):
                routing_passes(log, {"route__drc_errors": 0})

    def test_project_ir_uses_verified_model_and_final_route(self):
        with tempfile.TemporaryDirectory() as temp:
            run = Path(temp) / "wokwi"
            drt, eco, ant, sta, ir = [run / name for name in (
                "45-openroad-detailedrouting", "46-project-inputholdrepair",
                "48-openroad-checkantennas-1", "57-openroad-stapostpnr", "58-project-sramirdropreport")]
            bridge = ir / "bridge-check"
            for folder in (drt, eco, ant, sta, bridge):
                folder.mkdir(parents=True)

            def save(path, data):
                path.write_text(json.dumps(data))

            save(run / "resolved.json", {"DESIGN_NAME": "test", "PDK": "test", "CLOCK_PERIOD": 50,
                                         "STA_CORNERS": [], "meta": {"librelane_version": "test"}})
            (drt / "runtime.txt").write_text("1s")
            (drt / "openroad-detailedrouting.log").write_text(LOG)
            route = {"route__drc_errors": 0, "route__wirelength": 140, "route__vias": 15}
            save(drt / "or_metrics_out.json", route)
            final = {**route, "route__wirelength": 152, "route__vias": 19}
            save(eco / "state_out.json", {"metrics": final})
            save(ant / "or_metrics_out.json", {"antenna__violating__nets": 0, "antenna__violating__pins": 0})
            inputs = {k: f"/runner/wokwi/{k}" for k in ("nl", "pnl", "def", "spef")}
            for key in inputs:
                (run / key).write_text(key)
            save(sta / "state_in.json", {**inputs, "metrics": final, "spef": {"nom_*": inputs["spef"]}})
            save(sta / "state_out.json", {"metrics": {"design__disconnected_pin__count": 0,
                                                       "design__critical_disconnected_pin__count": 0}})
            save(ir / "or_metrics_out.json", {"flow__errors__count": 0})
            save(ir / "state_out.json", {})
            (ir / "project-sramirdropreport.log").write_text("+ read_db /ir/bridge-check/power.odb\n")
            (bridge / "needs-geometry-check").touch()
            (bridge / "VPWR.rpt").write_text("markers")
            (bridge / "power.lef").write_text("temporary model")
            (bridge / "original.def").write_text("def")
            (bridge / "roundtrip.def").write_text("def")
            save(bridge / "geometry.json", {
                "geometry_check": "pass", "psm_boxes_explained": 34,
                "input_sha256": {"def": digest(run / "def"), "vpwr_rpt": digest(bridge / "VPWR.rpt")},
                "ir_only_lef_sha256": digest(bridge / "power.lef")})

            report = collect(run)
            routing = report["detailed_routing"]
            self.assertEqual((routing["wire_length_um"], routing["vias"]), (152, 19))
            self.assertEqual(routing["pre_eco"]["wire_length_um"], 140)
            self.assertEqual(report["ir_analysis"]["sram_bridge_model"]["psm_boxes_explained"], 34)
            self.assertIn(f"{ir.name}/bridge-check/geometry.json", report["sha256"])
            save(eco / "state_out.json", {"metrics": route})
            with self.assertRaisesRegex(ValueError, "route metrics disagree"):
                collect(run)
            save(eco / "state_out.json", {"metrics": final})
            (bridge / "power.lef").write_text("unverified")
            with self.assertRaisesRegex(ValueError, "SRAM bridge evidence"):
                collect(run)
            (run / "58-openroad-irdropreport").mkdir()
            with self.assertRaisesRegex(ValueError, "found 2"):
                collect(run)


class CornerEvidence(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "fast"
        self.path.mkdir()
        (self.path / "violator_list.rpt").write_text("[hold in-reg] rst_n -> ff/RESET_B : -0.014000\n")
        (self.path / "checks.rpt").write_text(
            "report_checks -unconstrained\nStartpoint: ena\nEndpoint: ff\n"
            "max cap violation count 1\nmax slew violation count 2\nmax fanout violation count 3\n"
            "check_setup -verbose -unconstrained_endpoints -no_clock\n=====\n"
        )
        values = {
            "design__max_cap_violation__count": 1, "design__max_slew_violation__count": 2,
            "design__max_fanout_violation__count": 3, "timing__unannotated_net__count": 10,
            "timing__unannotated_net_filtered__count": 0,
        }
        for kind, suffix, ws in [("setup", "max", 0.34), ("hold", "min", -0.014)]:
            (self.path / f"ws.{suffix}.rpt").write_text(f"fast: {ws}\n")
            values[f"timing__{kind}__ws"] = ws
            values[f"timing__{kind}__tns"] = min(ws, 0)
            values[f"timing__{kind}_vio__count"] = int(ws < 0)
            values[f"timing__{kind}_r2r_vio__count"] = 0
            values[f"timing__{kind}_r2r__ws"] = 0.05
        self.metrics = {key + "__corner:fast": value for key, value in values.items()}

    def test_input_hold_and_verbose_constraint_check(self):
        result = timing(self.path, self.metrics)
        self.assertEqual(result["hold"]["paths"][0]["start"], "rst_n")
        self.assertEqual(result["hold"]["register_to_register_violations"], 0)
        self.assertEqual(result["check_setup_diagnostics"], [])
        with (self.path / "checks.rpt").open("a") as stream:
            stream.write("Warning: 2 unconstrained endpoints.\n")
        self.assertEqual(timing(self.path, self.metrics)["check_setup_diagnostics"],
                         ["Warning: 2 unconstrained endpoints."])

    def test_rejects_inherited_metrics_and_missing_violators(self):
        for key in ("timing__hold__ws", "timing__setup__ws", "design__max_cap_violation__count",
                    "timing__hold_vio__count"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                timing(self.path, {**self.metrics, key + "__corner:fast": 0})
