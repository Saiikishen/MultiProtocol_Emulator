"""Reproduce the Day 10 load-splitting experiment on the Day 9 CMOS5L route.

The Day 9 plugin directory supplies a pre-fill database. The matching
post-fill run supplies the actual OpenSTA electrical violations. Coordinates
and driver pin roles are specific to this checked placement. See Day10.md.
"""
import argparse
import json
from pathlib import Path
import re
from statistics import median
import subprocess

if __package__:
    from .collect_routed import digest, unique
    from .compare_electrical import CORNERS, summarize
    from .replay_input_eco import TOP, LIBS, routing_header, verified
else:
    from collect_routed import digest, unique
    from compare_electrical import CORNERS, summarize
    from replay_input_eco import TOP, LIBS, routing_header, verified


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tools/electrical_targets.json"
PITCH = 480  # nm
PORTS = ("ui_in[2]", "ui_in[1]", *(f"uio_in[{i}]" for i in range(8)), "ui_in[0]")


def signal_nets(design):
    """Return DEF signal net terminals, including antenna diodes and top pins."""
    return {name: re.findall(r"\( (\S+) (\S+) \)", body) for name, body in re.findall(
        r"^    - (\S+) ((?:\( \S+ \S+ \)\s+)+)\+ USE SIGNAL", design, re.M)}


