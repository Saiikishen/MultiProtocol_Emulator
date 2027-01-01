"""Negative controls for extracted timing evidence. No PDK or OpenSTA needed."""
import unittest

from tools.check_timing import check_log, coverage


class ConstraintPathTests(unittest.TestCase):
    def setUp(self):
        self.corner = "nom_typ_1p20V_25C"
        self.reference = {"period_ns": 50, "slack_ns": {self.corner: {"top": {"min": 0.1, "max": 1}}}}
        unused = [f"ui_in[{i}]" for i in range(3, 8)]
        unused += [f"clkload{i}/X" for i in [*range(18), 23]]
        unused += [f"clkload{i}/Y" for i in [*range(18, 23), 24]]
        header = [" time 1ns", " capacitance 1pF",
                  "CLOCK clk 50.000000 propagated", "Found 30 unannotated drivers.", *unused,
                  "Found 0 partially unannotated drivers.", "bank0/A_CLK (high) 0.2 25.0 24.8 (MET)",
                  "worst slack max 1.0", "worst slack min 0.1"]
        rows = []
        for delay in ("max", "min"):
            for group, (side, pins) in coverage().items():
                for pin in sorted(pins):
                    start = {"cs_to_miso": "ui_in[0]", "gate_ena": "ena", "gate_rst_n": "rst_n"}.get(group, "reg/Q")
                    end = "reg/RESET_B" if group == "release" else "reg/D"
                    if side == "from":
                        start = pin
                    else:
                        end = pin
                    rows.append(f"PATH {delay} {group} {start} {end} 1.24")
        self.log = "\n".join([*header, *rows, f"DONE {self.corner}"])

    def test_complete_log(self):
        paths = check_log(self.log, self.corner, self.reference)["paths"]
        self.assertEqual(sum(p["pins"] for p in paths.values()), 252)
        self.assertEqual(paths["capture0"]["pins"], 60)
        self.assertEqual(paths["read1"]["pins"], 32)
        self.assertEqual(paths["gate_ena"]["pins"], 18)

    def reject(self, changes):
        for old, new in changes:
            with self.subTest(old=old, new=new):
                self.assertIn(old, self.log)
                with self.assertRaises(ValueError):
                    check_log(self.log.replace(old, new, 1), self.corner, self.reference)

    def test_missing_and_duplicate_lanes(self):
        self.reject([
            ("bank0.sram/A_BM[31]", "bank0.sram/A_BM[15]"),
            ("bank1.sram/A_DOUT[17]", "bank1.sram/A_DOUT[18]"),
            ("PATH min sampled uio_in[3]", "PATH min sampled ui_in[3]"),
            ("PATH max gate_ena ena", "PATH max gate_ena rst_n"),
            ("PATH min cs_to_miso ui_in[0]", "PATH min cs_to_miso reg/Q"),
            ("PATH max clocked_outputs reg/Q", "PATH max clocked_outputs rst_n"),
            ("PATH min release ena reg/RESET_B 1.24\n", ""),
        ])

    def test_clock_parasitics_and_diagnostics(self):
        self.reject([
            ("CLOCK clk 50.000000", "CLOCK clk 40.000000"),
            ("time 1ns", "time 1ps"), ("capacitance 1pF", "capacitance 1fF"),
            ("propagated", "ideal"), ("clkload1/X", "reg/Q"),
            ("0 partially", "1 partially"), ("DONE", "Warning: no clock\nDONE"),
            ("(MET)", "(VIOLATED)"), ("DONE", "TRUNCATED"),
        ])

    def test_wrong_or_invalid_slack(self):
        self.reject([("min 0.1", "min 0.11"), ("max 1.0", "max -1.0"),
                     ("1.24", "-0.001"), ("1.24", "nan"), ("1.24", "inf")])
