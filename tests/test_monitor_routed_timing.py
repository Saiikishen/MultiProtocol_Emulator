"""Offline checks for the post-fill monitor register and path selectors."""
import unittest

from tools.monitor_routed_timing import check_output, monitor_flops


class RoutedMonitorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fields = [('hits', 3), ('interval', 17), ('mailbox_counts', 4), ('pc', 34),
                  ('phase', 6), ('pins', 8), ('rule', 2), ('running', 2), ('timestamp', 32)]
        nets = ['controller.record_valid']
        nets += [f'controller.record_{name}[{i}]' for name, n in fields for i in range(n)]
        nets += [f'pin_sync[{i}]' for i in range(8)] + ['pin_meta[0]']
        cls.netlist = ''.join(
            f'sg13cmos5l_dfrbpq_1 _{i}_ (.D(data),\n .Q(\\system_i.{net} ), .CLK(clk));\n'
            for i, net in enumerate(nets))
        cls.record, cls.sync = monitor_flops(cls.netlist)
        cls.log = ('Found 2 unannotated drivers.\n ui_in[3]\n clkload7/X\n'
                   'Found 0 partially unannotated drivers.\n')
        for delay, slack in [('max', '22.50'), ('min', '0.09')]:
            cls.log += f'worst slack {delay} {slack}\nMONITOR to_record {delay}\n'
            for i in range(109):
                cls.log += f'Startpoint: _1_\nEndpoint: _{i}_\n'
                cls.log += f'{slack if i == 2 else "30.00"} slack (MET)\n'
            cls.log += (f'MONITOR pin_sync_to_record {delay}\n'
                        'Startpoint: _109_\nEndpoint: _0_\n24.00 slack (MET)\n')
        cls.log += 'MONITOR done\n'

    def test_q_nets_require_every_expected_bit(self):
        self.assertEqual((len(self.record), len(self.sync)), (109, 8))
        self.assertNotIn('_117_', self.sync)
        for name in ('record_valid', 'record_pc[33]', 'pin_sync[7]'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                monitor_flops(self.netlist.replace(name, 'pin_sync[0]'))

    def test_worst_path_and_selected_gpio(self):
        result = check_output(self.log, self.record, self.sync)
        self.assertEqual(result['top'], {'min': 0.09, 'max': 22.5})
        self.assertEqual(result['to_record']['min'], {
            'slack_ns': 0.09, 'from': 'controller.record_hits[0]', 'to': 'controller.record_hits[1]'})
        self.assertEqual(result['pin_sync_to_record']['max']['from'], 'pin_sync[0]')

    def test_incomplete_or_failing_reports_are_rejected(self):
        for old, new in [
                ('Startpoint: _1_\nEndpoint: _7_\n30.00 slack (MET)\n', ''),
                ('Endpoint: _6_', 'Endpoint: _5_'),
                ('Startpoint: _109_\nEndpoint: _0_\n24.00 slack (MET)\n', ''),
                ('worst slack min 0.09', 'worst slack min -0.01'),
                ('22.50 slack (MET)', '-0.01 slack (VIOLATED)'),
                ('24.00 slack (MET)', '-0.01 slack (MET)'),
                ('clkload7/X', '_109_/Q'),
                ('Found 0 partially', 'Found 1 partially'),
                ('MONITOR done', '')]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                check_output(self.log.replace(old, new, 1), self.record, self.sync)
