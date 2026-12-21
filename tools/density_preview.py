"""KLayout stages for run_density_preview.py. Write only disposable assembly models."""

import json

import pya


TOP = "tt_um_saiikishen_mpe"
MODEL = "density_preview_only"
BOUNDS = pya.Box(0, 0, 1724160, 710640)  # CMOS5L 8x4, nanometres
LOWER = (8, 10, 30, 50)
GAP = 600  # Conservative filler-to-filler clearance, in nm
SIZES = [(5000, 5000), (2500, 5000), (5000, 2500)] + [(2000, 2000)] * 3 + [(1500, 3000)]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def region(cell, layer, datatype=0):
    index = cell.layout().find_layer(layer, datatype)
    return pya.Region() if index is None else pya.Region(cell.begin_shapes_rec(index))


def frame(ly, macro):
    require(ly.top_cell() == macro, "Expected the emulator as the single top")
    for layer, datatype in [(39, 0), (126, 0), (126, 23), (189, 0), (39, 4)]:
        require(region(macro, layer, datatype).is_empty(), f"Unexpected layer {layer}/{datatype}")

    parent = ly.create_cell(MODEL)
    parent.insert(pya.CellInstArray(macro.cell_index(), pya.Trans()))
    # The PDK fills EdgeSeal.holes. Keep the temporary ring outside our footprint.
    ring = pya.Region(BOUNDS.enlarged(1000)) - pya.Region(BOUNDS)
    parent.shapes(ly.layer(39, 0)).insert(ring)
    # This PDK version still runs TM1 fill even with -rd no_topmetal.
    parent.shapes(ly.layer(126, 23)).insert(BOUNDS)
    ly.write("frame.gds")


def model_grid(ly, parent):
    parent.shapes(ly.layer(39, 0)).clear()
    parent.shapes(ly.layer(126, 23)).clear()
    require(region(parent, 126).is_empty() and region(parent, 126, 22).is_empty(),
            "Unexpected TopMetal1 geometry before adding model stripes")
    # Nominal TT27a horizontal rails. No vias, chip ring, or electrical connections.
    for group in range(9):
        for rail in range(3):
            y = 22800 + group * 79380 + rail * 15000
            parent.shapes(ly.layer(126, 0)).insert(pya.Box(0, y - 6000, BOUNDS.right, y + 6000))
    require(parent.bbox() == BOUNDS, "The model changed the measured footprint")
    parent.write("reference.gds")


def place(ly, index, free, width, height):
    pattern = ly.create_cell("preview_rectangle")
    box = pya.Box(0, 0, width, height)
    pattern.shapes(index).insert(box)
    grid = ly.create_cell("preview_grid")
    # A local origin per polygon fits narrow spaces. Drop both rectangles of
    # any pair placed too close across two independently aligned polygons.
    grid.fill_region(free, pattern.cell_index(), box, pya.Vector(width + GAP, 0),
                     pya.Vector(0, height + GAP), None)
    shapes = pya.Region(grid.begin_shapes_rec(index)).merged()
    grid.delete()
    pattern.delete()
    return shapes.not_interacting(shapes.space_check(GAP).polygons(1))


def refill(ly, parent, layer):
    index = ly.layer(layer, 22)
    ly.clear_layer(index)  # Only generated filler. The source macro was checked below.
    wires = region(parent, layer)
    avoid = (wires.sized(420, 2) | region(parent, layer, 23) | region(parent, layer, 24)
             | region(parent, 26).sized(1000, 2) | region(parent, 160))
    free = pya.Region(BOUNDS.enlarged(-GAP)) - avoid
    added = pya.Region()
    area = wires.area()
    for width, height in SIZES:
        shapes = place(ly, index, free, width, height)
        added += shapes
        free -= shapes.sized(GAP, 2)
        if area + added.area() >= BOUNDS.area() * 0.352:
            break
    require((added & avoid).is_empty(), f"Filler in a keepout on {layer}")
    parent.shapes(index).insert(added)


def verify(parent):
    metrics = {}
    for i, layer in enumerate(LOWER, 1):
        fills = region(parent, layer, 22)
        wires = region(parent, layer)
        require(fills.space_check(GAP).is_empty(), f"M{i} fill spacing")
        require(fills.grid_check(5, 5).is_empty(), f"M{i} off grid")
        require((fills & wires).is_empty() and fills.separation_check(wires, 420).is_empty(),
                f"M{i} drawing clearance")
        require(fills.non_rectangles().is_empty() and all(
            1000 <= side <= 5000 for f in fills.each()
            for side in (f.bbox().width(), f.bbox().height())), f"M{i} filler dimensions")
        metrics[f"M{i}"] = fills.count()
    with open("fill_counts.json", "x", encoding="utf-8") as out:
        json.dump(metrics, out)


def main(source, stage):
    ly = pya.Layout()
    ly.read(source)
    macro = ly.cell(TOP)
    require(macro is not None and ly.dbu == 0.001 and macro.bbox() == BOUNDS,
            "Expected the 8x4 CMOS5L macro with 1 nm database units")
    for layer in (*LOWER, 126):
        require(region(macro, layer, 22).is_empty(), f"Pre-existing macro fill on {layer}")
    if stage == "verify":
        model = pya.Layout()
        model.read("candidate.gds")
        # Compare just the child hierarchy. The five overlay layers are absent
        # from the original layout's layer table, even when unused by the child.
        model.cell(TOP).write("extracted.gds")
        child = pya.Layout()
        child.read("extracted.gds")
        require(pya.LayoutDiff().compare(ly, child, 0), "Preview changed the emulator hierarchy")
    elif stage == "frame":
        frame(ly, macro)
    elif stage == "model":
        parent = ly.cell(MODEL)
        require(parent is not None, "Missing preview parent")
        model_grid(ly, parent)
        for layer in LOWER[1:]:
            refill(ly, parent, layer)
        verify(parent)
        parent.write("candidate.gds")
    else:
        raise ValueError("Unknown preview stage")


main(source_gds, preview_stage)  # Supplied by klayout -rd
