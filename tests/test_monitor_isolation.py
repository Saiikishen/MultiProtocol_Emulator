"""Guard the comparison of the ten monitor experiments across both simulators."""
import unittest

from tools.compare_monitor_pins import EXPECTED, compare
from tools.run_routed_gates import TESTS


def result(label):
    samples, rule, width = EXPECTED[label]
    record = bytearray(24)
    record[23] = 3
    if rule:
        record[:3] = bytes([1, rule, 1 << (rule - 1)])
        record[4:8] = width.to_bytes(4, 'little')
        record[8] = 42
    return f"ISOLATION {label} samples={samples} sha256={'a' * 64} record={record.hex()}"


def log(names, labels, *, gates):
    inputs = '-DGL_TEST gate_level_netlist.v' if gates else '../src/mpe_system.v'
    return '\n'.join([
        f'iverilog -o sim.vvp {inputs}',
        *[result(label) for label in labels],
        *[f'cocotb.regression test.{name} passed' for name in names],
        f'TESTS={len(names)} PASS={len(names)} FAIL=0 SKIP=0',
    ])


class MonitorComparisonTests(unittest.TestCase):
    def setUp(self):
        self.rtl = log(TESTS, EXPECTED, gates=False)
        self.gates = log(TESTS, EXPECTED, gates=True)

    def test_single_and_split_logs_agree(self):
        split = [log([name], [k for k in EXPECTED if k.startswith(name.split('_')[1])], gates=True)
                 for name in reversed(TESTS)]
        summary = compare([self.rtl], split)
        self.assertEqual(summary, compare([self.rtl], [self.gates]))
        self.assertEqual(len(summary['comparisons']), 10)
        self.assertEqual(summary['paired_samples_per_view'], 68278)

    def test_view_and_completion_required(self):
        for bad in (self.rtl, self.gates.replace('FAIL=0', 'FAIL=1'),
                    self.gates.replace('SKIP=0', 'SKIP=1'),
                    self.gates.replace(TESTS[0], TESTS[1]), self.gates.split('TESTS=')[0]):
            with self.assertRaises(ValueError):
                compare([self.rtl], [bad])

    def test_missing_duplicate_or_malformed_experiment_rejected(self):
        line = result('i2c_130')
        for bad in ('', line + '\n' + line, line[:-1], line.replace('11313', '11312'),
                    line.replace('record=00', 'record=01'), line.replace('130', '132')):
            with self.assertRaises(ValueError):
                compare([self.rtl], [self.gates.replace(line, bad)])

    def test_one_tick_or_trace_difference_rejected(self):
        for before, after in [('2a000000', '2b000000'), ('sha256=a', 'sha256=b')]:
            with self.assertRaisesRegex(ValueError, 'disagree on uart_8e1'):
                compare([self.rtl], [self.gates.replace(before, after, 1)])

    def test_shared_interval_error_rejected_even_if_views_agree(self):
        logs = [s.replace('0103040063010000', '0103040062010000') for s in (self.rtl, self.gates)]
        with self.assertRaisesRegex(ValueError, 'Unexpected .*i2c_stalled'):
            compare([logs[0]], [logs[1]])
