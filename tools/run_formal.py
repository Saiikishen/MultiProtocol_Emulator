"""Run the five Yosys checks and require two deliberate RTL errors to be detected."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.check_formal import HARNESSES, check_counterexample, check_formal


# Change exactly one expression in a disposable source tree for each control.
CONTROLS = {
    "wait": ("remaining==16'd1 : immediate==0", "remaining==16'd2 : immediate==0",
             "Expire a pending wait one sample early"),
    "ownership": ("control_value[7:0] & peer_owner_mask",
                  "control_value[7:0] & peer_owner_mask & 8'hfe",
                  "Ignore lane 0 when checking peer ownership"),
}


def yosys(name, root, log):
    print(f"Running {log.name}", flush=True)
    return subprocess.run(["yosys", "-q", "-l", log, "-s", f"test/core/{name}_formal.ys"],
                          cwd=root, timeout=600).returncode


def negative_control(name, directory):
    before, after, fault = CONTROLS[name]
    log = directory / f"broken-{name}.log"
    with tempfile.TemporaryDirectory(prefix="mpe-proof-") as tmp:
        root = Path(tmp)
        for folder, pattern in (("src", "*.v"), ("test/core", f"{name}_formal.*")):
            (root / folder).mkdir(parents=True)
            for path in (ROOT / folder).glob(pattern):
                shutil.copyfile(path, root / folder / path.name)
        core = root / "src/mpe_core.v"
        source = core.read_text(encoding="utf-8")
        if source.count(before) != 1:
            raise ValueError(f"Review the {name} control against the current RTL")
        core.write_text(source.replace(before, after), encoding="utf-8")
        code = yosys(name, root, log)
    check_counterexample(name, log.read_text(encoding="utf-8"), code)
    return {"fault": fault, "assertion_counterexample": True, "yosys_exit": code}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="New directory for solver logs and summary")
    args = parser.parse_args()
    if args.output_dir:
        directory = args.output_dir.resolve()
        directory.mkdir(parents=True)
    else:
        parent = ROOT / "reports/local"
        parent.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(prefix="formal-", dir=parent))
    print(f"Formal logs: {directory}", flush=True)
    for name in HARNESSES:
        log = directory / f"{name}.log"
        if yosys(name, ROOT, log):
            raise RuntimeError(f"Yosys failed, inspect {log}")
    proofs = check_formal(directory)
    controls = {name: negative_control(name, directory) for name in CONTROLS}
    result = {"proofs": proofs, "negative_controls": controls}
    (directory / "summary.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"PASS: {len(proofs)} proofs with witnesses, {len(controls)} deliberate failures detected")


if __name__ == "__main__":
    main()
