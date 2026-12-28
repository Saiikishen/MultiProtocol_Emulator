"""Independent counts and fault injections for the bounded wait experiment."""
from dataclasses import replace
import unittest
from unittest.mock import patch

from emulator.assembler import assemble
from emulator.wait_benchmark import CASES, check_trace, expected, source
from tools.run_wait_benchmark import check_log, report, standalone


class WaitBenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = report()

    def test_full_phase_sweep_and_distinct_boundary_probes(self):
        self.assertEqual(len(CASES), 259)
        for i, width in enumerate((1, 2, 4, 8)):
            self.assertEqual(CASES[i * 64:(i + 1) * 64], tuple((t, width) for t in range(64)))
        self.assertEqual(CASES[-3:], ((64, 1), (65, 8), (None, 0)))

    def test_sizes_hits_and_latency_across_all_phases(self):
        cases = [
            ("wait", 6, [64, 64, 64, 64], 0),
            ("counted", 10, [8, 16, 32, 64], 7),
            ("unrolled", 39, [16, 32, 64, 64], 3),
        ]
        for method, size, hits, jitter in cases:
            with self.subTest(method=method):
                result = self.data["methods"][method]
                self.assertEqual(result["standalone_words"], size)
                self.assertEqual(result["batch_words"], size + 7)
                widths = result["pulse_width_ticks"]
                self.assertEqual([v["hits"] for v in widths.values()], hits)
                self.assertEqual([v["misses"] for v in widths.values()], [64 - n for n in hits])
                for key, base in [("detection_ticks", 0), ("response_ticks", 4)]:
                    self.assertEqual(widths["8"][key], {
                        "min": base, "mean": base + jitter / 2, "max": base + jitter,
                        "peak_to_peak": jitter,
                    })

    def test_deadline_wins_and_timeout_reporting_is_separate(self):
        for method, timeout in [("wait", 68), ("counted", 72), ("unrolled", 68)]:
            probes = self.data["methods"][method]["boundary_probes"]
            self.assertEqual(probes["tie"], {"hit": True, "last_sample_tick": 64, "output_tick": 68})
            for name in ("late", "absent"):
                self.assertEqual(probes[name], {"hit": False, "last_sample_tick": 64, "output_tick": timeout})

    def test_shortened_firmware_deadline_is_detected(self):
        short = source("wait").replace("HIGH, 64", "HIGH, 63")
        self.assertNotEqual(assemble(short), assemble(source("wait")))
        with patch("tools.run_wait_benchmark.source", return_value=short):
            with self.assertRaisesRegex(AssertionError, "onset 64, width 1"):
                standalone("wait")

    def test_delayed_status_corrupt_peer_and_truncated_capture_fail(self):
        trace = expected("wait", True)
        # The first event is immediate. Marker +4 samples, +8 drives the status.
        self.assertEqual(trace.enables[7:10], bytes([6, 7, 7]))
        for altered in (replace(trace, enables=trace.enables[:-1]),
                        replace(trace, enables=trace.enables[:8] + b"\x06" + trace.enables[9:]),
                        replace(trace, outputs=bytes([trace.outputs[0] ^ 4]) + trace.outputs[1:])):
            with self.assertRaises(AssertionError):
                check_trace("wait", True, altered)

    def test_log_requires_all_six_matched_traces_and_completion(self):
        lines = ["iverilog -o sim.vvp ../src/mpe_system.v"]
        for method, item in self.data["methods"].items():
            for busy, mode in enumerate(("idle", "busy")):
                lines.append(f"BENCH {method} busy={busy} trials=259 ticks={item['ticks_per_batch']} "
                             f"sha256={item['trace_sha256'][mode]}")
        lines.append("benchmark_wait.compare_wait_pins passed")
        lines.append("TESTS=1 PASS=1 FAIL=0 SKIP=0")
        log = "\n".join(lines)
        check_log(self.data, log)
        gate = log.replace("../src/mpe_system.v", "-DGL_TEST gate_level_netlist.v")
        check_log(self.data, gate, gates=True)
        with self.assertRaises(ValueError):
            check_log(self.data, log, gates=True)
        for bad in (gate, log + "\n" + lines[1], "\n".join(lines[1:]), "\n".join(lines[:-1]),
                    log.replace(lines[3], ""), log + "\nTESTS=1 PASS=0 FAIL=1 SKIP=0",
                    log.replace("sha256=", "sha256=0", 1), log.replace("trials=259", "trials=258")):
            with self.assertRaises(ValueError):
                check_log(self.data, bad)


if __name__ == "__main__":
    unittest.main()
