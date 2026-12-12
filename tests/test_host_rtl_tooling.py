"""Reject incomplete serial-test evidence and unexpected generated clocks."""
import unittest

from tools.report_memory import MACRO
from tools.run_host_rtl import inspect_structure, parse_simulation
from emulator.host import Response, Status, decode_response


class HostRtlEvidenceTests(unittest.TestCase):
    def test_missing_scenarios_or_unclean_runs_are_not_passes(self):
        expected = ['framing', 'execution']
        good = 'CASE_PASS framing\nCASE_PASS execution\nHOST_RTL_PASS cases=2 checks=42\n'
        self.assertEqual(parse_simulation(good, expected)['assertion_checks'], 42)
        for bad in ('', good + good, good + 'HOST_RTL_FAIL\n',
                    good.replace('CASE_PASS execution\n', ''),
                    good.replace('checks=42', 'checks=0')):
            with self.subTest(log=bad), self.assertRaises(RuntimeError):
                parse_simulation(bad, expected)

    def test_wrong_clock_or_missing_sram_is_rejected(self):
        cells = {'sram0': {'type': MACRO}, 'sram1': {'type': MACRO}}
        cells.update({f'ff{i}': {'type': '$_DFF_PP0_', 'connections': {'C': [2]}}
                      for i in range(256)})
        netlist = {'modules': {'mpe_system': {'ports': {'clk': {'bits': [2]}}, 'cells': cells}}}
        self.assertTrue(inspect_structure(netlist)['all_flip_flops_use_system_clock'])
        cells['ff0']['connections']['C'] = [3]
        with self.assertRaisesRegex(RuntimeError, 'clock'):
            inspect_structure(netlist)
        cells['ff0']['connections']['C'] = [2]
        del cells['sram0']
        with self.assertRaisesRegex(RuntimeError, 'SRAM'):
            inspect_structure(netlist)

    def test_host_decoder_preserves_hardware_internal_error(self):
        response = Response(7, Status.INTERNAL_ERROR)
        self.assertEqual(decode_response(bytes.fromhex('5a01071000c1f0')), response)


if __name__ == '__main__':
    unittest.main()
