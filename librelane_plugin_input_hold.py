"""Incremental delay repair after detailed routing, before fill and extraction."""
from pathlib import Path
import re
import subprocess

from librelane.common import Path as LanePath
from librelane.state import DesignFormat
from librelane.steps import Step, StepError

from tools.replay_input_eco import TOP, generate


@Step.factory.register()
class InputHoldRepair(Step):
    id = "Project.InputHoldRepair"
    name = "Repair short input paths and re-route affected nets"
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

        drt = (work / "drt.log").read_text()
        errors = re.findall(r"Number of violations = (\d+)", drt)
        if not errors or int(errors[-1]) or (work / "eco.drc").stat().st_size:
            raise StepError("Unresolved incremental routing violations")
        if not all(f"Found 0 {kind} violations." in drt for kind in ("net", "pin")):
            raise StepError("Missing or unsuccessful incremental antenna check")

        views = {}
        for fmt, ext in zip(self.outputs, ("odb", "def", "v", "pnl.v")):
            target = directory / f"{TOP}.{fmt.value.extension}"
            (work / f"routed.{ext}").rename(target)
            views[fmt] = LanePath(str(target))
        return views, {
            "route__wirelength": int(re.findall(r"Total wire length = (\d+) um", drt)[-1]),
            "route__vias": int(re.findall(r"Total number of vias = (\d+)", drt)[-1]),
            "route__drc_errors": int(errors[-1]),
        }
