"""Independent checks for the pin-only stream and its model replay."""
import json
import unittest

from emulator.stream_stress import check_pins, check_status, last_words, missing_record
from tools.check_stream import ROOT, check_queues, read_capture, replay


class StreamTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = json.loads((ROOT / "reports/day21_stream.json").read_text(encoding="utf-8"))
        cls.capture = cls.report["capture"]

    def test_saved_trace_replays_including_both_queues(self):
        self.assertEqual(replay(self.capture), self.report)
        self.assertEqual(last_words(0), bytes.fromhex("2ffe 30ff 3100 3201"))
        self.assertEqual(last_words(1), bytes.fromhex("ac2d ad2e"))

    def test_fifo_order_at_full_and_partial_occupancy(self):
        queues = [[0xf831, 0xf932], [0x27ae, 0x28af]]
        check_queues(queues, 6)
        check_queues([[0xf932], [0x28af]], 10)
        check_queues([[], []], 22)
        for sender in (0, 1):
            altered = [q.copy() for q in queues]
            altered[sender].reverse()
            with self.assertRaisesRegex(AssertionError, f"FIFO {sender}, tick 6"):
                check_queues(altered, 6)

    def test_status_uses_pre_edge_latch_and_program_counter(self):
        # At tick 48, GPIO 1 has yet to rise. Both cores are executing PC 10.
        reply = bytes.fromhex("01010201 0a000000 26000000 30000000 02000002 00000000")
        self.assertEqual(check_status(1, reply, 0), 48)
        for i in (2, 4, 12, 16, 18, 19, 21):
            altered = bytearray(reply)
            altered[i] ^= 1
            with self.assertRaises(AssertionError):
                check_status(1, altered, 0)

    def test_missing_record_remains_valid_at_zero(self):
        first = 2**32 - 40971
        record = missing_record(first)
        self.assertEqual(record, bytes.fromhex("01030400 08000000 00000000 1f000000 1a000000 25030203"))
        replay(dict(self.capture, first=first, monitor=record.hex()))

    def test_counter_wrap_with_both_mailboxes_full(self):
        # Tick 6 of pair 501 appends the second word to both FIFOs.
        first = 2**32 - (500 * 40 + 6)
        shifted = dict(self.capture, first=first, monitor=missing_record(first).hex())
        self.assertEqual(replay(shifted)["steady_stream"], self.report["steady_stream"])

    def test_control_windows_pin_timing_and_release(self):
        # Compact synthetic STOP / START trace with an eight-tick gap.
        data = bytearray([0, 0] + ([1] * 8 + [2] * 10 + [0] * 22) * 1024)
        data += bytes([1] * 8 + [0] * 12 + [2] * 14 + [0] * 6 + [0])
        oe = bytearray([3] * (2 + 40960 + 12) + [1] * 8 + [3] * 16 + [1] * 4 + [0])
        windows = [range(t, t + 1) for t in (40972, 40980, 41000)]
        self.assertEqual(check_pins(data, oe, *windows)["ticks"], 41003)
        with self.assertRaisesRegex(AssertionError, "control transition"):
            check_pins(data, oe, range(40971, 40972), *windows[1:])
        for trace, i, bit in ((data, 10, 2), (data, 40995, 2), (oe, 5000, 4), (oe, 40975, 2)):
            trace[i] ^= bit
            with self.assertRaises(AssertionError):
                check_pins(data, oe, *windows)
            trace[i] ^= bit
        with self.assertRaisesRegex(AssertionError, "final release"):
            check_pins(data[:-1], oe[:-1], *windows)

    def test_logs_require_one_complete_correct_view(self):
        line = "STREAM " + json.dumps(self.capture)
        log = ("iverilog -o sim ../src/mpe_system.v\n" + line
               + "\nconcurrent_stress.concurrent_mailbox_pins passed\nTESTS=1 PASS=1 FAIL=0 SKIP=0\n")
        gate = log.replace("../src/mpe_system.v", "-DGL_TEST gate_level_netlist.v")
        self.assertEqual(read_capture(gate, gates=True), read_capture(log))
        for bad in (gate, log.replace(line, ""), log + line, log.replace("FAIL=0", "FAIL=1"),
                    log.replace(" passed", " failed"), log + log,
                    log.replace(self.capture["monitor"], "00")):
            with self.assertRaises(ValueError):
                read_capture(bad)


if __name__ == "__main__":
    unittest.main()
