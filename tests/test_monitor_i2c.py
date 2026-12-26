"""Day 15 wire traces observed by the Day 16 timing model."""
import unittest

from emulator.timing_monitor import Rule, RuleConfig, TimingMonitor
from tools.run_monitor_demo import controller_samples, run_demo


class MonitorI2CTests(unittest.TestCase):
    def test_width_sweep_at_fixed_firmware_timeout(self):
        report = run_demo()
        cases = report['cases']
        self.assertEqual(report['pin_trace_differences'], 0)
        self.assertEqual([c['scl_low_ticks'] for c in cases], [100, 129, 130, 131, 137, 355, None])
        self.assertEqual([c['controller_result'] for c in cases], [0] * 6 + [3])
        self.assertTrue(all(c['hit'] is None for c in cases[:3]))
        for case in cases[3:6]:
            with self.subTest(stretch=case['stretch_ticks']):
                self.assertEqual(case['hit'], {
                    'rule': 'WIDTH', 'interval': case['scl_low_ticks'],
                    'timestamp': case['raw_rise_tick'] + 3, 'pins': 0xfd,
                })
                self.assertIsNone(case['wait_timeout_tick'])
        # The +255 case has an edge exactly at the deadline. The held
        # case has no edge and both timeout decisions share the same tick.
        self.assertEqual(cases[5]['hit']['timestamp'], 1407)
        self.assertEqual(cases[6]['hit'], {
            'rule': 'MISSING', 'interval': 355, 'timestamp': 1407, 'pins': 0xfc,
        })
        self.assertEqual(cases[6]['wait_timeout_tick'], 1407)

        # At all four decisions core 0 is executing the clock wait at PC
        # 77. Its eventual halt must not be mistaken for the deciding edge.
        for case in cases:
            hit = case['hit']
            saved = case['record_at_halt']
            if hit is None:
                self.assertIsNone(saved)
            else:
                self.assertGreater(case['halt_tick'], hit['timestamp'])
                self.assertEqual(saved, {**hit, 'hits': 4 if case['held_low'] else 1,
                                         'pc': 77, 'phase': 4, 'running': 1, 'mailbox_counts': 0})

    def test_every_data_edge_and_no_start_or_stop_edges(self):
        samples = controller_samples(0)
        # A 100-tick minimum deliberately rejects every data transition
        # during a 100-tick low phase, including those on falling SCL.
        for level in (0, 1):
            monitor = TimingMonitor(RuleConfig(i2c=True, window=(100, 100), response_level=level))
            hits = [h for pins in samples for h in monitor.tick(pins)]
            self.assertTrue(all(h.rule == Rule.WINDOW for h in hits))
            expected, framing = [], []
            fall = None
            for tick in range(1, len(samples)):
                old, pins = samples[tick - 1], samples[tick]
                if old & 1 and not (pins & 1):
                    fall = tick
                if (old ^ pins) & 2 and ((pins >> 1) & 1) == level:
                    if pins & 1:
                        framing.append(tick)
                    else:
                        self.assertIsNotNone(fall)
                        expected.append((tick, tick - fall))
            self.assertEqual(framing, [152, 4052] if level == 0 else [9752])
            self.assertEqual(len(expected), 16 if level == 0 else 17)
            self.assertEqual([(h.timestamp, h.interval) for h in hits], expected)

    def test_data_release_during_abort_is_separate_from_missing_clock(self):
        samples = controller_samples(100000)
        monitor = TimingMonitor(RuleConfig(i2c=True, window=(0, 99), response_level=1, deadline=355))
        hits = [h for pins in samples for h in monitor.tick(pins)]
        # SDA rises during cleanup while SCL remains low. The monitor
        # should register a late data transition after the clock timeout.
        self.assertEqual([(h.rule, h.timestamp, h.interval, h.pins) for h in hits], [
            (Rule.MISSING, 1407, 355, 0xfc), (Rule.WINDOW, 1522, 470, 0xfe),
        ])
