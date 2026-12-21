"""Collect extracted timing and routing evidence from a CMOS5L LibreLane Classic run.

Example from the repository root (no PDK or EDA tools needed):
python3 tools/collect_routed.py reports/local/day8/src/runs/day8gap \
    --baseline reports/day8_physical.json --output reports/day9_routed.json
"""

import argparse
import hashlib
import json
import math
from pathlib import Path
import re


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unique(run, pattern):
    files = list(run.glob(pattern))
    if len(files) != 1:
        raise ValueError(f"Expected one {pattern}, found {len(files)}")
    return files[0]


def routing_passes(log, metrics):
    # Each antenna repair starts a fresh router pass and reuses iteration keys.
    # The metrics JSON can retain higher iteration numbers from an older pass.
    passes = []
    for part in log.split("[INFO DRT-0194] Start detail routing.")[1:]:
        counts = [int(x) for x in re.findall(r"DRT-0199\]\s+Number of violations = (\d+)", part)]
        if not counts:
            raise ValueError("No violation counts for a detailed routing pass")
        row = {"router_violations": counts}
        for label, pattern in (
            ("antenna_nets", r"ANT-0002\] Found (\d+) net violations"),
            ("antenna_pins", r"ANT-0001\] Found (\d+) pin violations"),
            ("diodes_added", r"GRT-0015\] Inserted (\d+) diodes"),
        ):
            if match := re.search(pattern, part):
                row[label] = int(match[1])
        passes.append(row)
    if not passes or passes[-1]["router_violations"][-1] != metrics["route__drc_errors"]:
        raise ValueError("Final router count disagrees with the log")
    return passes


def timing(folder, metrics):
    corner = folder.name

    def metric(key):
        return metrics[f"{key}__corner:{corner}"]

    # Check the actual min/max reports for each corner. The state also holds
    # metrics inherited from earlier stages, including placement-only estimates.
    result = {}
    violations = (folder / "violator_list.rpt").read_text(encoding="utf-8")
    for kind, suffix in (("hold", "min"), ("setup", "max")):
        report = (folder / f"ws.{suffix}.rpt").read_text(encoding="utf-8")
        label, value = report.strip().splitlines()[-1].split(": ")
        ws = float(value)
        if (label != corner or not math.isfinite(ws)
                or not math.isclose(ws, metric(f"timing__{kind}__ws"), abs_tol=1e-6)):
            raise ValueError(f"Stale or mismatched {kind} slack for {corner}")
        paths = re.findall(rf"^\[{kind} ([^\]]+)\] (.+?) -> (.+?) : (\S+)$", violations, re.M)
        count = metric(f"timing__{kind}_vio__count")
        if len(paths) != count or (count and abs(min(float(p[3]) for p in paths) - ws) > 1e-6):
            raise ValueError(f"Incorrect {kind} violator list for {corner}")
        result[kind] = {
            "worst_slack_ns": round(ws, 6),
            "total_negative_slack_ns": round(metric(f"timing__{kind}__tns"), 6),
            "violations": count,
            "register_to_register_violations": metric(f"timing__{kind}_r2r_vio__count"),
            "register_to_register_worst_slack_ns": round(metric(f"timing__{kind}_r2r__ws"), 6),
            "paths": [
                {"class": group, "start": start, "end": end, "slack_ns": float(slack)}
                for group, start, end, slack in paths
            ],
        }

    checks = (folder / "checks.rpt").read_text(encoding="utf-8")
    # report_checks -unconstrained can print constrained paths. Keep all diagnostics
    # from the separate check_setup section, including unconstrained endpoints.
    check = re.search(r"^check_setup .*?-unconstrained_endpoints.*$", checks, re.M)
    if not check:
        raise ValueError(f"No unconstrained endpoint check in {corner}")
    result["check_setup_diagnostics"] = [
        line.strip() for line in checks[check.end():].splitlines() if line.strip("= \t")
    ]
    for name in ("cap", "slew", "fanout"):
        key = f"max_{name}_violation"
        count = metric(f"design__{key}__count")
        if f"max {name} violation count {count}" not in checks.splitlines():
            raise ValueError(f"Stale or mismatched {name} count in {corner}")
        result[key + "s"] = count
    for key in ("unannotated_net", "unannotated_net_filtered"):
        result[key + "_count"] = metric(f"timing__{key}__count")
    return result