def failed_nets(nets, run):
    # Check the reported totals against the metrics before using the pin names.
    summary = summarize(run)
    if summary["design"] != TOP or summary["clock_ns"] != 50:
        raise ValueError("Expected the 50 ns emulator")
    sta = unique(run, "[0-9]*-openroad-stapostpnr")
    lookup = {f"{i}/{pin}": name for name, terms in nets.items() for i, pin in terms}
    evidence = json.loads((ROOT / "reports/day9_eco.json").read_bytes())["run_sha256"]
    failed = set()
    for corner in CORNERS:
        checks = verified(sta / corner / "checks.rpt", evidence[f"11-openroad-stapostpnr/{corner}/checks.rpt"]).decode()
        body = checks.split("report_check_types -max_slew -max_cap -max_fanout -violators")[1]
        for row in body.split("report_parasitic_annotation")[0].splitlines():
            if "(VIOLATED)" in row:
                failed.add(lookup[row.split()[0]])
    if len(failed) != 97:
        raise ValueError("Expected 97 unique failing nets on the Day 9 placement")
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
        for name, master, x, y in re.findall(
                r"    - (\S+) (sg13cmos5l_\S+) [^\n]*?\+ (?:PLACED|FIXED) \( (\d+) (\d+) \)", design):
            x, y = int(x), int(y)
            self.busy[y].update(range(x, x + self.width[master], PITCH))
            self.coords[name] = (x // 1000, y // 1000)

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
        for group in groups([t for t in terms if t != driver], position):
            a, b = map(median, zip(*map(position, group)))
            # Bias the repeater toward the SRAM's more restrictive input slew.
            if any(i.endswith(".sram") for i, pin in group):
                target = 0.32 * x + 0.68 * a, 0.32 * y + 0.68 * b
            else:
                target = 0.60 * x + 0.40 * a, 0.60 * y + 0.40 * b
            edits.append((group, "buf_4", *sites.reserve("buf_4", *target)))

    # These eleven sampled inputs had less than 100 ps of fast-corner hold slack.
    for port in PORTS:
        load, = [term for term in nets[port] if term[0] != "PIN"]
        if load[1] != "A":
            raise ValueError(f"Unexpected input load on {port}")
        edits.append(([load], "dlygate4sd3_1", *sites.reserve("dlygate4sd3_1", *position(load))))
    return edits


def refinement(first):
    """The first wide repair exposed four electrical and ten antenna pin failures."""
    design = verified(first / "routed.def",
                      "f321817376f464055b9ac73c0e1e550d4a4b79c52da6ccadc2c809ec8903dfd8").decode()
    odb = verified(first / "routed.odb",
                   "5d388d6eb3dd8ef339b3a14ed405fa8e636ee608e4c7733c500752ba3a99b6c9")
    report = verified(first / "ant.rpt",
                      "57eff7ea20c0660081ab8f609bfa84cb845299fd32eb8d12a3e20374af769adc").decode()
    # Exact legal sites on this placement. Split the remote loads of net1091,
    # protect the two newly overloaded SRAM outputs and the slow DIN[8], and
    # separate the distant sink of d10net36 before adding its two diodes.
    edits = [
        ([("_21653_", "S0"), ("_22518_", "S0"), ("_21820_", "S0")], "buf_4", 505440, 404460, "R0"),
        ([("_24300_", "A")], "buf_4", 1500480, 207900, "R0"),
        ([("system_i.engines.memory.bank0.sram", "A_DIN[8]")], "buf_4", 1352160, 215460, "R0"),
        ([("_26045_", "A")], "buf_4", 1456800, 491400, "MX"),
        ([("_25554_", "A")], "buf_4", 535200, 464940, "R0"),
    ]
    return design, odb, report, edits


def prepare(step, run, pdk, out, sram_only, first=None):
    # These files are byte-identical to the independent Day 9 replay. The
    # DEF pin naming, row format and SRAM orientations are deliberately fixed.
    manifest = json.loads(MANIFEST.read_bytes())
    base = TOP if run else "routed"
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
    if first:
        design, odb, report, edits = refinement(first)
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
        failed = set(manifest["nets"])
        if run and failed != failed_nets(nets, run):
            raise ValueError("Pinned net list differs from the Day 9 reports")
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
    for i, t in sorted(nets[name][-1] for name in changed):
        script += f"odb::dbWire_destroy [[[load_pin {{{i}}} {{{t}}}] getNet] getWire]\n"
    script += "global_route -start_incremental\n"
    for index, (group, cell, x, y, orient) in enumerate(edits, 142 if first else 0):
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
        for term in terms:
            pin_net[term] = f"d10net{index}"
    for index, (inst, pin, x, y, orientation) in enumerate(diodes):
        diode = f"d10diode{index}"
        orient = {"R0": "N", "MX": "FS"}[orientation]
        if f"- {diode} sg13cmos5l_antennanp + PLACED ( {x} {y} ) {orient} ;" not in routed:
            raise ValueError(f"Missing or misplaced {diode}")
        expected[pin_net[inst, pin]].append((diode, "A"))
    actual = signal_nets(routed)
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


def validate(original, out, first=None):
    metrics = route_metrics((out / "drt.log").read_text(), (out / "eco.drc").read_text())
    edits = json.loads((out / "targets.json").read_bytes())
    if first:
        intermediate = (first / "routed.def").read_text()
        verify_signals(original, intermediate, json.loads((first / "targets.json").read_bytes()))
        verify_signals(intermediate, (out / "routed.def").read_text(), edits, 142,
                       json.loads((out / "diodes.json").read_bytes()))
        expected = json.loads(MANIFEST.read_bytes())["output_sha256"]
        for ext, checksum in expected.items():
            if digest(out / f"routed.{ext}") != checksum:
                raise ValueError(f"Unexpected final {ext} view after electrical repair")
    else:
        verify_signals(original, (out / "routed.def").read_text(), edits)
    return metrics


def finish(step, out, first=None):
    """Only hand a checked route to the downstream fill, extraction and LVS stages."""
    state = json.loads((step / "state_out.json").read_bytes())
    state["metrics"].update(validate((step / (TOP + ".def")).read_text(), out, first))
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


def repair_for_build(step, pdk, out, warn):
    """Replay only on a known route. Never apply fixed pin edits to a changed design."""
    expected = json.loads(MANIFEST.read_bytes())["input_sha256"]
    for ext, filename in (("def", "routed.def"), ("odb", "routed.odb"),
                          ("nl.v", "routed.v"), ("pnl.v", "routed.pnl.v")):
        if digest(step / filename) != expected[ext]:
            warn(f"Day 10 electrical repair skipped. {filename} changed after input delay repair. "
                 "Measure the new route and review its electrical limits.")
            return None
    first = out.with_name(out.name + "-first")
    prepare(step, None, pdk, first, False)
    route(first)
    prepare(step, None, pdk, out, False, first)
    route(out)
    return validate((step / "routed.def").read_text(), out, first)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", type=Path, help="Day 9 project-inputholdrepair step")
    parser.add_argument("run", type=Path, help="Matching Day 9 post-fill run")
    parser.add_argument("pdk", type=Path, help="Path to ihp-sg13cmos5l")
    parser.add_argument("out", type=Path, help="Fresh working directory")
    parser.add_argument("--sram-only", action="store_true", help="Limit electrical repairs to SRAM nets")
    args = parser.parse_args()
    first = None if args.sram_only else args.out.with_name(args.out.name + "-first")
    if first:
        prepare(args.step, args.run, args.pdk, first, False)
        route(first)
    prepare(args.step, args.run, args.pdk, args.out, args.sram_only, first)
    route(args.out)
    finish(args.step, args.out, first)
