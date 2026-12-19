"""Compare OpenROAD's VPWR short markers with CMOS5L SRAM LEF and GDS geometry.

Run after Project.ExtendPowerStripes and OpenROAD check_power_grid:
    klayout -b -r tools/check_sram_stripes.py \
        -rd design_def=path/to/tt_um_saiikishen_mpe.def -rd vpwr_rpt=path/to/VPWR.rpt \
        -rd sram_dir=path/to/libs.ref/sg13cmos5l_sram -rd out=reports/day8_sram_stripes.json

This reads the project's vertical Metal4 DEF stripes and N/FS macro placements.
Each stripe is clipped to the SRAM footprint in local coordinates. The input
report must contain only macro VPWR Metal4 shorts from that same DEF.
"""

import hashlib
import json
from pathlib import Path
import re

import pya


MACRO = "RM_IHPSG13_1P_512x32_c2_bm_bist"
SUPPLIES = {"VPWR": ("VDD!", "VDDARRAY!"), "VGND": ("VSS!",)}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def nm(value):
    return round(float(value) * 1000)


def rectangles(text):
    region = pya.Region()
    for rect in re.findall(r"RECT ([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+) ;", text):
        region.insert(pya.Box(*map(nm, rect)))
    require(not region.is_empty(), "Missing LEF rectangles")
    return region.merged()


def stripes(nets, net, ox, oy, width, height):
    block = nets.split("- " + net + " ( PIN")[1].split(";")[0]
    for name in SUPPLIES[net]:
        require(f"( * {name} )" in block, f"{net} is missing the {name} connection")
    # The extension should only place stripe-to-row vias outside the macro.
    for x, y in re.findall(r"\( (\d+) (\d+) \) via3_4_\S+", block):
        require(not (ox <= int(x) <= ox + width and oy <= int(y) <= oy + height),
                f"Unexpected {net} Via3 center in the SRAM footprint")
    pattern = r"Metal4 (\d+) \+ SHAPE STRIPE \( (\d+) (\d+) \) \( (\d+) (\d+) \)"
    wires = re.findall(pattern, block)
    require(len(wires) == block.count("Metal4 "), "Unsupported Metal4 DEF geometry")
    region = pya.Region()
    for wire in wires:
        size, x, y, x2, y2 = map(int, wire)
        require(x == x2 and size > 0 and size % 2 == 0, "Expected vertical Metal4 stripes")
        left, right = x - ox - size // 2, x - ox + size // 2
        if right <= 0 or left >= width:
            continue
        require(0 <= left < right <= width and y <= oy and y2 >= oy + height,
                "Stripe covers only part of the SRAM")
        region.insert(pya.Box(left, 0, right, height))
    require(not region.is_empty(), f"No {net} stripes over SRAM")
    return region.merged()


