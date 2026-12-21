"""Collect the Day 9 input-delay repair, extracted timing, IR, geometry and LVS evidence.

python3 tools/collect_day9.py reports/local/day8/src/runs/day9verified \
    --eco reports/local/day8/day9-timing/nine --output reports/day9_eco.json
"""
import argparse
from decimal import Decimal
import json
from pathlib import Path
import re

if __package__:
    from .collect_routed import digest, routing_passes, timing, unique, verified_bridges
else:
    from collect_routed import digest, routing_passes, timing, unique, verified_bridges


def read(path):
    return path.read_text(encoding="utf-8")


def load(path):
    return json.loads(path.read_bytes())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def match_overlaps(feedback, scale, report):
    """Compare the exact unions in microns. Magic may split boxes into overlapping fragments."""
    pairs = re.findall(r'^box (\d+) (\d+) (\d+) (\d+)\nfeedback add "Illegal overlap '
                       r'between obsm4 and metal4 \(types do not connect\)" medium$', feedback, re.M)
    coords = re.findall(r'bbox = \(([\d.]+), ([\d.]+)\) - \(([\d.]+), ([\d.]+)\) on Layer Metal4', report)
    require(len(feedback.splitlines()) == 2 * len(pairs) and pairs, "Unexpected Magic feedback")
    require(len(coords) == report.count("violation type:") > 0, "Unexpected PSM violations")
    magic = [tuple(Decimal(v) * scale for v in box) for box in pairs]
    psm = [tuple(map(Decimal, box)) for box in coords]
    # Partition each PSM rectangle at every fragment boundary. Every subrectangle
    # must be covered. Mere containment or a bounding-box match can hide holes.
    remaining = list(magic)
    for x, y, right, top in psm:
        parts = [b for b in remaining if x <= b[0] < b[2] <= right and y <= b[1] < b[3] <= top]
        remaining = [b for b in remaining if b not in parts]
        xs = sorted({x, right}.union(*(b[::2] for b in parts)))
        ys = sorted({y, top}.union(*(b[1::2] for b in parts)))
        for l, r in zip(xs, xs[1:]):
            for bot, t in zip(ys, ys[1:]):
                require(any(a <= l and c >= r and b <= bot and d >= t for a, b, c, d in parts),
                        "Magic does not cover the full PSM box")
    require(not remaining, "Extra Magic overlap outside PSM boxes")
    return {"cif_scale_um": float(scale), "obsm4_metal4_fragments": len(magic),
            "matched_vpwr_boxes": len(psm), "symmetric_difference_um2": 0}


def routing(eco):
    log = read(eco / "drt.log")
    require("[INFO DRT-0198] Complete detail routing." in log, "Incomplete ECO route")
    final = int(re.findall(r"DRT-0199\]\s+Number of violations = (\d+)", log)[-1])
    require(final or not read(eco / "eco.drc").strip(), "Router report disagrees with log")
    return {
        "input_delays": list(load(eco / "targets.json")),
        "passes": routing_passes(log, {"route__drc_errors": final}),
        "router_violations": final,
        "wire_length_um": int(re.findall(r"Total wire length = (\d+) um", log)[-1]),
        "vias": int(re.findall(r"Total number of vias = (\d+)", log)[-1]),
        "skipped_enclosure_warnings_DRT_0349": log.count("[WARNING DRT-0349]"),
    }


def check_def_update(before, after):
    # Marking VSS/VDD special removes duplicate regular NETS entries for these
    # supply pins. Require unchanged placement, special routing and signal nets.
    match = re.search(r"^NETS (\d+) ;\n    - VGND [^;]+USE GROUND ;\n    - VPWR [^;]+USE POWER ;\n",
                      before, re.M)
    require(match is not None, "Missing regular supply entries")
    for net, pin, use in (("VGND", "VSS", "GROUND"), ("VPWR", "VDD", "POWER")):
        pins = " ".join(f"( day9delay{i} {pin} )" for i in reversed(range(9)))
        require(f"- {net} ( PIN {net} ) {pins} + USE {use} ;" in " ".join(match[0].split()),
                f"Unexpected regular pins on {net}")
    normalized = before[:match.start()] + f"NETS {int(match[1])-2} ;\n" + before[match.end():]
    require(normalized == after, "Unexpected DEF change outside the two redundant supply entries")


def connected_rails(ir):
    metrics = load(ir / "or_metrics_out.json")
    report = read(ir / "irdrop.rpt")
    require(metrics["flow__errors__count"] == 0 and (ir / "state_out.json").exists(),
            "Incomplete IR analysis")
    drops = {}
    for net in ("VPWR", "VGND"):
        require(f"All shapes on net {net} are connected." in report, f"Missing {net} continuity")
        drops[net] = metrics[f"design_powergrid__drop__worst__net:{net}__corner:nom_typ_1p20V_25C"]
    return drops


def power(ir, design_def):
    geometry = verified_bridges(ir / "bridge-check", design_def)
    return {
        "original_vpwr_warnings": geometry["psm_boxes_explained"],
        "sram_geometry": geometry["instances"],
        "analysis_model": "SRAM LEF with verified obstruction openings for IR only. Routed DEF round-trip identical.",
        "analysis_lef_sha256": geometry["ir_only_lef_sha256"],
        "worst_drop_v_typical": connected_rails(ir),
    }


