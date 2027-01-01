"""Check the active timing sources and reject changes in isolated copies."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.constraint_contract import ROOT, constraint_contract


class ConstraintContractTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "src").mkdir()
        for name in ("info.yaml", "src/project.v", "src/config.json", "src/mpe.sdc"):
            (self.root / name).write_bytes((ROOT / name).read_bytes())

    def reject_edits(self, name, edits):
        path = self.root / name
        original = path.read_text(encoding="utf-8")
        for old, new in edits:
            with self.subTest(file=name, old=old, new=new):
                self.assertIn(old, original)
                path.write_text(original.replace(old, new, 1), encoding="utf-8")
                with self.assertRaises(ValueError):
                    constraint_contract(self.root)

    def test_live_budget(self):
        report = constraint_contract()
        self.assertEqual(json.loads(json.dumps(report)), constraint_contract(self.root))
        self.assertEqual((report["clock_hz"], report["period_ns"]), (20_000_000, 50))
        self.assertEqual((report["nonclock_input_bits"], report["output_bits"]), (18, 24))
        for direction in ("input", "output"):
            self.assertEqual(report[f"{direction}_delay_ns"], {"min": 0, "max": 10})
        self.assertEqual(report["timing_derate"], {"early": 0.95, "late": 1.05})
        self.assertEqual(report["timing_exceptions"], [])
        self.assertEqual(len(report["sram_instances"]), 2)
        self.assertEqual(len(report["sram_liberty"]), 3)
        self.assertTrue(report["sram_liberty"]["nom_fast_1p32V_m40C"][0].endswith("_fast_1p32V_m55C.lib"))

    def test_project_clock(self):
        self.reject_edits("info.yaml", [
            ("20000000", "25000000"),
            ("  clock_hz:", "  clock_hz: 1000000\n  clock_hz:"),
            ("  clock_hz:", "  # clock_hz:"),
            ("  clock_hz:", "  'clock_hz' : 1000000\n  clock_hz:"),
            ("tt_um_saiikishen_mpe", "different_top"),
        ])

    def test_shared_budget(self):
        self.reject_edits("src/config.json", [
            ('"CLOCK_PERIOD": 50', '"CLOCK_PERIOD": 40'),
            ('"CLOCK_PORT": "clk"', '"CLOCK_PORT": "ui_in[1]"'),
            ('"CLOCK_PORT":', '"CLOCK_PORT": "other", "CLOCK_PORT":'),
            ('"RUN_CTS": 1', '"RUN_CTS": 0'),
            ('"PL_RESIZER_HOLD_SLACK_MARGIN": 0.1', '"PL_RESIZER_HOLD_SLACK_MARGIN": 0'),
            ('"GRT_RESIZER_HOLD_SLACK_MARGIN": 0.05', '"GRT_RESIZER_HOLD_SLACK_MARGIN": 0'),
            ('"RUN_CTS": 1', '"RUN_CTS": 1, "pdk::*": {"CLOCK_PERIOD": 80}'),
            ('"RUN_CTS": 1', '"RUN_CTS": 1, "STA_CORNERS": ["nom_typ_1p20V_25C"]'),
            ('"PNR_SDC_FILE": "dir::mpe.sdc"', '"PNR_SDC_FILE": "dir::other.sdc"'),
            ('"SIGNOFF_SDC_FILE": "dir::mpe.sdc"', '"SIGNOFF_SDC_FILE": "dir::other.sdc"'),
        ])

    def test_sram_banks_and_corner_mapping(self):
        self.reject_edits("src/config.json", [
            ("bank1.sram", "bank2.sram"),
            ('"instances": {', '"instances": {"extra": {},'),
            ('"MACROS": {', '"MACROS": {"extra": {},'),
            ("nom_slow_1p08V_125C", "nom_slow_1p08V_25C"),
            ("_typ_1p20V_25C.lib", "_slow_1p08V_125C.lib"),
            ("_fast_1p32V_m55C.lib", "_fast_1p32V_m40C.lib"),
        ])

    def test_top_interface(self):
        self.reject_edits("src/project.v", [
            ("[7:0] ui_in", "[6:0] ui_in"),
            ("[7:0] uio_oe", "[7:0] extra"),
            ("clk,", "clk, input wire spare,"),
        ])

    def test_sdc_clock_and_io_coverage(self):
        self.reject_edits("src/mpe.sdc", [
            ("get_ports clk", "get_ports rst_n"),
            ("-period $::env(CLOCK_PERIOD)", "-period 51"),
            ("ena rst_n", "ena"),
            ("ui_in[*]", "ui_in[0]"),
            ("0.20 *", "0.25 *"),
            ("set_input_delay -clock $clock -min", "# set_input_delay -clock $clock -min"),
            ("-max $budget [all_outputs]", "-max $budget [get_ports uo_out]"),
            ("-min 0 [all_outputs]", "-min 1 [all_outputs]"),
            ("unset_propagated_clock", "set_propagated_clock"),
            ("\n    set_propagated_clock", "\n    unset_propagated_clock"),
        ])

    def test_sdc_electrical_limits(self):
        self.reject_edits("src/mpe.sdc", [
            ("sg13cmos5l_buf_4", "sg13cmos5l_buf_1"), ("-pin X", "-pin A"),
            ("set_load 0.006", "set_load 0.003"), ("uncertainty 0.25", "uncertainty 0"),
            ("transition 0.15", "transition 0.05"), ("max_fanout 10", "max_fanout 20"),
            ("-early 0.95", "-early 1.0"), ("-late 1.05", "-late 1.0"),
        ])

    def test_sdc_exceptions_and_overrides(self):
        path = self.root / "src/mpe.sdc"
        original = path.read_text(encoding="utf-8")
        path.write_text("# set_false_path is a comment\n" + original, encoding="utf-8")
        self.assertEqual(constraint_contract(self.root), constraint_contract())
        for suffix in ("set_false_path -from [all_inputs]", "set_multicycle_path 2",
                       "set_clock_uncertainty 0 $clock", "source other.sdc"):
            with self.subTest(suffix=suffix):
                path.write_text(original + "\n" + suffix, encoding="utf-8")
                with self.assertRaises(ValueError):
                    constraint_contract(self.root)
        path.write_text(original, encoding="utf-8")
        self.reject_edits("src/mpe.sdc", [
            ("set sysclk", "# skipped \\\nset sysclk"),
            ("-late 1.05", "-late 1.05; set_timing_derate -late 1.0"),
        ])
