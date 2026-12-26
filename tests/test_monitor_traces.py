"""Sanity checks for the Day 18 raw SPI-controlled monitor experiments."""
from struct import unpack
import unittest

from tools.monitor_traces import Event, traces


class MonitorTraceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = {case.name: case for case in traces()}

    def test_valid_schedules_and_event_fields(self):
        self.assertEqual(len(self.cases), len(list(traces())))
        self.assertEqual({event.mask for case in self.cases.values() for event in case.events},
                         {1, 2, 3, 4, 5})
        for case in self.cases.values():
            with self.subTest(name=case.name):
                selector, options, lo, hi, start, end, deadline = unpack('<BB5H', case.config)
                self.assertNotEqual(selector & 7, (selector >> 3) & 7)
                self.assertFalse(options & 8 and selector & 64)
                self.assertTrue(options & 7)
                self.assertLess(options, 16)
                self.assertLessEqual(lo, hi)
                self.assertLessEqual(start, end)
                self.assertEqual(case.pins[:3], case.pins[:1] * 3)
                self.assertEqual(case.pins[-4:], case.pins[-1:] * 4)
                previous = -1
                for e in case.events:
                    self.assertLess(previous, e.tick)
                    self.assertLess(e.tick, len(case.pins) - 3)
                    previous = e.tick
                    self.assertEqual(e.mask & options, e.mask)
                    self.assertEqual(e.rule, min(i + 1 for i in range(3) if e.mask & (1 << i)))
                    self.assertEqual(e.interval, (e.width, e.window, deadline)[e.rule - 1])
                    if not e.mask & 1:
                        self.assertEqual(e.width, 0)
                    if not e.mask & 2:
                        self.assertEqual(e.window, 0)

    def test_actual_lane_transition_spacing_at_each_boundary(self):
        for prefix, a, b, first, last in (('width', 0, 0, 3, 6), ('window', 6, 3, 4, 7)):
            for ticks in range(first - 1, last + 2):
                case = self.cases[f'{prefix}_{ticks}']
                with self.subTest(name=case.name):
                    changes = [(i, (before ^ after) & 0x7f)
                               for i, (before, after) in enumerate(zip(case.pins, case.pins[1:]), 1)
                               if (before ^ after) & 0x7f]
                    self.assertEqual(changes, [(3, 1 << a), (3 + ticks, 1 << b)])
                    if first <= ticks <= last:
                        self.assertEqual(case.events, ())
                    else:
                        self.assertEqual([(e.tick, e.interval) for e in case.events], [(3 + ticks, ticks)])

    def test_deadline_and_retrigger_examples(self):
        self.assertEqual(self.cases['deadline_tie'].events, ())
        self.assertEqual(self.cases['deadline_late'].events, (
            Event(7, 4, 0, 0, 4, 3), Event(8, 2, 0, 5, 5, 2)))
        self.assertEqual(self.cases['width_window'].events, (Event(9, 3, 3, 6, 3, 1),))
        self.assertEqual(self.cases['width_missing'].events, (Event(9, 5, 3, 0, 3, 1),))
        self.assertEqual(self.cases['max_tie'].events, ())
        self.assertEqual(self.cases['saturation'].events[0].interval, 1 << 16)

    def test_i2c_framing_and_data_are_separate(self):
        for name in ('i2c_starts', 'i2c_stop', 'i2c_rise_tie'):
            self.assertEqual(self.cases[name].events, ())
        self.assertEqual(self.cases['i2c_late'].events, (Event(6, 2, 0, 2, 2, 2),))
        self.assertEqual(self.cases['i2c_stuck'].events, (Event(7, 4, 0, 0, 3, 3),))
