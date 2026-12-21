"""Prepare the Day 9 input-delay experiment on the exact Day 8 pre-fill route.

Run python3 tools/replay_input_eco.py DAY8GAP CMOS5L_DIR FRESH_OUT.
DAY8GAP contains stage 33, CMOS5L_DIR contains libs.ref, FRESH_OUT must
not exist. Run the printed commands inside that directory with the pinned
LibreLane OpenROAD. See reports/day9_input_eco.json for results and limits.
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re


TOP = "tt_um_saiikishen_mpe"
CELL = "sg13cmos5l_dlygate4sd3_1"
# Ordered by the first failing endpoint in the fast report. Both reset
# synchronizers also have a negative removal path from ena via the same AND.
PORTS = ("uio_in[7]", "uio_in[3]", "uio_in[1]", "ui_in[0]", "uio_in[0]",
         "uio_in[5]", "uio_in[2]", "rst_n", "ena")
LIBS = {
    "sg13cmos5l_sram/lib/RM_IHPSG13_1P_512x32_c2_bm_bist_fast_1p32V_m55C.lib":
        "1e88cf828c81de2512d5294d0a3922854cebc8913de9af485f3e7c9fb08c3a42",
    "sg13cmos5l_io/lib/sg13cmos5l_io_fast_1p32V_3p6V_m40C.lib":
        "5c4176e1c7cb5cffbb76aced29a57a45971b38567e37c5e552a2acc73020da68",
    "sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_fast_1p32V_m40C.lib":
        "af12d75a72d19648fa690027d29843fbae550aa91f4e40dd3339c7116d6e425d",
}


def verified(path, expected):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Input differs from the pinned file: {path}")
    return data


def targets(design, lef):
    """Find free sites near the input pins and existing loads in the top rows."""
    width = {name: round(float(w) * 1000) for name, w in
             re.findall(r"MACRO (sg13cmos5l_\S+)\s.*?SIZE ([\d.]+) BY", lef, re.S)}
    rows = {int(y): orient for y, orient in re.findall(
        r"^ROW ROW_\S+ CoreSite 2880 (\d+) (\S+)", design, re.M) if int(y) > 661500}
    busy = defaultdict(set)
    cells = {}
    for name, master, x, y in re.findall(
            r"    - (\S+) (sg13cmos5l_\S+) [^\n]*?\+ (?:PLACED|FIXED) \( (\d+) (\d+) \)", design):
        x, y = int(x), int(y)
        cells[name] = (master, x, y)
        if y in rows:
            busy[y].update(range(x, x + width[master], 480))

    result = {}
    for port in PORTS:
        match = re.search(r"    - " + re.escape(port) + r" \( PIN \S+ \) \( (hold\d+) A \)"
                          r" \+ USE SIGNAL\n      \+ ROUTED Metal4 \( (\d+)", design)
        if not match or cells[match[1]][0] != CELL:
            raise ValueError(f"Expected one input delay on {port}")
        _, x, y = cells[match[1]]
        pin_x = int(match[2])
        # Prefer sites close to both ends. Coordinates and pitch are in nm.
        _, left, bottom = min(
            (abs(pin_x - a - 700) + abs(707000 - b) + abs(x + 2200 - a - 3400) + abs(y - b), a, b)
            for b in rows for a in range(x - 43200, x + 43200, 480)
            if a >= 2880 and a + width[CELL] < 1304640 and busy[b].isdisjoint(range(a, a + width[CELL], 480)))
        busy[bottom].update(range(left, left + width[CELL], 480))
        result[port] = (match[1], left, bottom, rows[bottom])
    return result


def prepare(run, pdk, out):
    stage = run / "33-openroad-detailedrouting"
    odb = verified(stage / (TOP + ".odb"),
                   "3f58230ffe49ffd472535767edea2ca6b77f957d39b40fb6f4f0b69ff3a1a50a")
    design = verified(stage / (TOP + ".def"),
                      "57f02a395e32ab203822a4938d1cc11733e032dd8ee242a2a2d387d6e9308c83")
    generate(odb, design, pdk, out)


def routing_header(models):
    """Common design, timing and routing constraints for both post-route repairs."""
    header = """set_cmd_units -time ns -capacitance pF -current mA -voltage V -resistance kOhm -distance um
