"""Check zero and maximum wait deadlines on the production core with Icarus."""
import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
OPERATIONS = ("WAIT_LOW", "WAIT_HIGH", "SEND", "RECV")
SCENARIOS = ("absent", "one_before", "on_deadline", "one_after", "stop_and_ready")
FIRST = 0xffff0001


def check_output(log):
    """Require the full matrix once, including the expected timestamp and saved cause."""
    observed = {}
    for line in log.splitlines():
        if not line.startswith("PASS "):
            continue
        _, op, limit, case, timestamp, result, cause = line.split()
        key = int(op), int(limit), int(case)
        if key in observed:
            raise ValueError(f"Duplicate wait case {key}")
        observed[key] = int(timestamp, 16), int(result), int(cause)

    passed = []
    for op, name in enumerate(OPERATIONS):
        for limit in (0, 65535):
            for case, scenario in enumerate(SCENARIOS):
                if limit == 0 and scenario in ("one_before", "stop_and_ready"):
                    continue
                key = op, limit, case
                tick = (FIRST + limit - (scenario == "one_before")) & 0xffffffff
                if scenario in ("absent", "one_after"):
                    result, cause = 2, (1, 1, 8, 9)[op]
                else:
                    result, cause = int(scenario != "stop_and_ready"), 0
                actual = observed.pop(key, None)
                if actual != (tick, result, cause):
                    raise ValueError(f"Unexpected or absent result for {name} {limit} {scenario}: {actual}")
                passed.append({"op": name, "timeout": limit, "case": scenario,
                               "decision_tick": tick, "outcome": ("STOP", "EVENT", "TIMEOUT")[result],
                               "snapshot_cause": cause})
    if observed:
        raise ValueError(f"Unexpected wait cases: {sorted(observed)}")
    return {
        "scope": "mpe_core RTL, synchronous instruction responder, scripted GPIO and FIFO inputs",
        "clock_hz": 20_000_000, "first_exec_tick": FIRST, "case_count": len(passed),
        "max_timeout_cases": sum(row["timeout"] == 65535 for row in passed),
        "immediate_cases": sum(row["timeout"] == 0 for row in passed),
        "passed": passed,
    }


def run():
    with TemporaryDirectory(prefix="mpe-wait-") as directory:
        image = Path(directory) / "wait.vvp"
        subprocess.run(["iverilog", "-g2012", "-Wall", "-s", "tb_wait_bounds", "-o", image,
                        ROOT / "src/mpe_core.v", ROOT / "test/core/tb_wait_bounds.v"],
                       check=True, timeout=60)
        proc = subprocess.run(["vvp", "-n", image], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, timeout=180)
        if proc.returncode:
            raise RuntimeError(proc.stdout)
        return check_output(proc.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "reports/local/day26/wait_bounds.json")
    path = parser.parse_args().output
    report = run()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"{report['case_count']} wait boundary cases passed. Wrote {path}")


if __name__ == "__main__":
    main()
