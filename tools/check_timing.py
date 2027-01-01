"""Validate the live source budget. Optional --replay requires the pinned Day 18 route and OpenSTA."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import subprocess

if __package__:
    from .constraint_contract import ROOT, constraint_contract
    from .monitor_routed_timing import CORNERS, SRAM, TOP
else:
    from constraint_contract import ROOT, constraint_contract
    from monitor_routed_timing import CORNERS, SRAM, TOP


REFERENCE = ROOT / "reports/day18_gds_repair.json"


def bits(name, width, first=0):
    return {f"{name}[{i}]" for i in range(first, width)}


def coverage():
    """The significant end of each query and the complete set of expected pins."""
    outputs = bits("uo_out", 2) | bits("uio_out", 8) | bits("uio_oe", 8)
    groups = {
        "sampled": ("from", bits("ui_in", 3) | bits("uio_in", 8)),
        "release": ("from", {"ena", "rst_n"}),
        "gate_ena": ("to", outputs), "gate_rst_n": ("to", outputs),
        "cs_to_miso": ("to", {"uo_out[0]"}), "clocked_outputs": ("to", outputs),
    }
    for bank in range(2):
        prefix = f"system_i.engines.memory.bank{bank}.sram/A_"
        capture = (bits("ADDR", 9) | bits("DIN", 32) | bits("BM", 32, 16) | {"MEN", "WEN", "REN"})
        groups[f"capture{bank}"] = ("to", {prefix + pin for pin in capture})
        groups[f"read{bank}"] = ("from", bits(prefix + "DOUT", 32))
    return groups


def check_paths(lines):
    paths = defaultdict(list)
    for line in lines:
        _, delay, group, start, end, raw = line.split()
        slack = float(raw)
        if not math.isfinite(slack) or slack < 0:
            raise ValueError(f"Bad slack: {line}")
        if ((group.startswith("gate_") and start != group[5:])
                or (group == "cs_to_miso" and start != "ui_in[0]")
                or (group == "clocked_outputs" and "/" not in start)
                or (group == "sampled" and not end.endswith("/D"))
                or (group == "release" and not end.endswith("/RESET_B"))):
            raise ValueError(f"Wrong path class: {line}")
        paths[delay, group].append({"from": start, "to": end, "slack_ns": slack})
    result = {}
    for group, (side, expected) in coverage().items():
        result[group] = {"pins": len(expected)}
        for delay in ("max", "min"):
            group_paths = paths.pop((delay, group), [])
            if len(group_paths) != len(expected) or {p[side] for p in group_paths} != expected:
                raise ValueError(f"Incomplete or duplicate {group} {delay} coverage")
            result[group][delay] = min(group_paths, key=lambda p: (p["slack_ns"], p["from"], p["to"]))
    if paths:
        raise ValueError(f"Unexpected path classes: {list(paths)}")
    return result


def check_log(log, corner, reference):
    diagnostic = re.search(r"^\s*(?:(?:Warning|Error)\b.*|.*\(VIOLATED\).*)$", log, re.M)
    if diagnostic:
        raise ValueError(f"STA failure in {corner}: {diagnostic[0].strip()}")
    if not log.rstrip().endswith(f"DONE {corner}"):
        raise ValueError(f"Incomplete STA run for {corner}: {log[-500:]}")
    if not {"time 1ns", "capacitance 1pF"} <= {line.strip() for line in log.splitlines()}:
        raise ValueError(f"Unexpected STA units in {corner}")
    clock, = re.findall(r"^CLOCK clk (\S+) propagated$", log, re.M)
    if float(clock) != reference["period_ns"]:
        raise ValueError("Unexpected clock period")
    unused = bits("ui_in", 8, 3) | {f"clkload{i}/{'Y' if i in (18, 19, 20, 21, 22, 24) else 'X'}"
                                    for i in range(25)}
    missing, = re.findall(r"Found 30 unannotated drivers\.(.*?)Found 0 partially unannotated drivers\.", log, re.S)
    if len(missing.split()) != len(unused) or set(missing.split()) != unused:
        raise ValueError("Unexplained missing parasitics")
    top = {}
    for delay in ("max", "min"):
        slack, = re.findall(rf"^worst slack {delay}\s+(\S+)$", log, re.M)
        top[delay] = float(slack)
        saved = reference["slack_ns"][corner]["top"][delay]
        if top[delay] < 0 or not math.isclose(top[delay], saved, abs_tol=1e-5):
            raise ValueError(f"{corner} {delay} slack {slack} differs from {saved}")
    pulse, = re.findall(r"^(\S+)\s+\((high|low)\)\s+(\S+)\s+(\S+)\s+(\S+)\s+\(MET\)$", log, re.M)
    if not all(math.isfinite(float(value)) and float(value) >= 0 for value in pulse[2:]):
        raise ValueError("Bad minimum pulse width report")
    groups = check_paths(line for line in log.splitlines() if line.startswith("PATH "))
    return {"clock": "clk propagated", "unannotated_unused": len(unused), "top_slack_ns": top,
            "worst_pulse_width": dict(pin=pulse[0], phase=pulse[1], required_ns=float(pulse[2]),
                                      actual_ns=float(pulse[3]), slack_ns=float(pulse[4])),
            "paths": groups}


def verify(path, expected):
    if sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError(f"File differs from Day 18 evidence: {path}")


def replay(run, pdk, contract):
    saved = json.loads(REFERENCE.read_bytes())
    reference = saved["record_timing"]
    if contract["period_ns"] != reference["period_ns"]:
        raise ValueError("Clock period differs from the routed build")
    for name, digest in saved["source_files_sha256"].items():
        if not name.startswith(("tools/", "tests/", "reports/")):
            verify(ROOT / name, digest)
    fill, = run.glob("[0-9]*-openroad-fillinsertion")
    spef, = run.glob(f"[0-9]*-openroad-rcx/nom/{TOP}.nom.spef")
    netlist = fill / f"{TOP}.nl.v"
    for path in (netlist, spef, fill / f"{TOP}.sdc"):
        verify(path, reference["input_sha256"][path.name])
    results = {}
    libs = pdk / "libs.ref"
    for logic, io, sram in CORNERS:
        corner = "nom_" + logic
        files = dict(LOGIC=libs / f"sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_{logic}.lib",
                     IO=libs / f"sg13cmos5l_io/lib/sg13cmos5l_io_{io}.lib",
                     SRAM=libs / f"sg13cmos5l_sram/lib/{SRAM}_{sram}.lib")
        for path in files.values():
            verify(path, reference["input_sha256"][path.name])
        env = dict(os.environ, CORNER=corner, NETLIST=str(netlist), SPEF=str(spef),
                   CLOCK_PERIOD=str(contract["period_ns"]), OPENLANE_SDC_IDEAL_CLOCKS="0",
                   SDC=str(ROOT / contract["sdc_file"]), **{k: str(v) for k, v in files.items()})
        proc = subprocess.run(["sta", "-no_init", "-exit", ROOT / "tools/constraint_paths.tcl"],
                              env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if proc.returncode:
            raise RuntimeError(f"{corner}: {proc.stdout[-1000:]}")
        results[corner] = check_log(proc.stdout, corner, reference)
    return {
        "scope": "Day 18 post-fill netlist and nominal RC, live src/mpe.sdc, propagated clk.",
        "reference_sha256": sha256(REFERENCE.read_bytes()).hexdigest(),
        "opensta": subprocess.check_output(["sta", "-version"], text=True).strip(),
        "contract": contract, "corners": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", nargs=2, type=Path, metavar=("RUN", "PDK"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    contract = constraint_contract()
    result = replay(*args.replay, contract) if args.replay else contract
    data = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(exist_ok=True, parents=True)
        args.output.write_text(data, encoding="utf-8", newline="\n")
    else:
        print(data, end="")


if __name__ == "__main__":
    main()
