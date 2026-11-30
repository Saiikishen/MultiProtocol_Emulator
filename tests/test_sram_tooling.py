"""Fail-closed evidence checks for the SRAM test runner, without network access."""
import unittest

from tools.fetch_sram_models import FILES, git_blob_hash, verify_model
from tools.run_memory_rtl import inspect_netlist, parse_simulation
from tools.report_memory import MACRO


class SramEvidenceTests(unittest.TestCase):
    def test_git_blob_hash_includes_header(self):
        self.assertEqual(git_blob_hash(b''), 'e69de29bb2d1d6434b8b29ae775ad8c2e48c5391')
        with self.assertRaisesRegex(ValueError, 'wrong pinned'):
            verify_model(FILES[0], b'<html>not a model</html>')
        with self.assertRaisesRegex(ValueError, 'unknown SRAM'):
            verify_model('unlisted.v', b'')

    def test_missing_or_inconsistent_simulation_evidence_rejected(self):
        good = 'CASE_PASS boundaries\nMEMORY_RTL_PASS cases=1 checks=12 randomized_cycles=500 seed=0x1badf00d\n'
        self.assertEqual(parse_simulation(good)['assertion_checks'], 12)
        for bad in ('', good + good, good.replace('cases=1', 'cases=2'), good + 'ERROR: corrupt\n'):
            with self.subTest(log=bad), self.assertRaises(RuntimeError):
                parse_simulation(bad)

    def test_two_real_macros_required_without_array_or_latch_substitution(self):
        def fixture(types):
            return {'modules': {'mpe_dual_memory': {'cells': {
                str(i): {'type': kind} for i, kind in enumerate(types)}}}}
        self.assertEqual(inspect_netlist(fixture([MACRO, MACRO, '$_DFF_P_']))['macro_count'], 2)
        for kinds in ([MACRO], [MACRO]*3, [MACRO, MACRO, '$mem_v2'], [MACRO, MACRO, '$_DLATCH_P_']):
            with self.subTest(types=kinds), self.assertRaises(RuntimeError):
                inspect_netlist(fixture(kinds))


if __name__ == '__main__':
    unittest.main()
