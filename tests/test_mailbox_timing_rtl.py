"""Guard the direct-core mailbox timing trace format independently of Icarus."""
import unittest

from tools.mailbox_timing_rtl import _events, _vectors


class MailboxTimingTraceTests(unittest.TestCase):
    def setUp(self):
        self.cases = {"transfer": ([0x1d000000, 0x01000000], [0x1e000001, 0x01000000], 5),
                      "empty": ([0x01000000], [0x1e000003, 0x01000000], 7)}
        self.log = """2 0 send 0
3 1 recv 0
4 0 halt 0
5 1 halt 0
END 0
2 0 halt 0
5 1 timeout_recv 0
7 1 halt 0
END 1
MAILBOX_TIMING_PASS
"""

    def test_order_and_endpoints(self):
        self.assertEqual(_vectors(self.cases).splitlines()[:4], ["2", "2 2 5", "1d000000", "01000000"])
        events = _events(self.log, self.cases)
        self.assertEqual(list(events), ["transfer", "empty"])
        self.assertEqual(events["transfer"], [(2, 0, "send", 0), (3, 1, "recv", 0),
                                               (4, 0, "halt", 0), (5, 1, "halt", 0)])
        self.assertEqual(events["empty"], [(2, 0, "halt", 0), (5, 1, "timeout_recv", 0), (7, 1, "halt", 0)])

    def test_invalid_images_and_tick_limits(self):
        for image, limit in (([], 3), ([1] * 257, 5), ([-1], 5), ([1 << 32], 5), ([1], 1), ([1], 2**31)):
            with self.subTest(image=len(image), limit=limit), self.assertRaises(ValueError):
                _vectors({"bad": ([0], image, limit)})

    def test_corrupted_or_incomplete_run(self):
        for old, new in (
            ("send 0", "send x"), ("send 0", "send 65536"),
            ("3 1 recv 0", "3 1 recv 0\n3 1 recv 0"),
            ("3 1 recv", "1 1 recv"), ("5 1 halt", "6 1 halt"),
            ("5 1 timeout_recv", "5 0 timeout_recv"),
            ("timeout_recv 0", "timeout_recv 1"), ("4 0 halt 0\n", ""),
            ("END 0", "END 1"), ("END 1\n", ""), ("MAILBOX_TIMING_PASS", "FATAL"),
        ):
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                _events(self.log.replace(old, new, 1), self.cases)
