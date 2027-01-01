"""Independent schedules, exact deadline ties and deliberately bad observations."""
import unittest

from tools.mailbox_timing import (
    Transfer, both_full, burst, check_ready, compare, measure, paced, simulate,
)


class MailboxTimingTests(unittest.TestCase):
    def test_throughput_has_loop_overhead_and_excludes_warmup(self):
        for duplex, cadence in ((False, 2), (True, 4)):
            _, rows = simulate(burst(duplex))
            self.assertEqual(len(rows), 1 + int(duplex))
            for row in rows:
                self.assertEqual(row["window"]["words"], 31 * 64)
                self.assertEqual(row["window"]["ticks"], 31 * (64 * cadence + 4))
                self.assertEqual(row["delivery_gap_ticks"], [cadence, cadence + 4])
                self.assertEqual(row["accepted"], 2048)
                self.assertEqual(row["full_ticks"], 0)
                self.assertEqual(row["timeout_ticks"], {})

    def test_cumulative_blocking_is_distinct_from_a_single_wait(self):
        _, (row,) = simulate(paced(6, 20))
        self.assertEqual(row["window"], {"words": 224, "ticks": 7 * 644, "words_per_second": 993788.82})
        self.assertEqual(row["max_send_wait"], 18)
        self.assertEqual(row["send_wait_ticks"], 3532)
        self.assertEqual(row["latency_ticks"], [1, 57])
        self.assertEqual(row["max_residence_ticks"], 43)
        self.assertEqual(row["queued"], [])

    def test_first_transfer_visibility_on_final_wait_sample(self):
        # First RECV issues at 8. The SEND on edge 15 becomes visible on 16.
        for skew, accepted in ((7, True), (8, False)):
            events, (row,) = simulate(paced(6, 6, start_tx=skew, deadline=8, blocks=1))
            if accepted:
                self.assertIn((16, 1, "recv", 0xf831), events)
                self.assertEqual(row["delivered"], 32)
            else:
                self.assertIn((16, 1, "timeout_recv", 0), events)
                self.assertEqual(row["queued"], [0xf831, 0xf932])
                self.assertEqual(row["delivered"], 0)

    def test_full_queue_requires_space_before_the_deadline(self):
        for skew, accepted in ((19, True), (20, False)):
            events, (row,) = simulate(paced(6, 6, start_rx=skew, deadline=8, blocks=1))
            if accepted:
                self.assertIn((28, 0, "send", 0xfa33), events)
                self.assertEqual(row["delivered"], 32)
            else:
                self.assertIn((28, 0, "timeout_send", 0), events)
                self.assertIn((28, 1, "recv", 0xf831), events)
                self.assertEqual(row["delivered"], 2)
                self.assertNotIn("window", row)

    def test_symmetric_full_fifos_end_with_queued_data(self):
        _, rows = simulate(both_full())
        for row in rows:
            self.assertEqual(row["timeout_ticks"], {"send": 24})
            self.assertEqual((row["accepted"], row["delivered"], len(row["queued"])), (2, 0, 2))
            self.assertEqual(row["full_ticks"], 18)
            self.assertIsNone(row["latency_ticks"])

    def test_corrupt_or_late_event_fails(self):
        send = Transfer(8, 8, 8, 0xf831, False)
        with self.assertRaisesRegex(ValueError, "deadline"):
            check_ready([Transfer(8, 8, 8, 0xf831, False)], [send], 0)
        with self.assertRaisesRegex(ValueError, "conservation"):
            measure(paced(6, 6), 0, [send], [Transfer(8, 9, 8, 7, False)], [], 10)
        for observed in ([], [(9, 0, "send", 1)], [(8, 0, "send", 2)]):
            with self.assertRaises(ValueError):
                compare("bad", [(8, 0, "send", 1)], observed)
