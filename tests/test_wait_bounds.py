"""Check the full reference matrix against independently parsed simulator rows."""
import json
from pathlib import Path
import unittest

from tools.run_wait_bounds import check_output


class WaitReportTests(unittest.TestCase):
    def test_complete_matrix_and_corruption(self):
        path = Path(__file__).resolve().parents[1] / "reports/day26_wait_bounds.json"
        reference = json.loads(path.read_text(encoding="utf-8"))
        lines = []
        for op in range(4):
            cause = (1, 1, 8, 9)[op]
            for n, last in ((0, 0xffff0001), (65535, 0)):
                lines.append(f"PASS {op} {n} 0 {last:08x} 2 {cause}")
                lines.append(f"PASS {op} {n} 2 {last:08x} 1 0")
                lines.append(f"PASS {op} {n} 3 {last:08x} 2 {cause}")
            lines.append(f"PASS {op} 65535 1 ffffffff 1 0")
            lines.append(f"PASS {op} 65535 4 00000000 0 0")
        matrix = "\n".join(lines)
        self.assertEqual(check_output(matrix), reference)
        for bad in (lines[:-1], lines + lines[:1], lines + ["PASS 4 0 0 ffff0001 2 1"],
                    lines[:-1] + ["PASS 3 65535 4 00000000 1 0"]):
            with self.assertRaises(ValueError):
                check_output("\n".join(bad))
        for old, new in (("ffffffff", "fffffffe"), ("00000000 2 9", "00000000 2 8")):
            with self.assertRaises(ValueError):
                check_output(matrix.replace(old, new, 1))
