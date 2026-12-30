"""Validate complete Yosys logs after each bounded check exits successfully."""
from pathlib import Path
import re

# Number of independent assertions per harness and required reachability output.
HARNESSES = {"mailbox": (3, "exercised"), "snapshot": (4, "replaced"),
             "monitor_record": (8, "replaced")}
DEPTH = 10


def _check_log(name, text):
    count, signal = HARNESSES[name]
    harness = f"{name}_formal"
    tops = re.findall(r"^Top module:\s+\\(\w+)", text, re.M)
    passes = re.split(r"^\d+\. Executing SAT pass\b.*$", text, flags=re.M)
    if (set(tops) != {harness} or len(passes) != 3 or "ERROR:" in text
            or text.count("End of script.") != 1 or "End of script." not in passes[2]):
        raise ValueError(f"{name}: expected one complete run of {harness} with two SAT passes")

    # The second query tries to prove that the witness output is always zero.
    # Only this query must produce a counterexample.
    for stage, result, obligations in (
        (passes[1], "no model found: SUCCESS!", (count, [])),
        (passes[2], "model found: FAIL!", (0, [f"\\{signal} = 1'0"])),
    ):
        if re.findall(r"^SAT proof finished - (.*)$", stage, re.M) != [result]:
            raise ValueError(f"{name}: expected SAT outcome {result}")
        steps = re.split(r"^Setting up time step (\d+):$", stage, flags=re.M)
        if list(map(int, steps[1::2])) != list(range(1, DEPTH + 1)):
            raise ValueError(f"{name}: expected steps 1 through {DEPTH}")
        for index, body in enumerate(steps[2::2], 1):
            constraint = r"\rst_n = 1'0" if index == 1 else "{ } = { }"
            if re.findall(r"^Final constraint equation: (.*)$", body, re.M) != [constraint]:
                raise ValueError(f"{name}: unexpected constraints at step {index}")
            assertions = body.count("Import proof for assert:")
            targets = re.findall(r"^Import proof-constraint: (.*)$", body, re.M)
            if (assertions, targets) != obligations:
                raise ValueError(f"{name}: wrong proof obligations at step {index}")

    trace = re.findall(rf"^\s*(\d+)\s+\\{signal}\s+([01])\s+\2\s+\2\s*$", passes[2], re.M)
    if ([int(step) for step, bit in trace] != list(range(1, DEPTH + 1))
            or not any(bit == "1" for _, bit in trace)):
        raise ValueError(f"{name}: missing or incomplete {signal} witness")
    return {"harness": f"test/core/{harness}.v", "depth": DEPTH,
            "assertions_per_step": count, "witness": signal, "status": "pass"}


def check_formal(log_dir: Path):
    """Require assertion proofs and witnesses from all three fresh logs."""
    return {name: _check_log(name, (log_dir / f"{name}.log").read_text(encoding="utf-8"))
            for name in HARNESSES}
