"""Require a fresh RTL or gate build and one named passing cocotb capture."""
import json
import re


def pin_capture(log, label, test, *, gates=False):
    builds = [line for line in log.splitlines() if "iverilog -o " in line]
    if (len(builds) != 1 or ("-DGL_TEST" in builds[0]) != gates
            or ("gate_level_netlist.v" in builds[0]) != gates
            or ("src/mpe_system.v" in builds[0]) == gates):
        raise ValueError("Expected a fresh " + ("gate" if gates else "RTL") + " build")
    summaries = re.findall(r"TESTS=(\d+)\s+PASS=(\d+)\s+FAIL=(\d+)\s+SKIP=(\d+)", log)
    rows = [line.split(label + " ", 1)[1] for line in log.splitlines() if label + " " in line]
    if (len(rows) != 1 or summaries != [("1", "1", "0", "0")]
            or log.count(test + " passed") != 1):
        raise ValueError(f"Missing, duplicated or failing pin test {test}")
    return json.loads(rows[0])
