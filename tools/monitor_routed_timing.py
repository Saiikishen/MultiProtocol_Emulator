"""Repeat the Day 18 record timing checks with nominal RC and propagated clocks.

Run inside the LibreLane environment with the completed run and PDK directories.
python3 tools/monitor_routed_timing.py src/runs/monitor /pdk/ihp-sg13cmos5l
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile


TOP = "tt_um_saiikishen_mpe"
SRAM = "RM_IHPSG13_1P_512x32_c2_bm_bist"
# Standard cells, IO and SRAM. The fast SRAM is the project's -55 C proxy.
CORNERS = (
    ("typ_1p20V_25C", "typ_1p2V_3p3V_25C", "typ_1p20V_25C"),
    ("fast_1p32V_m40C", "fast_1p32V_3p6V_m40C", "fast_1p32V_m55C"),
    ("slow_1p08V_125C", "slow_1p08V_3p0V_125C", "slow_1p08V_125C"),
)


def monitor_flops(netlist):
    """Identify registers from their Q nets instead of placement-specific cell IDs."""
    widths = dict(rule=2, hits=3, interval=17, timestamp=32, pins=8,
                  pc=34, phase=6, running=2, mailbox_counts=4)
    record = {"controller.record_valid"} | {
        f"controller.record_{field}[{i}]" for field, width in widths.items() for i in range(width)}
    sync = {f"pin_sync[{i}]" for i in range(8)}
    cells = re.findall(r"sg13cmos5l_dfrbpq_1\s+(_\d+_)\s*\([^;]*?"
                       r"\.Q\(\\system_i\.(\S+)\s+\)", netlist)
    expected = record | sync
    selected = {cell: net for cell, net in cells if net in expected}
    if len(selected) != 117 or set(selected.values()) != expected:
        raise ValueError("Expected all 109 record bits and eight synchronized GPIO bits")
    return ({c: n for c, n in selected.items() if n in record},
            {c: n for c, n in selected.items() if n in sync})


TCL = r"""
set_cmd_units -time ns -capacitance pF -current mA -voltage V -resistance kOhm -distance um
set corner $::env(CORNER)
define_corners $corner
foreach key {LOGIC IO SRAM} {read_liberty -corner $corner $::env($key)}
read_verilog $::env(NETLIST)
link_design tt_um_saiikishen_mpe
read_sdc $::env(SDC)
set_propagated_clock [all_clocks]
read_spef $::env(SPEF)
report_parasitic_annotation -report_unannotated
set dst [get_pins $::env(RECORD)]
set src [get_pins $::env(SYNC)]
if {[llength $dst] != 109 || [llength $src] != 8} {error "Missing monitor pins"}
foreach delay {max min} {
    report_worst_slack -$delay -digits 8
    puts "MONITOR to_record $delay"
    report_checks -to $dst -path_delay $delay -group_path_count 109 -endpoint_path_count 1 -digits 8
    puts "MONITOR pin_sync_to_record $delay"
    report_checks -from $src -to $dst -path_delay $delay -group_path_count 1 -digits 8
}
puts "MONITOR done"
"""


def check_output(log, record, sync):
    if "MONITOR done" not in log or re.search(r"^Error:|\(VIOLATED\)", log, re.M):
        raise ValueError(f"OpenSTA failed or found a violation\n{log[-1200:]}")
    # Only unused top-level lanes and dummy clock loads can lack parasitics.
    annotation = re.search(r"Found (\d+) unannotated drivers\.(.*?)"
                           r"Found 0 partially unannotated drivers\.", log, re.S)
    if not annotation or len(annotation[2].split()) != int(annotation[1]):
        raise ValueError("Incomplete parasitic annotation")
    for driver in annotation[2].split():
        if not re.fullmatch(r"ui_in\[[3-7]\]|clkload\d+/[XY]", driver):
            raise ValueError(f"Missing parasitics on {driver}")
    result = {"unused_drivers": int(annotation[1]), "top": {}}
    for delay in ("max", "min"):
        worst, = re.findall(rf"worst slack {delay}\s+(-?\d+\.\d+)", log)
        if float(worst) < 0:
            raise ValueError(f"Negative chip {delay} slack {worst}")
        result["top"][delay] = float(worst)
        for group in ("to_record", "pin_sync_to_record"):
            body = log.split(f"MONITOR {group} {delay}\n")[1].split("MONITOR ")[0]
            starts = re.findall(r"^Startpoint: (\S+)", body, re.M)
            ends = re.findall(r"^Endpoint: (\S+)", body, re.M)
            slacks = re.findall(r"(-?\d+\.\d+)\s+slack \(MET\)", body)
            if len(starts) != len(ends) or len(ends) != len(slacks):
                raise ValueError(f"Incomplete {group} {delay} timing data")
            if group == "to_record":
                if len(ends) != 109 or set(ends) != set(record):
                    raise ValueError(f"Missing record endpoints for {delay}")
            elif len(ends) != 1 or starts[0] not in sync or ends[0] not in record:
                raise ValueError(f"Missing GPIO to record path for {delay}")
            slack, start, end = min(zip(map(float, slacks), starts, ends))
            if slack < 0:
                raise ValueError(f"Negative {group} {delay} slack {slack}")
            result.setdefault(group, {})[delay] = {
                "slack_ns": slack, "from": sync.get(start, record.get(start, start)), "to": record[end]}
    return result


def run(root, pdk):
    fill, = root.glob("[0-9]*-openroad-fillinsertion")
    spef, = root.glob(f"[0-9]*-openroad-rcx/nom/{TOP}.nom.spef")
    files = dict(NETLIST=fill / f"{TOP}.nl.v", SDC=fill / f"{TOP}.sdc", SPEF=spef)
    record, sync = monitor_flops(files["NETLIST"].read_text())
    sdc = files["SDC"].read_text()
    if not re.search(r"^create_clock -name clk -period 50(?:\.0+)? ", sdc, re.M):
        raise ValueError("Expected the 50 ns system clock")
    result = {"period_ns": 50, "record_bits": len(record), "pin_sync_bits": len(sync),
              "input_sha256": {}, "slack_ns": {}}
    libs = pdk / "libs.ref"
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "record.tcl"
        script.write_text(TCL)
        for logic, io, sram in CORNERS:
            corner = "nom_" + logic
            files.update(LOGIC=libs / f"sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_{logic}.lib",
                         IO=libs / f"sg13cmos5l_io/lib/sg13cmos5l_io_{io}.lib",
                         SRAM=libs / f"sg13cmos5l_sram/lib/{SRAM}_{sram}.lib")
            for path in files.values():
                if path.name not in result["input_sha256"]:
                    result["input_sha256"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
            env = dict(os.environ, CORNER=corner, RECORD=" ".join(c + "/D" for c in record),
                       SYNC=" ".join(c + "/CLK" for c in sync))
            env.update({key: str(path) for key, path in files.items()})
            process = subprocess.run(["sta", "-no_init", "-exit", script],
                                     env=env, stdout=subprocess.PIPE, text=True, check=True)
            result["slack_ns"][corner] = check_output(process.stdout, record, sync)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("pdk", type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.run, args.pdk), indent=2))
