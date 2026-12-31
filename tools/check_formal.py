"""Validate complete Yosys logs after each bounded check exits successfully."""
from dataclasses import dataclass
from pathlib import Path
import re


@dataclass(frozen=True)
class Harness:
    assertions: int
    witness: str
    depth: int = 10
    witness_depth: int = 10
    reset_proof: bool = True


HARNESSES = {
    "mailbox": Harness(3, "exercised"),
    "snapshot": Harness(4, "replaced"),
    "monitor_record": Harness(8, "replaced"),
    "ownership": Harness(13, "contested", 12, 12),
    "wait": Harness(13, "deadline_recv", depth=2, reset_proof=False),
}


def _check_pass(name, stage, *, witness=False, expect_failure=False):
    spec = HARNESSES[name]
    depth = spec.witness_depth if witness else spec.depth
    reset = witness or spec.reset_proof
    expected = "model found: FAIL!" if witness or expect_failure else "no model found: SUCCESS!"
    if re.findall(r"^SAT proof finished - (.*)$", stage, re.M) != [expected]:
        raise ValueError(f"{name}: expected SAT outcome {expected}")
    steps = re.split(r"^Setting up time step (\d+):$", stage, flags=re.M)
    if list(map(int, steps[1::2])) != list(range(1, depth + 1)):
        raise ValueError(f"{name}: expected steps 1 through {depth}")
    if name == "wait":
        # Initializing any DUT state would narrow the arbitrary transition proof.
        init = re.findall(r"^Final init constraint equation: (.*)$", stage, re.M)
        if init not in ([r"{ \tie \observe } = 2'00"], [r"{ \observe \tie } = 2'00"]):
            raise ValueError("wait: expected only the two history flags initialized")
    for index, body in enumerate(steps[2::2], 1):
        constraint = r"\rst_n = 1'0" if reset and index == 1 else "{ } = { }"
        if re.findall(r"^Final constraint equation: (.*)$", body, re.M) != [constraint]:
            raise ValueError(f"{name}: unexpected constraints at step {index}")
        assertions = body.count("Import proof for assert:")
        targets = re.findall(r"^Import proof-constraint: (.*)$", body, re.M)
        obligations = (0, [f"\\{spec.witness} = 1'0"]) if witness else (spec.assertions, [])
        if (assertions, targets) != obligations:
            raise ValueError(f"{name}: wrong proof obligations at step {index}")


def _passes(name, text, count):
    tops = re.findall(r"^Top module:\s+\\(\w+)", text, re.M)
    passes = re.split(r"^\d+\. Executing SAT pass\b.*$", text, flags=re.M)[1:]
    if set(tops) != {f"{name}_formal"} or len(passes) != count:
        raise ValueError(f"{name}: expected {count} SAT passes with the correct top module")
    return passes


def check_counterexample(name, text, returncode):
    """An injected RTL error must fail the assertion query, never the witness query."""
    errors = re.findall("^ERROR: .*$", text, re.M)
    if returncode != 1 or errors != ["ERROR: Called with -verify and proof did fail!"]:
        raise ValueError(f"{name}: expected a failed -verify query")
    proof, = _passes(name, text, 1)
    _check_pass(name, proof, expect_failure=True)


def _check_log(name, text):
    spec = HARNESSES[name]
    proof, witness = _passes(name, text, 2)
    if "ERROR:" in text or text.count("End of script.") != 1 or "End of script." not in witness:
        raise ValueError(f"{name}: expected one complete run")
    _check_pass(name, proof)
    _check_pass(name, witness, witness=True)
    signal = spec.witness
    trace = re.findall(rf"^\s*(\d+)\s+\\{signal}\s+([01])\s+\2\s+\2\s*$", witness, re.M)
    reached = [int(step) for step, bit in trace if bit == "1"]
    if [int(step) for step, _ in trace] != list(range(1, spec.witness_depth + 1)) or not reached:
        raise ValueError(f"{name}: missing or incomplete {signal} witness")
    return {"harness": f"test/core/{name}_formal.v", "depth": spec.depth,
            "assertions_per_step": spec.assertions, "reset_first": spec.reset_proof,
            "witness": signal, "witness_depth": spec.witness_depth,
            "first_witness_step": reached[0], "status": "pass"}


def check_formal(log_dir: Path):
    """Require assertion proofs and witnesses from all fresh logs."""
    return {name: _check_log(name, (log_dir / f"{name}.log").read_text(encoding="utf-8"))
            for name in HARNESSES}
