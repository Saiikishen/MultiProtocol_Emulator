"""Cross-check measured byte counts against independent wire and instruction budgets."""
import json
import unittest

from tools.protocol_timing import ROOT, compare, measure, record, service


class ProtocolTimingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = measure()

    def test_report_reproduces(self):
        saved = json.loads((ROOT / "reports/day28_protocol_timing.json").read_bytes())
        self.assertEqual(self.data, saved)

    def test_uart_divider_and_fractional_rx(self):
        uart = self.data["uart_8e1_115200"]
        # TX drives an idle bit at tick one, followed by eight 11-cell frames.
        ends = [1 + 174 * (1 + 11 * n) for n in range(1, 9)]
        self.assertEqual(uart["tx"]["completed_ticks"], ends)
        self.assertEqual(uart["tx"]["gap_spread_ticks"], 0)
        for ppm in (-20000, 0, 20000):
            rx = uart["rx_by_ppm"][str(ppm)]
            rate = 115200 * (1_000_000 + ppm)
            starts = [211 + (n * 11 * 20_000_000 * 1_000_000 + rate - 1) // rate for n in range(8)]
            # Sample stop at 10.5 bit periods, then 8 two-cycle instructions to publish.
            self.assertEqual(rx["completed_ticks"], [tick + 10 * 174 + 87 + 16 for tick in starts])
            self.assertEqual(rx["gap_spread_ticks"], 1)

    def test_all_spi_modes_and_select_guards(self):
        rows = self.data["spi"]
        self.assertEqual([(r["mode"], r["sck_hz"]) for r in rows],
                         [(mode, hz) for hz in (200000, 250000) for mode in range(4)])
        for row in rows:
            half = 10_000_000 // row["sck_hz"]
            self.assertEqual(row["edge_spacing_ticks"], half)
            self.assertEqual(row["cs_low_ticks"], 63 + 127 * half + 57)
            self.assertEqual((row["gap_min_ticks"], row["gap_max_ticks"]), (16 * half,) * 2)

    def test_cumulative_i2c_stretch(self):
        cases = self.data["i2c_100khz"]
        # Two address bytes, four payload bytes, repeated START and STOP.
        baseline = [3871, 5671, 9565, 11365]
        for name, pulls in (("baseline", [0] * 56), ("alternating", [0, 255] * 28),
                            ("deadline", [255] * 56)):
            row = cases[name]
            expected = [t + sum(pulls[:n]) for t, n in zip(baseline, (18, 27, 46, 55))]
            self.assertEqual(row["completed_ticks"], expected)
            self.assertEqual(row["scl_releases"], 6 * 9 + 2)
            self.assertEqual(row["stop_tick"] - row["start_ticks"][0],
                             6 * 9 * 200 + 100 + 300 + 200 + sum(pulls))
            self.assertEqual(row["start_to_halt_ticks"], 11665 + sum(pulls))

    def test_timeout_after_all_i2c_data(self):
        cases = self.data["i2c_100khz"]
        late = cases["late_stop"]
        self.assertEqual(late["completed_ticks"], cases["deadline"]["completed_ticks"])
        self.assertEqual(late["timeout_tick"] - late["stop_scl_release_tick"], 2 + 256)
        self.assertEqual(late["halt_tick"] - late["timeout_tick"], 118)
        self.assertEqual(late["result"], 3)
        self.assertNotIn("payload_bytes_per_second", late)

    def test_bad_counts_timing_and_peer_interference(self):
        with self.assertRaisesRegex(RuntimeError, "byte count"):
            record([12], 3, 25)
        with self.assertRaisesRegex(RuntimeError, "schedule"):
            service([12, 12], 25)
        with self.assertRaisesRegex(RuntimeError, "waveform"):
            compare(lambda peer: ({"count": 3}, bytes([int(peer)])))
        self.assertEqual(service([2, 4], 9)["payload_bytes_per_second"], 4_000_000)