def check(files):
    design = files["def"].read_text()
    report = files["vpwr_rpt"].read_text()
    lef = files["lef"].read_text()
    width, height = map(nm, re.search(r"SIZE ([\d.]+) BY ([\d.]+)", lef).groups())
    pins = {name: rectangles(lef.split("PIN " + name + "\n")[1].split("END " + name)[0])
            for names in SUPPLIES.values() for name in names}
    obs = rectangles(lef.split("OBS\n")[1].split("LAYER Metal4 ")[1].split("LAYER ")[0])
    layout = pya.Layout()
    layout.read(str(files["gds"]))
    require("UNITS DISTANCE MICRONS 1000 ;" in design and abs(layout.dbu - 0.001) < 1e-9,
            "Expected 1 nm DEF and GDS units")
    cell = layout.cell(MACRO)
    metal = pya.Region(cell.begin_shapes_rec(layout.layer(50, 0))).merged()
    via = pya.Region(cell.begin_shapes_rec(layout.layer(49, 0))).merged()
    power = pins["VDD!"] + pins["VDDARRAY!"]
    ground = pins["VSS!"]
    mismatch = metal ^ (power + ground)
    require(mismatch.is_empty() and not via.is_empty(), "Check SRAM GDS layers and LEF pin geometry")

    nets = design.split("SPECIALNETS 2 ;")[1].split("END SPECIALNETS")[0]
    placements = re.findall(r"(\S+) " + MACRO + r" \+ FIXED \( (\d+) (\d+) \) (N|FS) ;", design)
    require(len(placements) == 2, "Expected two fixed SRAMs in N or FS orientation")
    results = {}
    total = 0
    for inst, x, y, orient in placements:
        ox, oy = int(x), int(y)
        boxes = re.findall(r"violation type: Shorts\s+srcs: inst:" + re.escape(inst)
                           + r" net:VPWR\s+bbox = \(([\d.]+), ([\d.]+)\) - "
                           + r"\(([\d.]+), ([\d.]+)\) on Layer Metal4\b", report)
        markers = pya.Region()
        for box in boxes:
            x0, y0, x1, y1 = map(nm, box)
            y0, y1 = y0 - oy, y1 - oy
            if orient == "FS":
                y0, y1 = height - y1, height - y0
            markers.insert(pya.Box(x0 - ox, y0, x1 - ox, y1))
        total += len(boxes)
        vpwr = stripes(nets, "VPWR", ox, oy, width, height)
        vgnd = stripes(nets, "VGND", ox, oy, width, height)
        overlap = vpwr & obs
        gap = vpwr - power
        require(len(boxes) == overlap.count() == gap.count() > 0 and (markers ^ overlap).is_empty(),
                f"{inst}: PSM boxes differ from the LEF obstructions at the VPWR bridges")
        require((vgnd - ground).is_empty() and (vgnd & obs).is_empty(), f"{inst}: VGND off VSS!")
        require((gap & metal).is_empty() and (gap & via).is_empty(), f"{inst}: occupied VPWR bridge")
        require((vpwr.sized(240) & ground).is_empty() and (vgnd.sized(240) & power).is_empty(),
                f"{inst}: opposite supply metal within 0.24 um")
        contacts = {name: (vpwr & pin).count() for name, pin in pins.items()}
        require(contacts["VDD!"] == vpwr.count() and contacts["VDDARRAY!"] == gap.count(),
                f"{inst}: missing VPWR supply contacts")
        results[inst] = {
            "orientation": orient, "vpwr_stripes": vpwr.count(), "vgnd_stripes": vgnd.count(),
            "vpwr_pin_overlaps": contacts, "vgnd_vss_overlaps": (vgnd & ground).count(),
            "psm_boxes": len(boxes), "lef_obs_intersections": overlap.count(),
            "psm_vs_obs_xor_nm2": (markers ^ overlap).area(),
            "bridge_metal4_overlap_nm2": (gap & metal).area(),
            "bridge_via3_overlap_nm2": (gap & via).area(),
        }
    require(total == report.count("violation type:"), "Unexpected or unparsed PSM violations")
    return {
        "scope": "Post-extension DEF stripes versus SRAM GDS Metal4 (50/0), Via3 (49/0) and LEF",
        "limits": "PSM reported shorts. This geometry check does not establish full-chip continuity, DRC, LVS or IR drop.",
        "klayout": pya.Application.instance().version(),
        "input_sha256": {key: hashlib.sha256(path.read_bytes()).hexdigest() for key, path in files.items()},
        "macro": MACRO, "gds_metal4_components": metal.count(), "gds_via3_components": via.count(),
        "metal4_vs_lef_supply_xor_nm2": mismatch.area(), "psm_boxes_explained": total,
        "opposite_supply_clearance_checked_um": 0.24, "instances": results, "geometry_check": "pass",
    }


# KLayout injects the four -rd parameters into the script's global namespace.
inputs = {"def": Path(design_def), "vpwr_rpt": Path(vpwr_rpt),
          "lef": Path(sram_dir) / "lef" / (MACRO + ".lef"),
          "gds": Path(sram_dir) / "gds" / (MACRO + ".gds")}
summary = check(inputs)
Path(out).write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
print(f"Matched {summary['psm_boxes_explained']} PSM boxes to SRAM LEF obstructions.")
