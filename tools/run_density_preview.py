"""Run the CMOS5L density experiment outside the release flow. See docs/density.md."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET


PDK = "ihp-sg13cmos5l"
TOP = "tt_um_saiikishen_mpe"
MODEL = "density_preview_only"
BOOST_SHA = "eb565725e54fa7d932ff05b06c059a8f0002eabb9ef9d63eea70373e76e12d5d"
GLOBAL_MIN = {"M2.j", "M3.j", "M4.j", "TM1.c"}
LAYERS = {"Metal1", "Metal2", "Metal3", "Metal4", "TopMetal1"}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def measure(folder, top, minimum=False):
    """Read all findings. KLayout can exit successfully with DRC violations."""
    stem = folder / (PDK if minimum else "density")
    root = ET.parse(stem.with_suffix(".lyrdb")).getroot()
    log = stem.with_suffix(".log").read_text(encoding="utf-8")
    expected = "tables 'main'" if minimum else "density table"
    if (root.tag != "report-database" or root.findtext("top-cell") != top
            or root.find("items") is None or f"DRC run for {expected} completed in" not in log):
        raise ValueError(f"Wrong top or incomplete report in {folder}")
    counts = Counter(item.findtext("category").strip("'") for item in root.findall("items/item"))
    result = {"markers": sum(counts.values()), "categories": dict(sorted(counts.items()))}
    if not minimum:
        values = re.findall(r"\b((?:Top)?Metal\d+)\s+Density %\s*=\s*([\d.]+)%", log)
        if len(values) != len(LAYERS) or {key for key, _ in values} != LAYERS:
            raise ValueError(f"Missing or duplicate metal density in {folder}")
        result["percent"] = {key: float(value) for key, value in values}
    return result


def check(tech, folder, gds, top, minimum=False):
    folder.mkdir(exist_ok=True)
    name = PDK if minimum else "density"
    deck = tech / "drc" / (f"{PDK}.drc" if minimum else "rule_decks/density.drc")
    options = [f"input={gds}", f"topcell={top}", f"report={folder}/{name}.lyrdb",
               f"log={folder}/{name}.log", "threads=2", "run_mode=deep", "precheck_drc=true",
               "disable_extra_rules=true", "no_offgrid=true", "no_angle=true",
               "density=true", "density_sanity=false"]
    subprocess.run(["klayout", "-b", "-r", str(deck),
                    *[arg for option in options for arg in ("-rd", option)]], check=True, cwd=folder)
    return measure(folder, top, minimum)


def generate(source, boost, tech, out):
    macro = Path(__file__).resolve().with_name("density_preview.py")

    def run(script, *args):
        subprocess.run(["klayout", "-b", "-zz", "-r", str(script), *args], cwd=out, check=True)

    run(macro, "-rd", f"source_gds={source}", "-rd", "preview_stage=frame")
    run(tech / "scripts/filler.py", "-rd", "output_file=standard.gds", "-rd", "no_activ",
        "-rd", "no_topmetal", "frame.gds")
    run(boost, "-rd", "threads=2", "-rd", "output_file=boost.gds", "standard.gds")
    run(macro, "-rd", "source_gds=boost.gds", "-rd", "preview_stage=model")
    run(macro, "-rd", f"source_gds={source}", "-rd", "preview_stage=verify")


def assess(macro, reference, candidate, minimum):
    if candidate["markers"] or minimum["markers"]:
        return "preview failed"
    if any(set(result["categories"]) - GLOBAL_MIN for result in (macro, reference)):
        return "unexpected findings in source or reference"
    return "preview passed"


def summary(before, tech, out, macro, reference, candidate, minimum):
    return {
        "scope": "Offline block preview with nominal TT27a stripes. Final chip density unverified.",
        "source_sha256": before,
        "density_deck_sha256": digest(tech / "drc/rule_decks/density.drc"),
        "boost_sha256": BOOST_SHA,
        "macro": macro,
        "reference": reference,
        "candidate": candidate,
        "candidate_minimum_drc": minimum,
        "candidate_fill_counts": json.loads((out / "fill_counts.json").read_text()),
        "result": assess(macro, reference, candidate, minimum),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gds", type=Path)
    parser.add_argument("boost", type=Path, help="Pinned TT27a ihp_fill_m2_boost.lym")
    parser.add_argument("out", type=Path, help="New scratch directory")
    args = parser.parse_args()
    source, boost, out = args.gds.resolve(), args.boost.resolve(), args.out.resolve()
    if digest(boost) != BOOST_SHA:
        raise ValueError("Wrong TT27a boost macro. See docs/density.md for its revision.")
    os.environ["PDK"] = PDK
    root = Path(os.environ["PDK_ROOT"]).resolve()
    os.environ["PDK_ROOT"] = str(root)
    tech = root / PDK / "libs.tech/klayout/tech"
    before = digest(source)
    out.mkdir(parents=True, exist_ok=False)
    generate(source, boost, tech, out)
    macro = check(tech, out / "macro", source, TOP)
    reference = check(tech, out / "reference", out / "reference.gds", MODEL)
    candidate = check(tech, out / "candidate", out / "candidate.gds", MODEL)
    minimum = check(tech, out / "candidate", out / "candidate.gds", MODEL, minimum=True)
    if digest(source) != before:
        raise RuntimeError("Input GDS changed during the experiment")
    report = summary(before, tech, out, macro, reference, candidate, minimum)
    output = json.dumps(report, indent=2)
    (out / "report.json").write_text(output + "\n", encoding="utf-8")
    print(output)
    return int(report["result"] != "preview passed")


if __name__ == "__main__":
    raise SystemExit(main())
