"""Repair sampled inputs and split measured loads on the CMOS5L emulator.

The plugin directory supplies a pre-fill database. The matching post-fill
run supplies OpenSTA violations. Only replay physical pin edits on their
measured routes. See the Day 10–12 and Day 18 physical build notes.
"""
import argparse
import json
from pathlib import Path
import re
from statistics import median
import subprocess

if __package__:
    from .collect_routed import digest, timing, unique
    from .compare_electrical import CORNERS, electrical, summarize
    from .replay_input_eco import CELL, TOP, LIBS, routing_header, verified
else:
    from collect_routed import digest, timing, unique
    from compare_electrical import CORNERS, electrical, summarize
    from replay_input_eco import CELL, TOP, LIBS, routing_header, verified


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tools/electrical_targets.json"
MAILBOX_MANIFEST = ROOT / "tools/mailbox_electrical_targets.json"
SNAPSHOT_MANIFEST = ROOT / "tools/snapshot_electrical_targets.json"
MONITOR_MANIFEST = ROOT / "tools/monitor_electrical_targets.json"
PITCH = 480  # nm
PORTS = ("ui_in[2]", "ui_in[1]", *(f"uio_in[{i}]" for i in range(8)), "ui_in[0]")


def signal_nets(design):
    """Return routed signal and clock terminals, including diodes and top pins."""
    return {name: re.findall(r"\( (\S+) (\S+) \)", body) for name, body in re.findall(
        r"^    - (\S+) ((?:\( \S+ \S+ \)\s+)+)\+ USE (?:SIGNAL|CLOCK)\b", design, re.M)}


def clock_nets(design):
    return set(re.findall(r"^    - (\S+) (?:\( \S+ \S+ \)\s+)+\+ USE CLOCK\b", design, re.M))


def failed_nets(nets, run, manifest):
    # Check the reported totals against the metrics before using the pin names.
    summary = summarize(run)
    if summary["design"] != TOP or summary["clock_ns"] != 50:
        raise ValueError("Expected the 50 ns emulator")
    sta = unique(run, "[0-9]*-openroad-stapostpnr")
    lookup = {f"{i}/{pin}": name for name, terms in nets.items() for i, pin in terms}
    evidence = manifest["checks_sha256"]
    failed = set()
    for corner in CORNERS:
        checks = verified(sta / corner / "checks.rpt", evidence[corner]).decode()
        body = checks.split("report_check_types -max_slew -max_cap -max_fanout -violators")[1]
        for row in body.split("report_parasitic_annotation")[0].splitlines():
            if "(VIOLATED)" in row:
                failed.add(lookup[row.split()[0]])
    return failed


def groups(loads, position):
    """Bisect along the longest axis until each local driver has at most eight loads."""
    if len(loads) <= 8:
        yield loads
        return
    spans = [max(axis) - min(axis) for axis in zip(*map(position, loads))]
    axis = spans.index(max(spans))
    ordered = sorted(loads, key=lambda term: position(term)[axis])
    middle = len(loads) // 2
    yield from groups(ordered[:middle], position)
    yield from groups(ordered[middle:], position)


