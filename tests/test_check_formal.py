"""Reject incomplete proofs and vacuous reachability checks."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.check_formal import check_formal


def log(name, count, signal):
    rows = [f"Top module:  \\{name}_formal"]
    for witness in (False, True):
        rows.append("6. Executing SAT pass (solving SAT problems in the circuit).")
        for step in range(1, 11):
            rows.append(f"Setting up time step {step}:")
            constraint = r"\rst_n = 1'0" if step == 1 else "{ } = { }"
            rows.append(f"Final constraint equation: {constraint}")
            if witness:
                rows.append(f"Import proof-constraint: \\{signal} = 1'0")
            else:
                rows.extend(["Import proof for assert: property"] * count)
        result = "model found: FAIL!" if witness else "no model found: SUCCESS!"
        rows.append("SAT proof finished - " + result)
    for step in range(1, 11):
        bit = int(step == 7)
        rows.append(f"  {step} \\{signal}  {bit}  {bit}  {bit}")
    return "\n".join(rows + ["End of script. Logfile hash: example"])


class FormalLogTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        for name, count, signal in (("mailbox", 3, "exercised"), ("snapshot", 4, "replaced"),
                                    ("monitor_record", 8, "replaced")):
            (self.folder / f"{name}.log").write_text(log(name, count, signal), encoding="utf-8")

    def test_proof_and_witness_required_for_each_harness(self):
        results = check_formal(self.folder)
        self.assertEqual(set(results), {"mailbox", "snapshot", "monitor_record"})
        for name, result in results.items():
            self.assertEqual(result["harness"], f"test/core/{name}_formal.v")
            self.assertEqual(result["depth"], 10)
            self.assertEqual(result["status"], "pass")
        (self.folder / "snapshot.log").unlink()
        with self.assertRaises(FileNotFoundError):
            check_formal(self.folder)

    def test_incomplete_or_wrong_evidence_is_rejected(self):
        target = self.folder / "snapshot.log"
        saved = target.read_text(encoding="utf-8")
        for old, new in (
            ("snapshot_formal", "monitor_record_formal"),
            ("End of script.", ""),
            ("Setting up time step 10:", "Setting up time step 9:"),
            ("Import proof for assert:", "ignored:"),
            (r"\rst_n = 1'0", r"\rst_n = 1'1"),
            ("model found: FAIL!", "no model found: SUCCESS!"),
            ("no model found: SUCCESS!", "model found: FAIL!"),
            (r"\replaced = 1'0", r"\exercised = 1'0"),
            ("1  1  1", "0  0  0"),
            (r"10 \replaced", r"10 \other"),
            ("End of script.", "ERROR: timeout\nEnd of script."),
            (saved, saved * 2),
        ):
            with self.subTest(old=old[:35]):
                target.write_text(saved.replace(old, new, 1), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "snapshot"):
                    check_formal(self.folder)
