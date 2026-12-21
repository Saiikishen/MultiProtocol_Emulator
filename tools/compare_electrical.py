"""Compare two post-fill CMOS5L LibreLane runs using their extracted STA reports.

python3 tools/compare_electrical.py BASELINE_RUN CANDIDATE_RUN --output reports/day10_electrical.json
"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re

if __package__:
    from .collect_routed import digest, timing, unique
else:
    from collect_routed import digest, timing, unique


CORNERS = ("nom_fast_1p32V_m40C", "nom_typ_1p20V_25C", "nom_slow_1p08V_125C")
LIMITS = {"slew": "max_slew", "capacitance": "max_cap", "fanout": "max_fanout"}


def electrical(checks, counts):
    """OpenSTA omits zero-count sections and can leave fanout slack blank."""
    start = "report_check_types -max_slew -max_cap -max_fanout -violators"
    end = "report_parasitic_annotation -report_unannotated"
    if checks.count(start) != 1 or end not in checks.split(start)[1]:
        raise ValueError("Missing or ambiguous electrical report")
    body = checks.split(start)[1].split(end)[0]
    sections = re.split(r"^max (slew|capacitance|fanout)$", body, flags=re.M)
    rows = {key: [] for key in LIMITS.values()}
    for name, section in zip(sections[1::2], sections[2::2]):
        for line in section.splitlines():
            if "(VIOLATED)" not in line:
                continue
            pin, limit, actual, *tail = line.split()
            number = int if name == "fanout" else float
            limit, actual = number(limit), number(actual)
            if (not all(map(math.isfinite, (limit, actual))) or actual < limit
                    or tail[-1] != "(VIOLATED)"):
                raise ValueError(f"Invalid {name} row {line}")
            rows[LIMITS[name]].append({"pin": pin, "limit": limit, "actual": actual})

    result = {}
    for key, items in rows.items():
        if len(items) != counts[key + "_violations"]:
            raise ValueError(f"Mismatched {key} pin count")
        sram = Counter(item["pin"].split(".sram/")[1].split("[")[0]
                       for item in items if ".sram/" in item["pin"])
        result[key] = {
            "violations": len(items), "sram_pins": sum(sram.values()),
            "sram_pin_classes": dict(sorted(sram.items())),
            "worst": max(items, key=lambda item: item["actual"] - item["limit"], default=None),
        }
    if sum(map(len, rows.values())) != body.count("(VIOLATED)"):
        raise ValueError("Unrecognized electrical violations")
    return result


def summarize(run):
    config = json.loads((run / "resolved.json").read_bytes())
    if sorted(config["STA_CORNERS"]) != sorted(CORNERS):
        raise ValueError("Expected fast, typical and slow CMOS5L corners")
    sta = unique(run, "[0-9]*-openroad-stapostpnr")
    inputs = json.loads((sta / "state_in.json").read_bytes())
    metrics = json.loads((sta / "state_out.json").read_bytes())["metrics"]
    if set(inputs["spef"]) != {"nom_*"}:
        raise ValueError("Expected nominal RC extraction")
    netlist = unique(run, "[0-9]*-openroad-fillinsertion") / Path(inputs["nl"]).name
    spef = unique(run, "[0-9]*-openroad-rcx") / "nom" / Path(inputs["spef"]["nom_*"]).name
    corners = {}
    for corner in CORNERS:
        folder = sta / corner
        data = timing(folder, metrics)
        checks = (folder / "checks.rpt").read_text(encoding="utf-8")
        row = electrical(checks, data)
        for kind in ("setup", "hold"):
            row[kind] = {k: data[kind][k] for k in ("violations", "worst_slack_ns")}
        row["check_setup_diagnostics"] = data["check_setup_diagnostics"]
        row["unannotated_net_filtered_count"] = data["unannotated_net_filtered_count"]
        corners[corner] = row
    return {
        "design": config["DESIGN_NAME"], "clock_ns": config["CLOCK_PERIOD"], "pdk": config["PDK"],
        "run": run.name, "netlist_sha256": digest(netlist), "spef_sha256": digest(spef),
        "sta_state_sha256": digest(sta / "state_out.json"), "corners": corners,
    }


def compare(baseline, candidate):
    for field in ("design", "clock_ns", "pdk"):
        if baseline[field] != candidate[field]:
            raise ValueError(f"Mismatched {field}")
    changes = {}
    for corner in CORNERS:
        before, after = baseline["corners"][corner], candidate["corners"][corner]
        delta = {f"{key}_violations": after[key]["violations"] - before[key]["violations"]
                 for key in (*LIMITS.values(), "setup", "hold")}
        for kind in ("setup", "hold"):
            delta[f"{kind}_worst_slack_ns"] = round(
                after[kind]["worst_slack_ns"] - before[kind]["worst_slack_ns"], 6)
        changes[corner] = delta
    return {
        "scope": "Post-fill STA with nominal RC. Worst pin has the largest absolute excess over its limit.",
        "units": {"max_slew": "ns", "max_cap": "pF", "max_fanout": "loads"},
        "candidate_minus_baseline": changes, "baseline": baseline, "candidate": candidate,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = compare(summarize(args.baseline), summarize(args.candidate))
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n",
                           encoding="utf-8", newline="\n")