def verified_bridges(bridge, design_def):
    """Bind the checked SRAM crossings to the current extraction and IR model."""
    geometry = json.loads((bridge / "geometry.json").read_bytes())
    inputs = geometry["input_sha256"]
    if (geometry["geometry_check"] != "pass"
            or inputs["def"] != digest(design_def)
            or inputs["def"] != digest(bridge / "original.def")
            or inputs["def"] != digest(bridge / "roundtrip.def")
            or inputs["vpwr_rpt"] != digest(bridge / "VPWR.rpt")
            or geometry["ir_only_lef_sha256"] != digest(bridge / "power.lef")):
        raise ValueError("SRAM bridge evidence differs from the routed design or IR model")
    return geometry


def ir_evidence(ir, design_def):
    """Distinguish the analysis-only SRAM model from a direct power check."""
    name = ir.name.split("-", 1)[1]
    if name not in ("openroad-irdropreport", "project-sramirdropreport"):
        raise ValueError(f"Unsupported IR step {ir.name}")
    files = [ir / f"{name}.log", ir / "or_metrics_out.json"]
    log = files[0].read_text(encoding="utf-8")
    power = json.loads(files[1].read_bytes())
    errors = re.findall(r"^\[ERROR (PSM-\d+)\] Check connectivity failed on (\S+)\.$", log, re.M)
    result = {
        "errors": power["flow__errors__count"],
        "short_warnings_PSM_0043": power.get("flow__warnings__count:PSM-0043", 0),
        "connectivity_failures": [{"code": code, "net": net} for code, net in errors],
        "state_out_present": (ir / "state_out.json").is_file(),
    }
    if not result["errors"] and not result["state_out_present"]:
        raise ValueError("Incomplete IR analysis")

    bridge = ir / "bridge-check"
    used_model = "bridge-check/power.odb" in log
    if used_model != (bridge / "needs-geometry-check").is_file():
        raise ValueError("SRAM power model and IR log disagree")
    if used_model:
        geometry = verified_bridges(bridge, design_def)
        result["sram_bridge_model"] = {
            "scope": "Temporary SRAM LEF for IR analysis only",
            "psm_boxes_explained": geometry["psm_boxes_explained"],
            "ir_only_lef_sha256": geometry["ir_only_lef_sha256"],
        }
        files.extend(bridge / f for f in ("geometry.json", "VPWR.rpt", "power.lef", "original.def", "roundtrip.def"))
    return result, files


