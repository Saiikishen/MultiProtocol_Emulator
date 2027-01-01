"""Independent SPI duration and peer activity checks, with no simulator dependency."""
from copy import deepcopy
import unittest

from tools.host_timing import summarize


def fixture():
    capture = {}
    for case, period, rises in (("idle", 0, 0), ("peer_only", 16, 5745),
                                ("balanced", 12, 7628), ("uneven", 28, 3269)):
        rows = [["STATUS", "OK", 88, 320, 48, 6608] for _ in range(6)]
        if case in ("idle", "peer_only"):
            rows += [["WRITE_DATA", "OK", 344, 320, 104, 10760] for _ in range(3)]
            rows += [["READ_DATA", "OK", 88, 320, 104, 6664] for _ in range(3)]
        else:
            rows += [["WRITE_DATA", "CORE_RUNNING", 344, 320, 56, 10712] for _ in range(3)]
            rows += [["READ_DATA", "CORE_RUNNING", 88, 320, 24, 6584] for _ in range(3)]
        stamps = [(i * 6608 - 11000) % 2**32 for i in range(6)]
        capture[case] = dict(rows=rows, timestamps=stamps, rises=rises, periods=[period] if period else [])
    return capture


class HostTimingTests(unittest.TestCase):
    def test_rates_exclude_rejections_and_allow_timestamp_wrap(self):
        cases = summarize(fixture())["cases"]
        self.assertEqual(cases["idle"]["elapsed_ticks"], 91920)
        self.assertEqual(cases["peer_only"]["bursts"]["READ_DATA"]["useful_bytes_per_second"], 96038.415)
        self.assertEqual(cases["balanced"]["bursts"]["WRITE_DATA"]["useful_bytes_per_second"], 0)
        self.assertEqual(cases["uneven"]["inferred_mailbox_word_pairs_per_second"], 714285.714)

    def test_wrong_fetch_request_status_or_timing(self):
        for index, field, wrong in ((0, 3, 312), (6, 2, 88), (9, 1, "OK"),
                                    (5, 4, 49), (1, 5, 6607)):
            capture = fixture()
            capture["balanced"]["rows"][index][field] = wrong
            with self.subTest(index=index), self.assertRaises(ValueError):
                summarize(capture)

    def test_incomplete_work_and_perturbed_peer(self):
        complete = fixture()
        for field, wrong in (("periods", [28, 29]), ("rises", 3200),
                             ("timestamps", [100] * 6), ("rows", [])):
            capture = deepcopy(complete)
            capture["uneven"][field] = wrong
            with self.subTest(field=field), self.assertRaises(ValueError):
                summarize(capture)
        del complete["peer_only"]
        with self.assertRaises(ValueError):
            summarize(complete)

    def test_extra_poll_under_load(self):
        capture = fixture()
        row = capture["peer_only"]["rows"][-1]
        row[4] += 8
        row[5] += 8
        with self.assertRaisesRegex(ValueError, "Active peer"):
            summarize(capture)