def check_overlaps(ir, magic, design_def, count):
    """Accept only the exact overlap set explained by this route's SRAM geometry."""
    require(count is not None and count >= 0, "Missing Magic overlap count")
    bridge = ir / "bridge-check"
    if not (bridge / "needs-geometry-check").exists():
        require(count == 0, "Magic overlaps without verified SRAM crossings")
        connected_rails(ir)
        return None
    analysis = power(ir, design_def)
    overlaps = match_overlaps(read(magic / "feedback.txt"), Decimal(read(magic / "cif_scale.txt").strip()),
                              read(bridge / "VPWR.rpt"))
    require(overlaps["obsm4_metal4_fragments"] == count, "Magic overlap count mismatch")
    require(overlaps["matched_vpwr_boxes"] == analysis["original_vpwr_warnings"], "PSM count mismatch")
    return overlaps


def corner_report(folder, metrics):
    result = timing(folder, metrics)
    sections = re.split(r"^max (slew|capacitance|fanout)$", read(folder / "checks.rpt"), flags=re.M)
    for name, body in zip(sections[1::2], sections[2::2]):
        rows = [line.split() for line in body.splitlines() if "(VIOLATED)" in line]
        key = "cap" if name == "capacitance" else name
        require(len(rows) == result[f"max_{key}_violations"], f"Mismatched {name} warning count")
        if rows:
            result[f"max_{key}_sram_pin_violations"] = sum(".sram/" in row[0] for row in rows)
            result[f"max_{key}_worst_pin"] = min(rows, key=lambda row: float(row[-2]))[0]
    return result


def collect(run, eco):
    def step(name):
        return unique(run, "[0-9]*-" + name)

    config = load(run / "resolved.json")
    fixed = eco.parents[1] / "day9"
    first = load(step("odb-removeroutingobstructions") / "state_in.json")
    for fmt, filename in (("nl", "routed.v"), ("pnl", "routed.pnl.v")):
        require(digest(fixed / Path(first[fmt]).name) == digest(eco / filename),
                "Pre-fill connectivity changed during SPECIALNETS update")
    check_def_update(read(eco / "routed.def"), read(fixed / Path(first["def"]).name))

    sta = step("openroad-stapostpnr")
    after = load(sta / "state_out.json")["metrics"]
    inputs = load(sta / "state_in.json")
    design_def = step("odb-cellfrequencytables") / Path(inputs["def"]).name
    extracted = step("openroad-rcx") / "nom" / Path(inputs["spef"]["nom_*"]).name
    netlist = step("openroad-fillinsertion") / Path(inputs["nl"]).name
    antenna = step("openroad-checkantennas-1") / "or_metrics_out.json"
    ir = step("project-sramirdropreport")
    bridge = ir / "bridge-check"
    magic = step("magic-spiceextraction")
    lvs = step("netgen-lvs")
    lvs_state = load(lvs / "state_out.json")
    overlaps = check_overlaps(ir, magic, design_def, lvs_state["metrics"]["magic__illegal_overlap__count"])
    analysis = power(ir, design_def)
    gds = step("klayout-streamout") / Path(lvs_state["gds"]).name
    files = [run / "resolved.json", design_def, netlist, extracted, sta / "state_out.json", antenna,
             bridge / "geometry.json", bridge / "VPWR.rpt", ir / "or_metrics_out.json", ir / "irdrop.rpt",
             magic / "feedback.txt", magic / "cif_scale.txt", lvs / "netgen-lvs.log", lvs / "state_out.json", gds]
    return {
        "scope": "Local CMOS5L repair after detailed routing. Original SRAM obstruction warnings retained.",
        "design": config["DESIGN_NAME"], "clock_ns": config["CLOCK_PERIOD"],
        "route": routing(eco),
        "final_antenna": {k: load(antenna)[f"antenna__violating__{k}"] for k in ("nets", "pins")},
        "extracted_timing": {c: corner_report(sta / c, after) for c in config["STA_CORNERS"]},
        "power": analysis,
        "explicit_voltage_sources": bool(config.get("VSRC_LOC_FILES")),
        "magic_overlap_check": overlaps,
        "netgen_lvs": {
            "errors": lvs_state["metrics"]["design__lvs_error__count"],
            "unique_match": "Circuits match uniquely." in read(lvs / "netgen-lvs.log"),
        },
        "limits": [
            "Max capacitance, slew and fanout warnings remain. Nominal RC only. Fast SRAM uses the -55 C proxy.",
            "Router checks and overlap comparison do not establish full GDS DRC or Tiny Tapeout precheck.",
            "Typical static drop uses the analysis-only LEF and default source locations. Dynamic margins remain unverified.",
        ],
        "run_sha256": {p.relative_to(run).as_posix(): digest(p) for p in files + sorted(sta.glob("nom_*/checks.rpt"))},
        "eco_sha256": {p.relative_to(eco.parents[1]).as_posix(): digest(p) for p in
                       [eco / "drt.log", eco / "targets.json", eco / "routed.def", eco / "routed.v", eco / "routed.pnl.v",
                        fixed / "fixed.odb", fixed / "fixed.def"]},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--eco", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = collect(args.run, args.eco)
    args.output.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n",
                           encoding="utf-8", newline="\n")