define_corners nom_fast_1p32V_m40C
"""
    for lib in models:
        header += f"read_liberty -corner nom_fast_1p32V_m40C {lib}\n"
    header += """read_db DATABASE
set ::env(CLOCK_PERIOD) 50
read_sdc mpe.sdc
set_propagated_clock [all_clocks]
set_wire_rc -clock -layers {Metal2 Metal3 Metal4}
set_wire_rc -signal -layers {Metal2 Metal3 Metal4}
set_routing_layers -signal Metal2-Metal4 -clock Metal2-Metal4
set_global_routing_layer_adjustment * 0.24
"""
    return header


def generate(odb, design, pdk, out):
    """Prepare a fresh repair from this build's routed checkpoint and pinned models."""
    libs = pdk / "libs.ref"
    lef = verified(libs / "sg13cmos5l_stdcell/lef/sg13cmos5l_stdcell.lef",
                   "c47c436758ae87288324aa1f5a84fcc8faf813bf19df1a400b32258fff4e1219")
    sdc = verified(Path(__file__).resolve().parents[1] / "src/mpe.sdc",
                   "a65ce47896576b5cca8626fd6d1caaffaf9a17a3d98932b2d3b01310fb15cf54")
    models = {Path(k).name: verified(libs / k, v) for k, v in LIBS.items()}
    edits = targets(design.decode(), lef.decode())
    out.mkdir(parents=True, exist_ok=False)
    for name, data in {"original.odb": odb, "mpe.sdc": sdc, **models}.items():
        (out / name).write_bytes(data)
    (out / "targets.json").write_text(json.dumps(edits, indent=2) + "\n")

    header = routing_header(models)
    script = header.replace("DATABASE", "original.odb") + "set block [ord::get_db_block]\n"
    for port in edits:
        script += f"set net [$block findNet {{{port}}}]\nodb::dbWire_destroy [$net getWire]\n"
    script += "global_route -start_incremental\n"
    for i, (load, x, y, orient) in enumerate(edits.values()):
        rotation = {"N": "R0", "FS": "MX"}[orient]
        script += f"""set inst [odb::dbInst_create $block [[ord::get_db] findMaster {CELL}] day9delay{i}]
set out [odb::dbNet_create $block day9net{i}]
set pin [[$block findInst {load}] findITerm A]
set in [$pin getNet]
if {{[$in getName] ne {{{list(edits)[i]}}}}} {{error "Unexpected input connection"}}
$pin disconnect
[$inst findITerm A] connect $in
[$inst findITerm X] connect $out
$pin connect $out
$inst setOrient {rotation}
$inst setLocation {x} {y}
$inst setPlacementStatus PLACED
foreach {{pin net}} {{VDD VPWR VSS VGND}} {{[$inst findITerm $pin] connect [$block findNet $net]}}
"""
    script += """check_placement -verbose
global_route -end_incremental -verbose -congestion_iterations 10
write_db eco.odb
write_def eco.def
write_guide eco.guide
"""
    drt = header.replace("DATABASE", "eco.odb") + """detailed_route -droute_end_iter 3 -or_seed 42 -verbose 1 -output_drc eco.drc -output_maze eco_maze.log
check_antennas -report_file ant.rpt
# The new VDD and VSS connections already exist. Mark them special so
# DEF emits them only under SPECIALNETS, just like the other cells.
set block [ord::get_db_block]
for {set i 0} {$i < DELAY_COUNT} {incr i} {
    set inst [$block findInst day9delay$i]
    foreach pin {VDD VSS} {[$inst findITerm $pin] setSpecial}
}
write_db routed.odb
write_def routed.def
write_verilog routed.v
write_verilog -include_pwr_gnd routed.pnl.v
"""
    (out / "eco.tcl").write_text(script, newline="\n")
    (out / "drt.tcl").write_text(drt.replace("DELAY_COUNT", str(len(edits))), newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("run", "pdk", "out"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    prepare(args.run, args.pdk, args.out)
    print("From the fresh output directory, run the following in the Day 8 image.")
    print("openroad -threads 3 -no_splash -exit -log eco.log eco.tcl")
    print("openroad -threads 4 -no_splash -exit -log drt.log drt.tcl")
    print("Require an empty eco.drc, clean antenna report, re-extraction and fresh STA.")
