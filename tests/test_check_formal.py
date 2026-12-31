"""Reject incomplete proofs and vacuous reachability checks."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.check_formal import check_counterexample, check_formal


def log(name, count, signal):
    rows = [f"Top module:  \\{name}_formal"]
    for witness in (False, True):
        rows.append("6. Executing SAT pass (solving SAT problems in the circuit).")
        depth = 12 if name == "ownership" else 10
        if name == "wait" and not witness:
            depth = 2
        for step in range(1, depth + 1):
            rows.append(f"Setting up time step {step}:")
            reset = name != "wait" or witness
            constraint = r"\rst_n = 1'0" if reset and step == 1 else "{ } = { }"
            rows.append(f"Final constraint equation: {constraint}")
            if step == 1 and name == "wait":
                rows.append(r"Final init constraint equation: { \tie \observe } = 2'00")
            if witness:
                rows.append(f"Import proof-constraint: \\{signal} = 1'0")
            else:
                rows.extend(["Import proof for assert: property"] * count)
        result = "model found: FAIL!" if witness else "no model found: SUCCESS!"
        rows.append("SAT proof finished - " + result)
    for step in range(1, depth + 1):
        bit = int(step == depth)
        rows.append(f"  {step} \\{signal}  {bit}  {bit}  {bit}")
    return "\n".join(rows + ["End of script. Logfile hash: example"])


class FormalLogTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        for name, count, signal in (("mailbox", 3, "exercised"), ("snapshot", 4, "replaced"),
                                    ("monitor_record", 8, "replaced"), ("ownership", 13, "contested"),
                                    ("wait", 13, "deadline_recv")):
            (self.folder / f"{name}.log").write_text(log(name, count, signal), encoding="utf-8")

    def test_proof_and_witness_required_for_each_harness(self):
        results = check_formal(self.folder)
        self.assertEqual(set(results), {"mailbox", "snapshot", "monitor_record", "ownership", "wait"})
        for name, result in results.items():
            self.assertEqual(result["harness"], f"test/core/{name}_formal.v")
            self.assertEqual(result["depth"], {"ownership": 12, "wait": 2}.get(name, 10))
            self.assertEqual(result["reset_first"], name != "wait")
            self.assertEqual(result["first_witness_step"], 12 if name == "ownership" else 10)
            self.assertEqual(result["status"], "pass")
        (self.folder / "snapshot.log").unlink()
        with self.assertRaises(FileNotFoundError):
            check_formal(self.folder)

    def test_wait_proof_must_allow_arbitrary_initial_core_state(self):
        path = self.folder / "wait.log"
        original = path.read_text()
        for old, new in (
            ("{ } = { }", r"\rst_n = 1'0"),
            (r"\rst_n = 1'0", "{ } = { }"),
            (r"\tie \observe", r"\tie \core.remaining \observe"),
            ("2'00", "2'10"),
            ("Setting up time step 2:", "Setting up time step 3:"),
        ):
            with self.subTest(change=old):
                path.write_text(original.replace(old, new, 1))
                with self.assertRaisesRegex(ValueError, "wait"):
                    check_formal(self.folder)

    def test_fault_must_break_the_assertion_pass(self):
        for name in ("wait", "ownership"):
            original = (self.folder / f"{name}.log").read_text()
            proof = original.partition("no model found: SUCCESS!")[0]
            failed = proof + "model found: FAIL!\nERROR: Called with -verify and proof did fail!\n"
            check_counterexample(name, failed, 1)
            for bad, code in ((failed, 0), (original, 1), (failed.replace("-verify", "-falsify"), 1),
                              (failed.replace("Import proof for assert:", "ignored:", 1), 1),
                              (failed + "ERROR: syntax error\n", 1), (failed, -9)):
                with self.subTest(name=name, code=code), self.assertRaises(ValueError):
                    check_counterexample(name, bad, code)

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
