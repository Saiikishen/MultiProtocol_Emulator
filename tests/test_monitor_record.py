"""Hand-derived first-violation records from synchronized pin traces."""
from dataclasses import FrozenInstanceError
import unittest

from emulator.timing_monitor import MonitorRecord, MonitorSnapshot, Rule, RuleConfig, TimingMonitor


IDLE = dict(pc=0, phase=0, running=0, mailbox_counts=0)
ACTIVE = dict(pc=(0x100ab << 17) | 0x12345, phase=(4 << 3) | 2, running=3, mailbox_counts=0b0110)


class MonitorRecordTests(unittest.TestCase):
    def setUp(self):
        self.record = MonitorRecord()

    def test_width_wins_with_its_own_interval_and_all_hit_bits(self):
        # First pulse lasts 1 tick. A second opens at 3 and closes at 5,
        # while the first request still owns the response timer from tick 1.
        for other, last, mask in ((dict(window=(0, 1)), 0xa7, 0b011),
                                  (dict(deadline=4), 0xa5, 0b101)):
            with self.subTest(other=other):
                self.record.reset()
                monitor = TimingMonitor(RuleConfig(width=(1, 1), **other))
                for pins in (1, 0, 1, 0, 0):
                    self.assertIsNone(self.record.tick(monitor.tick(pins), **IDLE))
                events = monitor.tick(last)
                self.assertEqual([e.interval for e in events], [2, 4])
                # Priority must survive changes in the order of the inputs.
                snapshot = self.record.tick(events[::-1], **ACTIVE)
                self.assertEqual(snapshot, MonitorSnapshot(
                    Rule.WIDTH, mask, 2, 5, last, ACTIVE['pc'], ACTIVE['phase'], 3, 0b0110))
                self.assertIs(self.record.tick(monitor.tick(0), **IDLE), snapshot)

    def test_retention_through_later_hits_disarm_reconfigure_and_delay(self):
        monitor = TimingMonitor(RuleConfig(window=(0, 1), deadline=1))
        for pins in (1, 0):
            self.assertIsNone(self.record.tick(monitor.tick(pins), **IDLE))
        first = self.record.tick(monitor.tick(0xfc), **ACTIVE)
        self.assertEqual(first, MonitorSnapshot(
            Rule.MISSING, 4, 1, 2, 0xfc, ACTIVE['pc'], ACTIVE['phase'], 3, 0b0110))
        with self.assertRaises(FrozenInstanceError):
            first.interval = 5
        # A late response trips WINDOW, then the observer is reconfigured.
        self.assertIs(self.record.tick(monitor.tick(2), **IDLE), first)
        self.assertIs(self.record.tick(monitor.tick(0, armed=False), **IDLE), first)
        monitor.configure(RuleConfig(width=(2, 2)))
        for pins in (1, 0, 1):
            self.assertIs(self.record.tick(monitor.tick(pins), **IDLE), first)
        for _ in range(4096):
            self.assertIs(self.record.tick(monitor.tick(1), **IDLE), first)
        self.assertIsNone(self.record.tick(monitor.tick(1, armed=False), ack=True, **IDLE))
        self.assertIsNone(self.record.snapshot)

    def test_ack_and_new_hit_on_wrap_replace_all_fields(self):
        monitor = TimingMonitor(RuleConfig(window=(0, 1), deadline=1))
        monitor.cycle = 0xfffffffd
        for pins in (1, 0):
            self.record.tick(monitor.tick(pins), **IDLE)
        self.assertEqual(self.record.tick(monitor.tick(0x84), **ACTIVE),
                         MonitorSnapshot(Rule.MISSING, 4, 1, 0xffffffff, 0x84,
                                         ACTIVE['pc'], ACTIVE['phase'], 3, 0b0110))
        # The late response closes the original window exactly at timestamp 0.
        second = self.record.tick(monitor.tick(2), ack=True, **IDLE)
        self.assertEqual(second, MonitorSnapshot(Rule.WINDOW, 2, 2, 0, 2, 0, 0, 0, 0))
        self.assertIs(self.record.snapshot, second)
        self.record.reset()
        self.assertIsNone(self.record.snapshot)

    def test_empty_ack_preserves_zero_interval_hit_and_ack_does_not_cancel_timer(self):
        monitor = TimingMonitor(RuleConfig(window=(1, 1), deadline=1))
        self.assertIsNone(self.record.tick(monitor.tick(1), ack=True, **IDLE))
        self.assertEqual(self.record.tick(monitor.tick(2), ack=True, **IDLE),
                         MonitorSnapshot(Rule.WINDOW, 2, 0, 1, 2, 0, 0, 0, 0))
        self.record.tick(monitor.tick(1), **IDLE)
        self.assertIsNone(self.record.tick(monitor.tick(0), ack=True, **IDLE))
        self.assertEqual(self.record.tick(monitor.tick(0), **IDLE),
                         MonitorSnapshot(Rule.MISSING, 4, 1, 4, 0, 0, 0, 0, 0))

    def test_saturated_interval_retains_bit_16(self):
        monitor = TimingMonitor(RuleConfig(width=(0, 65535)))
        self.record.tick(monitor.tick(1), **IDLE)
        for _ in range(65537):
            self.record.tick(monitor.tick(0), **IDLE)
        self.assertEqual(self.record.tick(monitor.tick(1), **IDLE),
                         MonitorSnapshot(Rule.WIDTH, 1, 65536, 65538, 1, 0, 0, 0, 0))

    def test_invalid_context_or_mixed_samples_cannot_clear_saved_record(self):
        monitor = TimingMonitor(RuleConfig(deadline=0))
        monitor.tick(1)
        first = monitor.tick(0)
        saved = self.record.tick(first, **ACTIVE)
        for bad in (dict(pc=1 << 34), dict(phase=64), dict(running=4), dict(ack=1),
                    dict(mailbox_counts=3), dict(mailbox_counts=12), dict(mailbox_counts=16)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.record.tick((), **(IDLE | dict(ack=True) | bad))
            self.assertIs(self.record.snapshot, saved)
        monitor.tick(1)
        with self.assertRaises(ValueError):
            self.record.tick(first + monitor.tick(0), ack=True, **IDLE)
        self.assertIs(self.record.snapshot, saved)