def collect(run, baseline=None):
    def step(name):
        return unique(run, f"[0-9]*-{name}")

    drt = step("openroad-detailedrouting")
    ant = step("openroad-checkantennas-1")
    sta = step("openroad-stapostpnr")
    ir = step("*irdropreport")
    if not drt < ant < sta < ir:
        raise ValueError("Expected a dedicated post-route antenna check before STA and IR")

    config = json.loads((run / "resolved.json").read_bytes())
    route = json.loads((drt / "or_metrics_out.json").read_bytes())
    antenna = json.loads((ant / "or_metrics_out.json").read_bytes())
    sta_in = json.loads((sta / "state_in.json").read_bytes())
    metrics = json.loads((sta / "state_out.json").read_bytes())["metrics"]
    log = (drt / "openroad-detailedrouting.log").read_text(encoding="utf-8")

    # Bind timing to the actual parasitics and netlist used by post-route STA.
    spef = sta_in["spef"]
    if set(spef) != {"nom_*"}:
        raise ValueError("Expected the CMOS5L nominal RC extraction")
    artifacts = []
    for filename in [spef["nom_*"], sta_in["nl"], sta_in["pnl"], sta_in["def"]]:
        tail = filename.split("/" + run.name + "/")[-1]
        if tail == filename or Path(tail).is_absolute() or ".." in Path(tail).parts:
            raise ValueError(f"Unexpected STA input path {filename}")
        artifacts.append(run / tail)
    ir_analysis, ir_files = ir_evidence(ir, artifacts[-1])

    routing = {
        "runtime": (drt / "runtime.txt").read_text().strip(),
        "passes": routing_passes(log, route),
        "router_violations": route["route__drc_errors"],
        "wire_length_um": route["route__wirelength"], "vias": route["route__vias"],
        "skipped_enclosure_warnings_DRT_0349": route.get("flow__warnings__count:DRT-0349", 0),
    }
    # The original router's iteration history ends before the post-route edits.
    if list(run.glob("[0-9]*-project-inputholdrepair")):
        eco = step("project-inputholdrepair")
        state = eco / "state_out.json"
        final = json.loads(state.read_bytes())["metrics"]
        keys = ("route__drc_errors", "route__wirelength", "route__vias")
        if not drt < eco < ant or any(final[k] != sta_in["metrics"][k] for k in keys):
            raise ValueError("Input hold repair and STA route metrics disagree")
        artifacts.append(state)
        routing = {
            "pre_eco": routing, "final_step": eco.name,
            "router_violations": final["route__drc_errors"],
            "wire_length_um": final["route__wirelength"], "vias": final["route__vias"],
        }
    sources = {
        "design": config["DESIGN_NAME"], "clock_ns": config["CLOCK_PERIOD"],
        "pdk": config["PDK"], "librelane": config["meta"]["librelane_version"],
        "run": run.name, "spef_pattern": "nom_*",
    }
    if baseline:
        previous = json.loads(baseline.read_bytes())
        database = unique(step("openroad-resizertimingpostcts"), "*.odb")
        reference = previous["placements"][previous["selected"]]
        if digest(database) != reference["odb_sha256"] or reference["routing_adjustment"] != config["GRT_ADJUSTMENT"]:
            raise ValueError("Post-CTS placement or routing adjustment differs from baseline")
        artifacts.append(database)
        sources.update(baseline=baseline.name, baseline_sha256=digest(baseline),
                       pdk_revision=previous["pdk_revision"], image=previous["image"])

    files = artifacts + [
        run / "resolved.json", drt / "or_metrics_out.json", drt / "openroad-detailedrouting.log",
        ant / "or_metrics_out.json", sta / "state_in.json", sta / "state_out.json",
        *ir_files,
    ]
    corners = config["STA_CORNERS"]
    for corner in corners:
        files.extend(sta / corner / name for name in ("ws.min.rpt", "ws.max.rpt", "checks.rpt", "violator_list.rpt"))
    return {
        "scope": "Local routed design through IR analysis. No foundry DRC, LVS or shuttle acceptance claim.",
        "source": sources,
        "detailed_routing": {
            **routing,
            "antenna_nets_final": antenna["antenna__violating__nets"],
            "antenna_pins_final": antenna["antenna__violating__pins"],
            "disconnected_pins": metrics["design__disconnected_pin__count"],
            "critical_disconnected_pins": metrics["design__critical_disconnected_pin__count"],
        },
        "extracted_timing": {c: timing(sta / c, metrics) for c in corners},
        "ir_analysis": ir_analysis,
        "sha256": {p.relative_to(run).as_posix(): digest(p) for p in files},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--baseline", type=Path, help="Day 8 placement report for provenance checks")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = json.dumps(collect(args.run, args.baseline), indent=2, allow_nan=False)
    if args.output:
        args.output.write_text(report + "\n", encoding="utf-8", newline="\n")
    else:
        print(report)
