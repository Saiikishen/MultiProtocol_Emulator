"""Offline regression tests for the routed CMOS5L report collector."""
from pathlib import Path
import tempfile
import unittest

from tools.collect_routed import routing_passes, timing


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
