"""Repair after detailed routing, then verify the result with extracted timing."""
from pathlib import Path
import subprocess

from librelane.common import Path as LanePath
from librelane.logging import info
from librelane.state import DesignFormat
from librelane.steps import Step, StepError

from tools.replay_input_eco import TOP, generate
from tools.replay_electrical import check_electrical_repair, repair_for_build, route_metrics


@Step.factory.register()
class InputHoldRepair(Step):
    id = "Project.InputHoldRepair"
    name = "Repair short inputs and split measured loads"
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
            route_metrics((work / "drt.log").read_text(), (work / "eco.drc").read_text())
        except ValueError as exc:
            raise StepError(f"Input repair failed in {work}: {exc}") from exc

        # An RTL change must not remove the extra delay on the SPI and GPIO
        # inputs. Only the internal load and antenna edits need a measured layout.
        electrical = directory / "electrical"
        try:
            metrics = repair_for_build(work, pdk, electrical, self.warn)
        except (ValueError, OSError, subprocess.CalledProcessError) as exc:
            raise StepError(f"Electrical repair failed in {directory}: {exc}") from exc

        views = {}
        for fmt, ext in zip(self.outputs, ("odb", "def", "v", "pnl.v")):
            target = directory / f"{TOP}.{fmt.extension}"
            (electrical / f"routed.{ext}").rename(target)
            views[fmt] = LanePath(str(target))
        return views, metrics


@Step.factory.register()
class CheckElectricalRepair(Step):
    """Keep the post-fill reports available when a new layout needs a new plan."""

    id = "Project.CheckElectricalRepair"
    name = "Verify the electrical repair and extracted timing"
    inputs = [DesignFormat.SPEF, DesignFormat.NETLIST]
    outputs = []

    def run(self, state_in, **kwargs):
        try:
            check_electrical_repair(Path(self.step_dir).parent, state_in.metrics)
        except (OSError, ValueError, KeyError, IndexError, ArithmeticError) as exc:
            raise StepError(f"Electrical repair verification failed: {exc}") from exc
        info("Verified the sampled input delays and layout-specific repair. "
             "Setup, hold, slew, capacitance and fanout passed at all three corners.")
        return {}, {"project__electrical_repair__verified": 1}
