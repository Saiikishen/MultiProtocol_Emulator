"""Power analysis of the CMOS5L SRAM bridges on the unmodified routed DEF.

The pinned PSM treats LEF obstruction crossings as shorts. Run a second
analysis only for the precise Metal4 crossings verified by KLayout. None
of the temporary views become outputs of this step.
"""
import filecmp
import os
from pathlib import Path
import subprocess

from librelane.common import Path as LanePath
from librelane.logging import info
from librelane.state import DesignFormat, State
from librelane.steps import Step, StepError
from librelane.steps.openroad import IRDropReport

from tools.collect_day9 import check_overlaps
from tools.collect_routed import unique


HERE = Path(__file__).resolve().parent
SRAM = "RM_IHPSG13_1P_512x32_c2_bm_bist"


def run_checked(directory, name, command, **environment):
    log = directory / (name + ".log")
    with log.open("w") as output:
        result = subprocess.run(command, cwd=directory, stdout=output,
                                stderr=subprocess.STDOUT, env={**os.environ, **environment})
    if result.returncode:
        raise StepError(f"{name} failed. Inspect {log}")


@Step.factory.register()
class SramIRDropReport(IRDropReport):
    id = "Project.SramIRDropReport"
    name = "SRAM bridge verification and IR drop report"
    inputs = IRDropReport.inputs + [DesignFormat.DEF]

    def run(self, state_in, **kwargs):
        work = Path(self.step_dir) / "bridge-check"
        work.mkdir()
        design_def = Path(state_in[DesignFormat.DEF])
        original = state_in[DesignFormat.ODB]
        threads = str(self.config["OPENROAD_THREADS"] or 4)

        def openroad(name, code, **env):
            script = work / f"{name}.tcl"
            script.write_text(code, encoding="utf-8")
            run_checked(work, name, ["openroad", "-exit", "-no_splash", "-threads",
                                     threads, str(script)], **env)

        openroad("original", """
read_db $::env(INPUT_DB)
write_def original.def
if {[catch {check_power_grid -net VPWR -error_file VPWR.rpt} reason]} {
    if {$reason ne "PSM-0069"} {error $reason}
    set flag [open needs-geometry-check w]
    close $flag
}
""", INPUT_DB=str(original))
        if not (work / "needs-geometry-check").exists():
            return super().run(state_in, **kwargs)

        if not filecmp.cmp(design_def, work / "original.def", shallow=False):
            raise StepError("Routed DEF differs from the original power-check database")
        self.warn("Original VPWR connectivity failed. Checking each reported shape against the SRAM GDS.")
        macros = self.config["MACROS"]
        if set(macros) != {SRAM}:
            raise StepError("Unexpected macros in the SRAM power analysis")
        macro = macros[SRAM]
        sram_dir = Path(macro.lef[0]).parent.parent
        if ([str(x) for x in macro.lef] != [str(sram_dir / "lef" / (SRAM + ".lef"))]
                or [str(x) for x in macro.gds] != [str(sram_dir / "gds" / (SRAM + ".gds"))]):
            raise StepError("The SRAM views differ from the configured macro")
        run_checked(work, "geometry", [
            "klayout", "-b", "-r", str(HERE / "tools/check_sram_stripes.py"),
            "-rd", f"design_def={design_def}", "-rd", "vpwr_rpt=VPWR.rpt",
            "-rd", f"sram_dir={sram_dir}", "-rd", "ir_lef=power.lef",
            "-rd", "out=geometry.json",
        ])

        technology, = self.toolbox.filter_views(self.config, self.config["TECH_LEFS"])
        lefs = [technology, *self.config["CELL_LEFS"], *(self.config["PAD_LEFS"] or [])]
        openroad("analysis", """
for {set i 0} {$i < $::env(LEF_COUNT)} {incr i} {
    read_lef $::env(LEF_$i)
}
read_lef power.lef
read_def $::env(ROUTED_DEF)
write_def roundtrip.def
write_db power.odb
""", ROUTED_DEF=str(design_def), LEF_COUNT=str(len(lefs)),
                 **{f"LEF_{i}": str(path) for i, path in enumerate(lefs)})
        if not filecmp.cmp(design_def, work / "roundtrip.def", shallow=False):
            raise StepError("Power model did not reproduce the routed DEF byte for byte")
        analysis = State(state_in, overrides={DesignFormat.ODB: LanePath(str(work / "power.odb"))})
        return super().run(analysis, **kwargs)


@Step.factory.register()
class SramOverlapCheck(Step):
    """Keep every Magic finding visible and reject anything outside the verified bridges."""

    id = "Project.SramOverlapCheck"
    name = "Check Magic overlaps against verified SRAM power connections"
    inputs = [DesignFormat.DEF, DesignFormat.SPICE]
    outputs = []

    def run(self, state_in, **kwargs):
        magic = Path(state_in[DesignFormat.SPICE]).parent
        try:
            ir = unique(magic.parent, "[0-9]*-project-sramirdropreport")
            match = check_overlaps(ir, magic, Path(state_in[DesignFormat.DEF]),
                                   state_in.metrics.get("magic__illegal_overlap__count"))
        except (OSError, ValueError, KeyError, ArithmeticError) as exc:
            raise StepError(f"SRAM overlap verification failed: {exc}") from exc
        if match:
            info(f"Matched {match['obsm4_metal4_fragments']} Magic fragments to "
                 f"{match['matched_vpwr_boxes']} verified SRAM power crossings.")
        return {}, {}
