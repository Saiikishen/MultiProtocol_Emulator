"""Specification tests for the synchronized timing rules, independent of RTL."""
import unittest

from emulator.timing_monitor import Rule, RuleConfig, TimingMonitor, Violation


def replay(cfg, pins):
    monitor = TimingMonitor(cfg)
    return [hit for sample in pins for hit in monitor.tick(sample)]


class TimingRuleTests(unittest.TestCase):
    def test_bounds_at_both_polarities_and_all_lane_pairs(self):
        for a in range(8):
            for b in range(8):
                if a == b:
                    continue
                for start, response in ((0, 0), (0, 1), (1, 0), (1, 1)):
                    cfg = RuleConfig(a, b, start, response, (3, 6), (3, 6), 6)
                    idle = ((1 - start) << a) | ((1 - response) << b)
                    active, done = idle ^ (1 << a), idle ^ (1 << b)
                    for duration in (2, 3, 4, 5, 6, 7):
                        expected = []
                        if duration == 7:
                            expected.append(Violation(Rule.MISSING, 6, 7, active))
                        if duration in (2, 7):
                            expected.extend(Violation(rule, duration, 1 + duration, done)
                                            for rule in (Rule.WIDTH, Rule.WINDOW))
                        # Closing A and the response on B arrive on the same sample.
                        self.assertEqual(replay(cfg, [idle] + [active] * duration + [done]), expected)

    def test_first_sample_and_partial_pulse_ignored(self):
        cfg = RuleConfig(width=(4, 4), window=(4, 4), deadline=0)
        self.assertEqual(replay(cfg, [0, 0, 3, 1, 3, 1]), [])
        self.assertEqual(replay(RuleConfig(), [1, 0, 3, 1, 0, 2]), [])

    def test_zero_interval_and_deadline_tie(self):
        for minimum in (0, 1):
            cfg = RuleConfig(window=(minimum, 1), deadline=0)
            expected = [Violation(Rule.WINDOW, 0, 1, 2)] if minimum else []
            self.assertEqual(replay(cfg, [1, 2, 2]), expected)
            self.assertEqual(replay(cfg, [1, 0, 2]), [Violation(Rule.MISSING, 0, 1, 0)])

    def test_missing_is_one_shot_and_late_response_remains_measurable(self):
        cfg = RuleConfig(window=(0, 3), deadline=3)
        self.assertEqual(replay(cfg, [1, 0, 0, 0, 2]), [])
        self.assertEqual(replay(cfg, [1, 0, 0, 0, 0, 0, 2]), [
            Violation(Rule.MISSING, 3, 4, 0),
            Violation(Rule.WINDOW, 5, 6, 2)])
        self.assertEqual(replay(cfg, [1] + [0] * 20), [Violation(Rule.MISSING, 3, 4, 0)])

    def test_no_retrigger_and_independent_deadlines(self):
        cfg = RuleConfig(window=(0, 2), deadline=2)
        # Entry ticks 1 and 3. The latter cannot restart the deadline it collides with.
        self.assertEqual(replay(cfg, [1, 0, 1, 0, 1, 2, 2, 2]), [
            Violation(Rule.MISSING, 2, 3, 0), Violation(Rule.WINDOW, 4, 5, 2)])
        # A new missing timer can expire while the original window still waits.
        self.assertEqual(replay(cfg, [1, 0, 1, 1, 0, 0, 0, 2]), [
            Violation(Rule.MISSING, 2, 3, 1), Violation(Rule.MISSING, 2, 6, 0),
            Violation(Rule.WINDOW, 6, 7, 2)])

    def test_width_and_missing_on_same_sample(self):
        cfg = RuleConfig(width=(4, 5), deadline=2)
        self.assertEqual(replay(cfg, [1, 0, 0, 1]), [
            Violation(Rule.WIDTH, 2, 3, 1), Violation(Rule.MISSING, 2, 3, 1)])

    def test_disarm_reset_and_reconfigure(self):
        monitor = TimingMonitor(RuleConfig(width=(10, 12), deadline=1))
        monitor.tick(1)
        monitor.tick(0)
        with self.assertRaises(RuntimeError):
            monitor.configure(RuleConfig())
        self.assertEqual(monitor.tick(1, armed=False), ())
        monitor.configure(RuleConfig(window=(4, 4)))
        self.assertEqual(monitor.tick(0), ())
        self.assertEqual(monitor.tick(2), ())
        monitor.tick(1)
        monitor.tick(0)
        monitor.reset()
        self.assertEqual(monitor.cycle, 0)
        self.assertEqual(monitor.tick(2), ())

    def test_timestamp_wrap_does_not_restart_intervals(self):
        monitor = TimingMonitor(RuleConfig(window=(0, 1), deadline=1))
        monitor.cycle = 0xfffffffe
        monitor.tick(1)
        monitor.tick(0)
        self.assertEqual(monitor.tick(0), (Violation(Rule.MISSING, 1, 0, 0),))
        self.assertEqual(monitor.tick(2), (Violation(Rule.WINDOW, 2, 1, 2),))

    def test_maximum_delay_and_saturation_are_distinct(self):
        cfg = RuleConfig(width=(0, 65535), window=(0, 65535), deadline=65535)
        self.assertEqual(replay(cfg, [1] + [0] * 65535 + [3]), [])
        self.assertEqual(replay(cfg, [1] + [0] * 65539 + [3]), [
            Violation(Rule.MISSING, 65535, 65536, 0),
            Violation(Rule.WIDTH, 65536, 65540, 3),
            Violation(Rule.WINDOW, 65536, 65540, 3)])

    def test_configuration_and_invalid_sample_are_rejected_atomically(self):
        for kwargs in [dict(pin_a=-1), dict(pin_b=8), dict(pin_a=1), dict(pin_b=False),
                       dict(start_level=True), dict(response_level=2), dict(width=(3, 2)),
                       dict(width=(0, 65536)), dict(window=[0, 2]), dict(window=(0,)),
                       dict(window=(0, False)), dict(deadline=-1), dict(deadline=65536),
                       dict(deadline=1.0), dict(i2c=1), dict(i2c=True, start_level=1)]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                RuleConfig(**kwargs)
        monitor = TimingMonitor(RuleConfig(deadline=1))
        monitor.tick(1)
        monitor.tick(0)
        for pins, armed in ((256, True), (False, True), (0, 2)):
            with self.assertRaises(ValueError):
                monitor.tick(pins, armed)
        self.assertEqual(monitor.tick(0), (Violation(Rule.MISSING, 1, 2, 0),))
