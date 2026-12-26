"""Guard the structural path screen without invoking external tools."""
import unittest

from tools.run_monitor_area import MACRO, check_configurations, inspect


class MonitorAreaTests(unittest.TestCase):
    def setUp(self):
        # Minimal flattened graph. Gates 502 and 503 link a register to
        # the SRAM write port. The SRAM read reaches another register
        # through gate 504. Counting through the SRAM would give a false path.
        nets = {
            'system_i.engines.cores[0].engine.registers': list(range(10, 138)),
            'system_i.engines.cores[1].engine.registers': list(range(138, 266)),
            'system_i.pin_sync': list(range(266, 274)),
        }
        cells = {str(q): {'type': 'dff', 'connections': {'Q': [q], 'D': [q], 'CLK': [2]}}
                 for q in range(10, 274)}
        cells['bank'] = {'type': MACRO, 'connections': {
            'A_DOUT': [500], 'A_DIN': [503], 'A_ADDR': ['0'], 'A_BM': ['1'],
            'A_REN': ['1'], 'A_WEN': ['1'], 'A_MEN': ['1']}}
        for q, d in [(502, 10), (503, 502), (504, 500)]:
            cells[str(q)] = {'type': 'inv', 'connections': {'X': [q], 'A': [d]},
                             'port_directions': {'X': 'output', 'A': 'input'}}
        cells['138']['connections']['D'] = [504]
        cells['139']['connections']['D'] = [502]
        self.module = {'ports': {'clk': {'bits': [2]}}, 'cells': cells,
                       'netnames': {k: {'bits': v, 'hide_name': 0} for k, v in nets.items()}}

    def test_routing_changes_preserve_mapping_comparison(self):
        reference = {'GRT_ADJUSTMENT': 0.24, 'CLOCK_PERIOD': 50, 'GRT_ALLOW_CONGESTION': 0}
        current = dict(reference, GRT_ADJUSTMENT=0.18, OPENROAD_THREADS=4)
        check_configurations(reference, current)
        for change in ({'CLOCK_PERIOD': 60}, {'GRT_ALLOW_CONGESTION': 1}, {'MACROS': {}}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check_configurations(reference, current | change)

    def test_registers_and_sram_end_paths(self):
        report = inspect(self.module, monitored=False)
        self.assertEqual(report['retained']['core_register_file_bits'], 256)
        paths = report['longest_combinational_paths']
        self.assertEqual(paths['register_to_register']['levels'], 1)
        self.assertEqual(paths['register_to_sram']['levels'], 2)
        self.assertEqual(paths['sram_to_register']['levels'], 1)

    def test_missing_register_or_unexpected_clock_fails(self):
        self.module['cells']['10']['connections']['CLK'] = [3]
        with self.assertRaisesRegex(ValueError, 'sequential'):
            inspect(self.module, monitored=False)
        del self.module['cells']['10']
        with self.assertRaisesRegex(ValueError, 'register'):
            inspect(self.module, monitored=False)


if __name__ == '__main__':
    unittest.main()
