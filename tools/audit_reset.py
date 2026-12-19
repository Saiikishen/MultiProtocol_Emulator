"""Audit reset fanout and hold repair in one Tiny Tapeout GDS_logs ZIP.

Run python3 tools/audit_reset.py path/to/GDS_logs.zip. Only the flattened
CMOS5L standard-cell netlists and pre-route reports are covered. A hold cell
is counted by its inserted instance name. Q-net names identify direct drivers,
which can be aliases of signals crossing RTL hierarchy.
"""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import zipfile


def topology(text):
    # Yosys and OpenROAD emit flat instances with named pin connections.
    cells, loads, flops, holds = {}, defaultdict(list), {}, {}
    cell_pattern = r"^\s*sg13cmos5l_(\w+)\s+([^\s(]+)\s*\((.*?)\);"
    for kind, name, body in re.findall(cell_pattern, text, re.M | re.S):
        pins = {p: v.strip().lstrip("\\") for p, v in re.findall(r"\.(\w+)\(([^)]*)\)", body)}
        cells[name] = kind, pins
        for pin, net in pins.items():
            if pin not in {"X", "Y", "Q", "Q_N"}:
                loads[net].append((name, pin))
        if "CLK" in pins and "Q" in pins:
            flops[pins["Q"]] = name
        if re.fullmatch(r"hold\d+", name):
            holds[name] = pins["A"]
    if len(cells) != len(re.findall(r"^\s*sg13cmos5l_", text, re.M)):
        raise ValueError("Unsupported cell syntax or duplicate instance")

    def trace(start):
        pending = [(start, 0)]
        seen, buffers, endpoints = set(), set(), []
        peak = 0
        while pending:
            net, depth = pending.pop()
            if net in seen:
                raise ValueError(f"Repeated reset net {net}")
            seen.add(net)
            peak = max(peak, len(loads[net]))
            for name, pin in loads[net]:
                kind, pins = cells[name]
                if kind.startswith(("buf_", "dlygate")) and pin == "A":
                    buffers.add(name)
                    pending.append((pins["X"], depth + 1))
                else:
                    endpoints.append((name, pin, depth))
        return peak, buffers, endpoints

    first_q = "system_i.reset_release[0]"
    if first_q not in flops:
        raise ValueError("Missing first reset-release flop")
    _, between, sinks = trace(first_q)
    if len(sinks) != 1 or sinks[0][1] != "D":
        raise ValueError("Expected one second-stage D pin on the synchronizer path")
    second_q = cells[sinks[0][0]][1]["Q"]
    peak, tree, leaves = trace(second_q)
    depths = [d for _, p, d in leaves if p in {"RESET_B", "SET_B"}]
    if not depths:
        raise ValueError("No asynchronous reset endpoints traced")
    groups = Counter(q.split("[")[0] for q in holds.values() if q in flops)
    return {
        "release_q": second_q,
        "direct_standard_cell_loads": len(loads[second_q]),
        "max_branch_fanout": peak,
        "distribution_buffers_and_delays": len(tree),
        "async_flop_pins": len(depths),
        "other_leaf_pins": len(leaves) - len(depths),
        "buffer_stages_to_async_pins": [min(depths), max(depths)],
        "hold_cells_total": len(holds),
        "hold_cells_between_release_flops": len(between.intersection(holds)),
        "hold_cells_in_distribution_tree": len(tree.intersection(holds)),
        "hold_cells_directly_driven_by_flops": sum(groups.values()),
        "top_five_direct_q_groups": dict(groups.most_common(5)),
    }


def audit(archive):
    def read_one(pattern):
        matches = [f for f in archive.namelist() if re.search(pattern + "$", f)]
        if len(matches) != 1:
            raise ValueError(f"Expected one {pattern} in GDS_logs, found {len(matches)}")
        return archive.read(matches[0]).decode()

    nl = r"tt_um_saiikishen_mpe\.nl\.v"
    resize = "-openroad-resizertimingpostcts/"
    log = read_one(resize + r"openroad-resizertimingpostcts\.log")
    post = topology(read_one(resize + nl))
    inserted = re.findall(r"Inserted (\d+) hold buffers", log)
    if inserted and int(inserted[-1]) != post["hold_cells_total"]:
        raise ValueError("Hold repair log and hold instance count disagree")

    # Mid-PnR state_out.json inherits earlier slow and fast metrics. Only use
    # the fresh OpenROAD measurements from each corresponding analysis step.
    timing = {}
    for stage, suffix in [("after_cts", "-1"), ("after_hold_repair", "-2")]:
        metrics = json.loads(read_one(f"-openroad-stamidpnr{suffix}/or_metrics_out.json"))
        timing[stage] = {
            key: value for key, value in metrics.items()
            if re.fullmatch(r"timing__(setup|hold)(__ws|_vio__count)__corner:.+", key)
        }
        if not timing[stage]:
            raise ValueError(f"No current STA metrics for {stage}")
    return {
        "scope": "Pre-route standard-cell reset topology and whole-design STA, slack in ns",
        "synthesis": topology(read_one("-yosys-synthesis/" + nl)),
        "after_hold_repair": post,
        "resizer_corners": sorted(set(re.findall(r"Reading timing library for the '([^']+)'", log))),
        "mid_pnr_sta": timing,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path, help="GDS_logs.zip from a single physical run")
    args = parser.parse_args()
    with args.logs.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
        source.seek(0)
        with zipfile.ZipFile(source) as archive:
            result = audit(archive)
    print(json.dumps({"archive_sha256": digest, **result}, indent=2, allow_nan=False))