class Sites:
    """Reserve whole CMOS5L sites in existing rows, including the SRAM cutouts."""

    def __init__(self, design, lef):
        self.width = {name: round(float(w) * 1000) for name, w in
                      re.findall(r"MACRO (sg13cmos5l_\S+)\s.*?SIZE ([\d.]+) BY", lef, re.S)}
        self.rows = {int(y): (orient, 2880 + int(count) * PITCH) for y, orient, count in
                     re.findall(r"^ROW ROW_\S+ CoreSite 2880 (\d+) (\S+) DO (\d+)", design, re.M)}
        self.busy = {y: set() for y in self.rows}
        self.coords = {}
        self.masters = {}
        for name, master, x, y in re.findall(
                r"    - (\S+) (sg13cmos5l_\S+) [^\n]*?\+ (?:PLACED|FIXED) \( (\d+) (\d+) \)", design):
            x, y = int(x), int(y)
            self.busy[y].update(range(x, x + self.width[master], PITCH))
            self.coords[name] = (x // 1000, y // 1000)
            self.masters[name] = master

    def reserve(self, cell, x_um, y_um):
        x = round(x_um * 1000 / PITCH) * PITCH
        y = int(y_um * 1000)
        width = self.width["sg13cmos5l_" + cell]
        for span in (15000, 40000, 100000, 300000):
            left = max(2880, x - span // PITCH * PITCH)
            options = ((abs(a - x) + abs(b - y), a, b, orient)
                       for b, (orient, end) in self.rows.items() if abs(b - y) < span
                       for a in range(left, min(end - width + 1, x + span), PITCH)
                       if self.busy[b].isdisjoint(range(a, a + width, PITCH)))
            best = min(options, default=None)
            if best:
                _, a, b, orient = best
                self.busy[b].update(range(a, a + width, PITCH))
                return a, b, {"N": "R0", "FS": "MX"}[orient]
        raise ValueError(f"No legal space near {x}, {y}")


def plan(nets, failed, sites, sram_lef):
    def position(term):
        instance, pin = term
        if not instance.endswith(".sram"):
            return sites.coords[instance]
        # Bank 0 faces north (FS), bank 1 faces south (N).
        port = sram_lef.split(f"PIN {pin}\n")[1].split(f"END {pin}")[0]
        x, y = map(float, re.search(r"RECT (\S+) (\S+)", port).groups())
        return 1304.64 + x, 514.08 + y if "bank1" in instance else 195.12 - y

    edits = []
    for name in sorted(failed):
        terms = nets[name]
        driver, = [term for term in terms if term[1] in ("Q", "X", "Y", "Q_N")
                   or term[1].startswith("A_DOUT[")]
        x, y = position(driver)
        if name.startswith("clknet_"):
            # All four trunks need the same extra level. Split the 16 clock
            # buffers on each trunk into two local groups of eight.
            trunks = {f"clknet_2_{i}_0_clk_regs" for i in range(4)}
            if (name not in trunks or not trunks.issubset(failed) or len(terms) != 17
                    or any(t != driver and (not t[0].startswith("clkbuf_6_") or t[1] != "A")
                           for t in terms)):
                raise ValueError(f"Unexpected clock tree on {name}")
        for group in groups([t for t in terms if t != driver], position):
            a, b = map(median, zip(*map(position, group)))
            # Bias the repeater toward the SRAM's more restrictive input slew.
            if any(i.endswith(".sram") for i, pin in group):
                target = 0.32 * x + 0.68 * a, 0.32 * y + 0.68 * b
            else:
                target = 0.60 * x + 0.40 * a, 0.60 * y + 0.40 * b
            edits.append((group, "buf_4", *sites.reserve("buf_4", *target)))

    # Base hold protection on the live input connections, independently
    # of which (if any) internal electrical targets match this placement.
    for port in PORTS:
        terms = nets.get(port, [])
        loads = [term for term in terms if term[0] != "PIN"]
        if len(terms) != 2 or ("PIN", port) not in terms or len(loads) != 1:
            raise ValueError(f"Expected a single load on {port}")
        load, = loads
        if load[1] != "A" or sites.masters.get(load[0]) != CELL:
            raise ValueError(f"Unexpected input load on {port}")
        edits.append(([load], "dlygate4sd3_1", *sites.reserve("dlygate4sd3_1", *position(load))))
    return edits


VIEWS = {"def": "def", "odb": "odb", "nl.v": "v", "pnl.v": "pnl.v"}


def select_manifest(step, base="routed", warn=None):
    """Require all four views to match a single pre-fill checkpoint."""
    candidates = [json.loads(p.read_bytes()) for p in
                  (MANIFEST, MAILBOX_MANIFEST, SNAPSHOT_MANIFEST, MONITOR_MANIFEST)]
    for ext, routed_ext in VIEWS.items():
        filename = base + "." + (routed_ext if base == "routed" else ext)
        checksum = digest(step / filename)
        candidates = [m for m in candidates if m["input_sha256"][ext] == checksum]
        if not candidates:
            reason = f"Unrecognized {filename} after the initial hold repair."
            if warn is None:
                raise ValueError(reason)
            warn(reason + " Skipping fixed load edits. The build will stop after "
                 "post-fill STA so the new reports can guide a fresh repair.")
            return None
    manifest, = candidates
    return manifest


def refinement(first, spec):
    """Only use the measured follow-up sites and antenna list on their original route."""
    expected = spec["first_sha256"]
    design, odb, report = (verified(first / name, expected[name])
                           for name in ("routed.def", "routed.odb", "ant.rpt"))
    edits = [([tuple(t) for t in group], cell, x, y, orient)
             for group, cell, x, y, orient in spec["buffers"]]
    return design.decode(), odb, report.decode(), edits


def prepare(step, run, pdk, out, sram_only, first=None, *, manifest=None):
    """An unrecognized placement may receive input delays only, never fixed edits."""
    base = TOP if run else "routed"
    if manifest is None:
        if first or run or sram_only:
            raise ValueError("Only a fresh input-delay pass can run without a manifest")
        design = (step / "routed.def").read_text()
        odb = (step / "routed.odb").read_bytes()
    else:
        checkpoint = manifest["input_sha256"]
        design = verified(step / (base + ".def"), checkpoint["def"]).decode()
        odb = verified(step / (base + ".odb"), checkpoint["odb"])
    libs = pdk / "libs.ref"
    std_lef = verified(libs / "sg13cmos5l_stdcell/lef/sg13cmos5l_stdcell.lef",
                       "c47c436758ae87288324aa1f5a84fcc8faf813bf19df1a400b32258fff4e1219")
    sram_lef = verified(libs / "sg13cmos5l_sram/lef/RM_IHPSG13_1P_512x32_c2_bm_bist.lef",
                        "6e483caff960deaeb97e69a205bbb811b94b4aba15d27d48658e9d5248733cfd")
    sdc = verified(ROOT / "src/mpe.sdc", "a65ce47896576b5cca8626fd6d1caaffaf9a17a3d98932b2d3b01310fb15cf54")
    models = {Path(k).name: verified(libs / k, v) for k, v in LIBS.items()}
    diodes = []
    start = 0
    if first:
        start = len(json.loads((first / "targets.json").read_bytes()))
        design, odb, report, edits = refinement(first, manifest["refinement"])
        sites = Sites(design, std_lef.decode())
        for section in report.split("Pin:")[1:]:
            if "(VIOLATED)" in section:
                inst, pin = section.split()[0].split("/")
                diodes.append((inst, pin, *sites.reserve("antennanp", *sites.coords[inst])))
        nets = signal_nets(design)
        lookup = {term: net for net, terms in nets.items() for term in terms}
        changed = {lookup[g[0]] for g, *_ in edits} | {lookup[i, t] for i, t, *_ in diodes}
    else:
        nets = signal_nets(design)
        failed = set(manifest["nets"]) if manifest is not None else set()
        if run and failed != failed_nets(nets, run, manifest):
            raise ValueError("Pinned net list differs from the extracted reports")
        if sram_only:
            failed = {n for n in failed if any(i.endswith(".sram") for i, pin in nets[n])}
        edits = plan(nets, failed, Sites(design, std_lef.decode()), sram_lef.decode())
        changed = failed.union(PORTS)
    out.mkdir(parents=True, exist_ok=False)
    for name, data in {"original.odb": odb, "mpe.sdc": sdc, **models}.items():
        (out / name).write_bytes(data)
    (out / "targets.json").write_text(json.dumps(edits) + "\n", encoding="utf-8", newline="\n")

    if diodes:
        (out / "diodes.json").write_text(json.dumps(diodes) + "\n", encoding="utf-8", newline="\n")
    header = routing_header(models)
    script = header.replace("DATABASE", "original.odb") + """
set block [ord::get_db_block]
proc load_pin {i t} {
    global block
    return [[$block findInst $i] findITerm $t]
}
proc edit {num cell x y ori loads} {
    global block
    set inst [odb::dbInst_create $block [[ord::get_db] findMaster sg13cmos5l_$cell] d10buf$num]
    set out [odb::dbNet_create $block d10net$num]
    set in [[load_pin {*}[lrange $loads 0 1]] getNet]
    if {[$in getSigType] eq "CLOCK"} { $out setSigType CLOCK }
    foreach {i t} $loads {
        set pin [load_pin $i $t]
        if {[$pin getNet] ne $in} {error "Unexpected connection"}
        $pin disconnect
        $pin connect $out
    }
    [$inst findITerm A] connect $in
    [$inst findITerm X] connect $out
    $inst setOrient $ori
    $inst setLocation $x $y
    $inst setPlacementStatus PLACED
    foreach {pin net} {VDD VPWR VSS VGND} {
        set term [$inst findITerm $pin]
        $term connect [$block findNet $net]
        $term setSpecial
    }
}
"""
    if diodes:
        script += """
proc protect {num i t x y ori} {
    global block
    set inst [odb::dbInst_create $block [[ord::get_db] findMaster sg13cmos5l_antennanp] d10diode$num]
    [$inst findITerm A] connect [[load_pin $i $t] getNet]
    $inst setOrient $ori
    $inst setLocation $x $y
    $inst setPlacementStatus PLACED
    foreach {pin net} {VDD VPWR VSS VGND} {
        set term [$inst findITerm $pin]
        $term connect [$block findNet $net]
        $term setSpecial
    }
}
"""
    # Destroy one wire per original net, including those split more than once.
    pins = (next(term for term in reversed(nets[name]) if term[0] != "PIN") for name in changed)
    for i, t in sorted(pins):
        script += f"odb::dbWire_destroy [[[load_pin {{{i}}} {{{t}}}] getNet] getWire]\n"
    script += "global_route -start_incremental\n"
    for index, (group, cell, x, y, orient) in enumerate(edits, start):
        loads = " ".join(f"{i} {t}" for i, t in group)
        script += f"edit {index} {cell} {x} {y} {orient} {{{loads}}}\n"
    for index, (inst, pin, x, y, orient) in enumerate(diodes):
        script += f"protect {index} {inst} {pin} {x} {y} {orient}\n"
    script += """
check_placement -verbose
global_route -end_incremental -verbose -congestion_iterations 20
write_db eco.odb
write_def eco.def
"""
    drt = header.replace("DATABASE", "eco.odb") + """detailed_route -droute_end_iter 10 -or_seed 42 -verbose 1 -output_drc eco.drc -output_maze eco_maze.log
write_db routed.odb
write_def routed.def
write_verilog routed.v
check_antennas -report_file ant.rpt
write_verilog -include_pwr_gnd routed.pnl.v
"""
    (out / "eco.tcl").write_text(script, encoding="utf-8", newline="\n")
    (out / "drt.tcl").write_text(drt, encoding="utf-8", newline="\n")


def verify_signals(original, routed, edits, start=0, diodes=()):
    """Check every signal terminal against the intended one-stage insertions."""
    expected = signal_nets(original)
    clocks = clock_nets(original)
    pin_net = {term: name for name, terms in expected.items() for term in terms}
    for index, (group, cell, x, y, orientation) in enumerate(edits, start):
        inst = f"d10buf{index}"
        orient = {"R0": "N", "MX": "FS"}[orientation]
        row = f"- {inst} sg13cmos5l_{cell} + PLACED ( {x} {y} ) {orient} ;"
        if row not in routed or cell not in {"buf_4", "dlygate4sd3_1"}:
            raise ValueError(f"Missing or misplaced {inst}")
        terms = [tuple(t) for t in group]
        source, = {pin_net[t] for t in terms}
        for term in terms:
            expected[source].remove(term)
        expected[source].append((inst, "A"))
        expected[f"d10net{index}"] = [(inst, "X"), *terms]
        if source in clocks:
            clocks.add(f"d10net{index}")
        for term in terms:
            pin_net[term] = f"d10net{index}"
    for index, (inst, pin, x, y, orientation) in enumerate(diodes):
        diode = f"d10diode{index}"
        orient = {"R0": "N", "MX": "FS"}[orientation]
        if f"- {diode} sg13cmos5l_antennanp + PLACED ( {x} {y} ) {orient} ;" not in routed:
            raise ValueError(f"Missing or misplaced {diode}")
        expected[pin_net[inst, pin]].append((diode, "A"))
    actual = signal_nets(routed)
    if clock_nets(routed) != clocks:
        raise ValueError("Clock net classification changed during repair")
    if expected.keys() != actual.keys():
        raise ValueError("Unexpected change in the set of signal nets")
    for name in expected:
        if sorted(expected[name]) != sorted(actual[name]):
            raise ValueError(f"Unexpected signal connections on {name}")


def route_metrics(log, drc):
    if "[INFO DRT-0198] Complete detail routing." not in log:
        raise ValueError("Unfinished detailed routing")
    errors = re.findall(r"DRT-0199\]\s+Number of violations = (\d+)", log)
    if not errors or int(errors[-1]) or drc.strip():
        raise ValueError("Unresolved routing violations")
    for kind in ("net", "pin"):
        if re.findall(rf"Found (\d+) {kind} violations\.", log) != ["0"]:
            raise ValueError("Missing or unsuccessful antenna check")
    return {"route__drc_errors": 0,
            "route__wirelength": int(re.findall(r"Total wire length = (\d+) um", log)[-1]),
            "route__vias": int(re.findall(r"Total number of vias = (\d+)", log)[-1])}


def validate(original, out, first=None, *, manifest=None):
    metrics = route_metrics((out / "drt.log").read_text(), (out / "eco.drc").read_text())
    edits = json.loads((out / "targets.json").read_bytes())
    if first:
        previous = json.loads((first / "targets.json").read_bytes())
        intermediate = (first / "routed.def").read_text()
        verify_signals(original, intermediate, previous)
        protection = out / "diodes.json"
        diodes = json.loads(protection.read_bytes()) if protection.exists() else []
        verify_signals(intermediate, (out / "routed.def").read_text(), edits, len(previous), diodes)
    else:
        verify_signals(original, (out / "routed.def").read_text(), edits)
    if manifest is not None:
        for ext in VIEWS.values():
            if digest(out / f"routed.{ext}") != manifest["output_sha256"][ext]:
                raise ValueError(f"Unexpected final {ext} view after electrical repair")
    return metrics


def finish(step, out, metrics):
    """Hand a checked route to the downstream fill, extraction and LVS stages."""
    state = json.loads((step / "state_out.json").read_bytes())
    state["metrics"].update(metrics)
    for key, ext in (("nl", "v"), ("pnl", "pnl.v"), ("odb", "odb"), ("def", "def")):
        path = out / f"routed.{ext}"
        if not path.stat().st_size:
            raise ValueError(f"Empty {path}")
        state[key] = str(path.resolve())
    with (out / "state.json").open("x", encoding="utf-8") as stream:
        json.dump(state, stream)


def route(directory):
    for name in ("eco", "drt"):
        with (directory / f"{name}.log").open("w") as log:
            subprocess.run(["openroad", "-no_splash", "-threads", "4", "-exit", f"{name}.tcl"],
                           stdout=log, stderr=subprocess.STDOUT, cwd=directory, check=True)


def replay(step, run, pdk, out, manifest, sram_only=False):
    first = None
    if manifest is not None and "refinement" in manifest and not sram_only:
        first = out.with_name(out.name + "-first")
        prepare(step, run, pdk, first, False, manifest=manifest)
        route(first)
    prepare(step, run, pdk, out, sram_only, first, manifest=manifest)
    route(out)
    base = TOP if run else "routed"
    return validate((step / (base + ".def")).read_text(), out, first,
                    manifest=None if sram_only else manifest)


def repair_for_build(step, pdk, out, warn):
    """Protect the sampled pins even when no placement-specific load plan applies."""
    manifest = select_manifest(step, warn=warn)
    metrics = replay(step, None, pdk, out, manifest)
    metrics["project__electrical_repair__applied"] = int(manifest is not None)
    metrics["project__sampled_input_delays__applied"] = 1
    return metrics


def replay_checkpoint(step, run, pdk, out, sram_only=False):
    """Recover either an older bare checkpoint or the build's input-only fallback."""
    metrics = json.loads((step / "state_out.json").read_bytes())["metrics"]
    if (metrics.get("project__electrical_repair__applied") == 0
            and metrics.get("project__sampled_input_delays__applied") == 1):
        # The fallback already added the eleven sampled input delays. Use the
        # preceding four views to avoid inserting those cells a second time.
        initial = step / "incremental"
        manifest = select_manifest(initial)
        nets = signal_nets((initial / "routed.def").read_text())
        if failed_nets(nets, run, manifest) != set(manifest["nets"]):
            raise ValueError("Pinned net list differs from the extracted reports")
        result = replay(initial, None, pdk, out, manifest, sram_only)
    else:
        result = replay(step, run, pdk, out, select_manifest(step, TOP), sram_only)
    # Only the full replay has checked the final views against the pinned plan.
    result["project__electrical_repair__applied"] = int(not sram_only)
    result["project__sampled_input_delays__applied"] = 1
    return result


def check_electrical_repair(run, metrics):
    """Require a verified repair and clean post-fill reports before stream-out.

    The live placement can always be measured. A layout without a verified
    load plan cannot silently advance on the strength of input delays alone.
    """
    flags = ("project__sampled_input_delays__applied", "project__electrical_repair__applied")
    for flag in flags:
        if metrics.get(flag) != 1:
            raise ValueError(f"Missing or skipped {flag}. Review the post-fill STA reports "
                             "and update the measured repair for this layout.")

    repair = unique(run, "[0-9]*-project-inputholdrepair")
    initial = repair / "incremental"
    manifest = select_manifest(initial)
    route = unique(run, "[0-9]*-openroad-detailedrouting")
    if digest(initial / "original.odb") != digest(route / f"{TOP}.odb"):
        raise ValueError("Electrical repair belongs to a different detailed route")
    for ext, name in VIEWS.items():
        if digest(repair / f"{TOP}.{ext}") != manifest["output_sha256"][name]:
            raise ValueError(f"Repaired {ext} view differs from the measured layout")

    sta = unique(run, "[0-9]*-openroad-stapostpnr")
    config = json.loads((sta / "config.json").read_bytes())
    inputs = json.loads((sta / "state_in.json").read_bytes())
    if (config["DESIGN_NAME"] != TOP or config["PDK"] != "ihp-sg13cmos5l"
            or config["CLOCK_PERIOD"] != 50 or sorted(config["STA_CORNERS"]) != sorted(CORNERS)
            or set(inputs["spef"]) != {"nom_*"}):
        raise ValueError("Expected the 50 ns CMOS5L emulator with nominal RC at three corners")
    repaired = json.loads((repair / "state_out.json").read_bytes())["metrics"]
    if repaired["route__drc_errors"] != 0:
        raise ValueError("Unresolved routing violations after electrical repair")
    for key in (*flags, "route__drc_errors", "route__wirelength", "route__vias"):
        if repaired[key] != inputs["metrics"][key] or repaired[key] != metrics[key]:
            raise ValueError(f"Post-fill STA and repaired route disagree on {key}")

    # The live flow metrics can retain earlier estimates. Cross-check them
    # against the extracted reports, including fanout which has no stock step.
    for corner in CORNERS:
        folder = sta / corner
        data = timing(folder, metrics)
        limits = electrical((folder / "checks.rpt").read_text(encoding="utf-8"), data)
        for kind in ("setup", "hold"):
            if data[kind]["violations"] or data[kind]["worst_slack_ns"] < 0:
                raise ValueError(f"Post-fill {kind} violation at {corner}")
        for kind, result in limits.items():
            if result["violations"]:
                raise ValueError(f"Post-fill {kind} violation at {corner}")
        if data["check_setup_diagnostics"] or data["unannotated_net_filtered_count"]:
            raise ValueError(f"Incomplete constraints or parasitic annotation at {corner}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", type=Path, help="Pre-fill project-inputholdrepair step")
    parser.add_argument("run", type=Path, help="Matching post-fill run")
    parser.add_argument("pdk", type=Path, help="Path to ihp-sg13cmos5l")
    parser.add_argument("out", type=Path, help="Fresh working directory")
    parser.add_argument("--sram-only", action="store_true", help="Limit electrical repairs to SRAM nets")
    args = parser.parse_args()
    metrics = replay_checkpoint(args.step, args.run, args.pdk, args.out, args.sram_only)
    finish(args.step, args.out, metrics)
