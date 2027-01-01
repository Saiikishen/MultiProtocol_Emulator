"""Run the digital regression with fresh logs and isolated simulation and formal controls."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.compare_monitor_pins import collect
from tools.fetch_sram_models import FILES, DEFAULT_DIRECTORY, fetch_models
from tools.regression_manifest import COCOTB_SEED, REPORT, manifest
from tools.run_routed_gates import TESTS, stage_inputs

PIN_SUITES = {
    "try_handshake": ("request_ack",),
    "benchmark_wait": ("compare_wait_pins",),
    "concurrent_stress": ("concurrent_mailbox_pins",),
    "fault_recovery": ("fault_recovery_pins",),
    "host_driver": ("reload_pins",),
    "host_timing": ("measure_spi_host",),
    "test": TESTS,
}
MISMATCH = "Expected 20 ticks, measured 19"
FAILURES = {
    "short_wait": ("AssertionError", MISMATCH),
    "no_ready": ("AssertionError", "No READY for CONFIG_PINS"),
    "unknown_miso": ("ValueError", "Can't convert LogicArray to int: it contains non-0/1 values"),
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def check_xml(path, module, *, fault=None):
    """An unrelated failure or a skipped testcase is never a valid negative control."""
    xml = ET.parse(path)
    seeds = xml.findall(".//property[@name='random_seed']")
    cases = xml.findall(".//testcase")
    if len(seeds) != 1 or seeds[0].get("value") != str(COCOTB_SEED):
        raise ValueError(f"{path}: missing or unexpected simulation seed")
    if sorted((c.get("classname", ""), c.get("name", "")) for c in cases) != sorted(
            (module, name) for name in PIN_SUITES[module]):
        raise ValueError(f"{path}: incomplete or unexpected test list")
    if fault:
        kind, message = FAILURES[fault]
        failure = cases[0].find("failure")
        if (module != "try_handshake" or len(cases[0]) != 1 or failure is None
                or failure.get("error_type") != kind
                or failure.get("error_msg", "").partition("\n")[0] != message):
            raise ValueError(f"{path}: expected {kind} for {fault}")
    elif any(len(case) or not float(case.get("sim_time_ns", "0")) > 0 for case in cases):
        raise ValueError(f"{path}: skipped, empty or failing pin test")


def execute(args, log, *, cwd=ROOT, negative=False):
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "COCOTB_RANDOM_SEED": str(COCOTB_SEED)}
    for key in ("COCOTB_TEST_FILTER", "COCOTB_TESTCASE", "TESTCASE", "GATES", "PYTHONOPTIMIZE",
                "COCOTB_TEST_MODULES", "COCOTB_RESULTS_FILE", "MAKEFLAGS"):
        env.pop(key, None)
    print(log.name, flush=True)
    with log.open("x", encoding="utf-8") as stream:
        proc = subprocess.run(args, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT, env=env, timeout=900)
    if (proc.returncode != 0) != negative or proc.returncode < 0:
        tail = log.read_text(encoding="utf-8", errors="replace")[-1400:]
        raise RuntimeError(f"Unexpected exit {proc.returncode} for {log}\n{tail}")
    return proc.returncode


def pins(root, out, module, *, fault=None):
    name = fault or module
    xml = out / f"{name}.xml"
    relative = Path("..") / xml.relative_to(root)
    args = ["make", "-C", "test", "PWD=.", "OFFLINE=yes", f"COCOTB_TEST_MODULES={module}",
            f"COCOTB_RESULTS_FILE={relative}", f"SIM_BUILD={relative.parent}/build-{name}"]
    code = execute(args, out / f"{name}.log", cwd=root, negative=bool(fault))
    check_xml(xml, module, fault=fault)
    return code


def negative_control(out, fault):
    # Inject one fault per temporary copy. Never edit the actual firmware or RTL.
    with tempfile.TemporaryDirectory(prefix="mpe-control-") as folder:
        temp = Path(folder)
        inputs = ["info.yaml", "test/Makefile", "test/tb.v", "test/test.py", "test/try_handshake.py",
                  "tools/fetch_sram_models.py", "tools/report_memory.py", "firmware/examples/request_ack.asm"]
        inputs += [p.relative_to(ROOT) for pattern in ("src/*.v", "emulator/*.py") for p in ROOT.glob(pattern)]
        inputs += [(DEFAULT_DIRECTORY / name).relative_to(ROOT) for name in FILES]
        stage_inputs(temp, inputs)
        if fault == "short_wait":
            path = temp / "firmware/examples/request_ack.asm"
            before, after = "WAIT 1, HIGH, 16", "WAIT 1, HIGH, 15"
        else:
            path = temp / "test/tb.v"
            force = {"no_ready": "uo_out[1] = 1'b0", "unknown_miso": "uo_out[0] = 1'bx"}[fault]
            before, after = "endmodule", f"initial force {force};\nendmodule"
        source = path.read_text(encoding="utf-8")
        if source.count(before) != 1:
            raise ValueError(f"Review the {fault} control in {path}")
        path.write_text(source.replace(before, after), encoding="utf-8")
        try:
            code = pins(temp, temp, "try_handshake", fault=fault)
        finally:
            for file in temp.glob(f"{fault}.*"):
                shutil.copyfile(file, out / file.name)
    return {"expected_failure": FAILURES[fault][1], "make_exit": code}


def python_suite(out):
    log = out / "python.log"
    execute([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], log)
    summary = re.search(r"^Ran ([1-9]\d*) tests in .+?\n\nOK\s*\Z", log.read_text(encoding="utf-8"), re.M)
    if not summary:
        raise ValueError("Expected a complete, nonempty unittest run without skips")
    return int(summary[1])


def tool(out, name, *args, label=None):
    execute([sys.executable, f"tools/{name}.py", *args], out / f"{label or name}.log")


def capacity_check(out, rtl=False):
    if rtl:
        tool(out, "run_capacity_rtl", "--offline", "--output", out / "capacity")
        result = out / "capacity/capacity_rtl.json"
    else:
        result = out / "capacity.json"
        tool(out, "check_capacity", "--output", result)
    saved = ROOT / "reports" / f"day24_{result.name}"
    if result.read_bytes() != saved.read_bytes():
        raise ValueError(f"Capacity check differs from {saved.name}")
    return read(result)


def demos(out):
    tool(out, "report_model", "--output", out / "model.json")
    tool(out, "report_memory", "--model-report", out / "model.json", "--output", out / "memory.json")
    tool(out, "run_host_demo", "--output", out / "host_demo.json")
    tool(out, "run_monitor_demo", "--output", out / "monitor.json")
    tool(out, "run_uart_demo", "--output-dir", out / "uart")
    tool(out, "run_i2c_demo", "--output-dir", out / "i2c")
    for mode in range(4):
        tool(out, "run_spi_demo", "--mode", str(mode), "--output-dir", out / f"spi{mode}", label=f"spi{mode}")
    return {name: read(out / name / "result.json")
            for name in ("uart", "spi0", "spi1", "spi2", "spi3", "i2c")}


def digital(out):
    execute(["make", "-C", "test", "PWD=.", "lint"], out / "lint.log")
    results = {}
    for suite in ("memory", "core", "host"):
        tool(out, f"run_{suite}_rtl", "--offline", "--output-dir", out / suite)
        data = read(out / suite / f"{suite}_rtl.json")
        groups = {suite: "simulation"}
        if suite == "host":
            groups["controller_faults"] = "controller_faults"
        for label, key in groups.items():
            checks = data[key]
            results[label] = {k: checks[k] for k in ("case_count", "assertion_checks")}
    cases = capacity_check(out, rtl=True)["passed"]
    results["capacity"] = {"case_count": len(cases),
                           "rejected_lengths": sum(c["expected"] == "reject" for c in cases)}
    tool(out, "run_timing_rules", "--output", out / "timing.json")
    timing = read(out / "timing.json")["simulation"]
    results["timing"] = {"case_count": sum(timing["cases"].values()), "rows": timing["rows_including_reset"]}
    waits = out / "wait_bounds.json"
    tool(out, "run_wait_bounds", "--output", waits)
    if waits.read_bytes() != (ROOT / "reports/day26_wait_bounds.json").read_bytes():
        raise ValueError("Wait boundary results differ from Day 26")
    data = read(waits)
    results["wait_bounds"] = {k: data[k] for k in ("case_count", "max_timeout_cases", "immediate_cases")}
    mailbox = out / "mailbox.json"
    tool(out, "mailbox_timing", "--offline", "--output", mailbox)
    if mailbox.read_bytes() != (ROOT / "reports/day28_mailbox_timing.json").read_bytes():
        raise ValueError("Mailbox timing differs from Day 28")
    timing = read(mailbox)
    results["mailbox_timing"] = {k: timing[k] for k in ("case_count", "events", "events_sha256")}
    return results


def formal(out):
    tool(out, "run_formal", "--output-dir", out / "formal")
    return read(out / "formal/summary.json")


def pin_checks(out):
    for module in PIN_SUITES:
        pins(ROOT, out, module)
    driver_log = (out / "host_driver.log").read_text(encoding="utf-8")
    observations = re.findall(r"HOST_DRIVER (\{.*\})$", driver_log, re.M)
    if len(observations) != 1:
        raise ValueError("Missing or duplicate host driver observation")
    comparisons = collect([(out / "test.log").read_text(encoding="utf-8")], gates=False)
    saved = read(ROOT / "reports/day19_monitor_isolation.json")["trace_comparison"]["comparisons"]
    if comparisons != saved:
        raise ValueError("GPIO monitor observations differ from Day 19")
    for module, checker, reference in [
        ("benchmark_wait", "run_wait_benchmark", "day20_wait_benchmark"),
        ("concurrent_stress", "check_stream", "day21_stream"),
        ("fault_recovery", "check_recovery", "day22_recovery"),
        ("host_timing", "host_timing", "day28_host_timing"),
    ]:
        result = out / f"{module}.json"
        # A checker can share its module's name. Keep its output separate from the raw pin log.
        tool(out, checker, "--rtl-log", out / f"{module}.log", "--output", result, label=f"verify_{module}")
        if result.read_bytes() != (ROOT / f"reports/{reference}.json").read_bytes():
            raise ValueError(f"{module} differs from {reference}")
    return {"passed": [case for names in PIN_SUITES.values() for case in names],
            "host_driver": json.loads(observations[0]),
            "monitor_comparisons": len(comparisons),
            "samples": sum(item["samples"] for item in comparisons.values()),
            "matched_reports": ["day19_monitor_isolation", "day20_wait_benchmark",
                                "day21_stream", "day22_recovery", "day28_host_timing"]}


def demo_results(out, images):
    summaries = {}
    for name, result in demos(out).items():
        summaries[name] = {key: result[key] for key in ("tx_hex", "rx_hex", "program_words")}
        filenames = {"uart_tx": "tx_program.hex", "uart_rx": "rx_program.hex"} if name == "uart" else {
            name.replace("spi", "spi_mode"): "program.hex"}
        for program, file in filenames.items():
            words = (out / name / file).read_text(encoding="ascii").splitlines()
            data = b"".join(int(word, 16).to_bytes(4, "little") for word in words)
            if sha256(data).hexdigest() != images[program]["sha256"]:
                raise ValueError(f"Exported {program} differs from the candidate image")
    return summaries


def fingerprint():
    """Identify the tested source, including uncommitted changes, without a self-referential report."""
    patterns = ("info.yaml", "src/*.v", "emulator/*.py", "firmware/*/*.asm*", "tools/*.py",
                "tests/*.py", "test/*.py", "test/Makefile", "test/requirements.txt", "firmware/host/*.json",
                "test/tb.v", "test/*/*.v", "test/*/*.vh", "test/*/*.ys", "test/*/*.json",
                "reports/day19_monitor_isolation.json", "reports/day20_wait_benchmark.json",
                "reports/day21_stream.json", "reports/day22_recovery.json", "reports/day23_manifest.json",
                "reports/day24_capacity.json", "reports/day24_capacity_rtl.json",
                "reports/day26_wait_bounds.json", "reports/day27_constraints.json",
                "reports/day28_mailbox_timing.json", "reports/day28_host_timing.json",
                "reports/day28_protocol_timing.json",
                "src/config.json", "src/mpe.sdc", "tools/constraint_paths.tcl")
    files = {p.relative_to(ROOT).as_posix(): sha256(p.read_bytes()).hexdigest()
             for pattern in patterns for p in ROOT.glob(pattern)}
    return sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def regression(out, offline):
    from concurrent.futures import ThreadPoolExecutor
    from importlib.metadata import version

    digest = fingerprint()
    candidate = manifest()
    if candidate != read(REPORT):
        raise ValueError("Firmware or seeds differ from reports/day23_manifest.json")
    budget = out / "constraints.json"
    tool(out, "check_timing", "--output", budget)
    if budget.read_bytes() != (ROOT / "reports/day27_constraints.json").read_bytes():
        raise ValueError("Source timing budget differs from Day 27")
    models = fetch_models(offline=offline)
    controls = {fault: negative_control(out, fault) for fault in FAILURES}
    # Keep the make invocations serial because they share the waveform file.
    with ThreadPoolExecutor(max_workers=4) as pool:
        wrappers = pool.submit(pin_checks, out)
        rtl = pool.submit(digital, out)
        checks = pool.submit(formal, out)
        count = python_suite(out)
        demos_run = demo_results(out, candidate["generated"])
        capacity = capacity_check(out)
        digital_run, proofs = rtl.result(), checks.result()
        pin_run = wrappers.result()
    if digest != fingerprint():
        raise ValueError("Regression inputs changed during the run")
    versions = read(out / "core/core_rtl.json")["tools"]
    return {
        "scope": "Local digital regression with functional SRAM models. No GDS, SDF or board measurements.",
        "status": "pass", "source_sha256": digest,
        "timing_contract_sha256": sha256(budget.read_bytes()).hexdigest(),
        "manifest_sha256": sha256(REPORT.read_bytes()).hexdigest(), "sram_revision": models["revision"],
        "tools": {"python": platform.python_version(), "cocotb": version("cocotb"), **versions},
        "negative_controls": controls, "python_tests": count, "rtl": digital_run, "verilator_lint": "pass",
        "capacity": {"profiles_checked": capacity["program_capacity"]["profiles_checked"],
                     "largest_image": capacity["program_capacity"]["largest_image"],
                     "rejected_lengths": capacity["rejected_counts"]["cases"]},
        "monitor": {k: v for k, v in read(out / "monitor.json").items() if k not in ("scope", "cases")},
        "formal": proofs["proofs"], "formal_negative_controls": proofs["negative_controls"],
        "pins": pin_run, "demos": demos_run,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Require the two previously cached SRAM views")
    args = parser.parse_args()
    parent = ROOT / "reports/local"
    parent.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="regression-", dir=parent))
    print(f"Regression directory: {out}", flush=True)
    result = regression(out, args.offline)
    report = out / "summary.json"
    report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"PASS: {report}")


if __name__ == "__main__":
    main()
