"""Incremental delay repair after detailed routing, before fill and extraction."""
from pathlib import Path
import subprocess

from librelane.common import Path as LanePath
from librelane.state import DesignFormat
from librelane.steps import Step, StepError

from tools.replay_input_eco import TOP, generate
from tools.replay_electrical import repair_for_build, route_metrics


@Step.factory.register()
class InputHoldRepair(Step):
    id = "Project.InputHoldRepair"
    name = "Repair short inputs and excessive loads on the checked placement"
    inputs = [DesignFormat.ODB, DesignFormat.DEF]
    outputs = [DesignFormat.ODB, DesignFormat.DEF, DesignFormat.NETLIST,
               DesignFormat.POWERED_NETLIST]

    def run(self, state_in, **kwargs):
        if self.config["DESIGN_NAME"] != TOP or self.config["PDK"] != "ihp-sg13cmos5l":
            raise StepError("The input repair is specific to the CMOS5L emulator")
        if state_in.metrics.get("route__drc_errors") != 0:
            raise StepError("Input repair requires a clean detailed route")
        directory = Path(self.step_dir)
        work = directory / "incremental"
        pdk = Path(self.config["PDK_ROOT"]) / self.config["PDK"]
        generate(Path(state_in[DesignFormat.ODB]).read_bytes(),
                 Path(state_in[DesignFormat.DEF]).read_bytes(), pdk, work)
        for stage, threads in (("eco", 3), ("drt", 4)):
            log = work / f"{stage}.log"
            with log.open("w") as stream:
                status = subprocess.run(
                    ["openroad", "-threads", str(threads), "-no_splash", "-exit", stage + ".tcl"],
                    cwd=work, stdout=stream, stderr=subprocess.STDOUT)
            if status.returncode:
                raise StepError(f"Input repair failed. See {log}")

        try:
            initial = route_metrics((work / "drt.log").read_text(), (work / "eco.drc").read_text())
        except ValueError as exc:
            raise StepError(f"Input repair failed in {work}: {exc}") from exc

        # The electrical edits are specific to the post-hold route. Future
        # floorplans need a new STA-based plan before they can use this step.
        electrical = directory / "electrical"
        try:
            metrics = repair_for_build(work, pdk, electrical, self.warn)
        except (ValueError, OSError, subprocess.CalledProcessError) as exc:
            raise StepError(f"Electrical repair failed in {directory}: {exc}") from exc
        applied = metrics is not None
        if applied:
            work = electrical

        views = {}
        for fmt, ext in zip(self.outputs, ("odb", "def", "v", "pnl.v")):
            target = directory / f"{TOP}.{fmt.extension}"
            (work / f"routed.{ext}").rename(target)
            views[fmt] = LanePath(str(target))
        result = metrics if applied else initial
        result["project__electrical_repair__applied"] = int(applied)
        return views, result
