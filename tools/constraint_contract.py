"""Check the source timing budget. Actual slack requires a routed STA run."""
import json
from pathlib import Path
import re

if __package__:
    from .monitor_routed_timing import CORNERS, SRAM, TOP
else:
    from monitor_routed_timing import CORNERS, SRAM, TOP


ROOT = Path(__file__).resolve().parents[1]


def _unique_keys(pairs):
    # The template uses repeated "//" keys for documentation.
    result = {}
    for key, value in pairs:
        if key == "//":
            continue
        if key in result:
            raise ValueError(f"Duplicate src/config.json key {key}")
        result[key] = value
    return result


def _project_clock(root):
    # Only accept the template's simple project mapping and integer clock.
    info = (root / "info.yaml").read_text(encoding="utf-8")
    projects = re.split(r"""^(?:project|'project'|"project")[ \t]*:""", info, flags=re.M)
    if len(projects) != 2:
        raise ValueError("Expected one project mapping in info.yaml")
    section = re.split(r"^[^ \t\n#]", projects[1], maxsplit=1, flags=re.M)[0]
    clocks = re.findall(r"""^  (?:clock_hz|'clock_hz'|"clock_hz")[ \t]*:(.*)$""", section, re.M)
    if len(clocks) != 1 or not re.fullmatch(r"[ \t]+20000000(?:[ \t]+#.*)?[ \t]*", clocks[0]):
        raise ValueError("Expected project.clock_hz = 20000000 in info.yaml")
    if re.findall(r"^  top_module:[ \t]*(\S+)", section, re.M) != [f'"{TOP}"']:
        raise ValueError(f"Expected project.top_module = {TOP} in info.yaml")
    return int(clocks[0].split()[0])


def _check_ports(src):
    """Match the SDC selectors to the complete Tiny Tapeout top-level port list."""
    rtl = (src / "project.v").read_text(encoding="utf-8")
    rtl = re.sub(r"/\*.*?\*/|//[^\n]*", " ", rtl, flags=re.S)
    headers = re.findall(rf"\bmodule\s+{TOP}\s*\((.*?)\)\s*;", rtl, re.S)
    expected = ["input wire ena", "input wire rst_n", "input wire clk",
                "input wire [7:0] ui_in", "input wire [7:0] uio_in",
                "output wire [7:0] uo_out", "output wire [7:0] uio_out", "output wire [7:0] uio_oe"]
    if len(headers) != 1 or sorted(" ".join(p.split()) for p in headers[0].split(",")) != sorted(expected):
        raise ValueError("Review SDC port coverage for the changed src/project.v interface")


def _check_sdc(path, period):
    # Check the entire ordered script, including both clock modes. Matching
    # isolated commands would miss later overrides and Tcl control flow.
    fraction, uncertainty, transition, load = 0.20, 0.25, 0.15, 0.006
    early, late, fanout = 0.95, 1.05, 10
    driver = "sg13cmos5l_buf_4"
    expected = [
        "set sysclk [get_ports clk]",
        "create_clock -name clk -period $::env(CLOCK_PERIOD) $sysclk",
        "set clock [get_clocks clk]",
        "set inputs [get_ports {ena rst_n ui_in[*] uio_in[*]}]",
        f"set budget [expr {{{fraction:.2f} * $::env(CLOCK_PERIOD)}}]",
        "set_input_delay -clock $clock -max $budget $inputs",
        "set_input_delay -clock $clock -min 0 $inputs",
        "set_output_delay -clock $clock -max $budget [all_outputs]",
        "set_output_delay -clock $clock -min 0 [all_outputs]",
        f"set_driving_cell -lib_cell {driver} -pin X [all_inputs]",
        f"set_load {load} [all_outputs]",
        f"set_clock_uncertainty {uncertainty} $clock",
        f"set_clock_transition {transition} $clock",
        f"set_max_fanout {fanout} [current_design]",
        f"set_timing_derate -early {early}",
        f"set_timing_derate -late {late}",
        "if {[info exists ::env(OPENLANE_SDC_IDEAL_CLOCKS)] && $::env(OPENLANE_SDC_IDEAL_CLOCKS)} {",
        "unset_propagated_clock [all_clocks]",
        "} else {",
        "set_propagated_clock [all_clocks]",
        "}",
    ]
    index = 0
    for number, raw in enumerate(path.read_text(encoding="utf-8").split("\n"), 1):
        line = raw.strip(" \t")
        # A backslash at the end of a Tcl comment can swallow the next line.
        if not line or (line.startswith("#") and not line.endswith("\\") and not re.search("[{}]", line)):
            continue
        if index == len(expected) or line != expected[index]:
            wanted = expected[index] if index < len(expected) else "end of file"
            raise ValueError(f"src/mpe.sdc line {number}: expected {wanted}, got {line}")
        index += 1
    if index != len(expected):
        raise ValueError(f"src/mpe.sdc missing {expected[index]}")
    return {
        "input_delay_ns": {"min": 0, "max": period * fraction},
        "output_delay_ns": {"min": 0, "max": period * fraction},
        "nonclock_input_bits": 18, "output_bits": 24,
        "clock_uncertainty_ns": uncertainty, "clock_transition_ns": transition,
        "output_load_pf": load, "driving_cell": driver, "driving_pin": "X",
        "max_fanout": fanout, "timing_derate": {"early": early, "late": late},
        "timing_exceptions": [],
    }


def constraint_contract(root=ROOT):
    """Return the validated source settings or raise ValueError on a mismatch."""
    root = Path(root)
    src = root / "src"
    hz = _project_clock(root)
    config = json.loads((src / "config.json").read_bytes(), object_pairs_hook=_unique_keys)
    expected = {"CLOCK_PORT": "clk", "CLOCK_PERIOD": 1_000_000_000 // hz, "RUN_CTS": 1,
                "PL_RESIZER_HOLD_SLACK_MARGIN": 0.1, "GRT_RESIZER_HOLD_SLACK_MARGIN": 0.05,
                "PNR_SDC_FILE": "dir::mpe.sdc", "SIGNOFF_SDC_FILE": "dir::mpe.sdc"}
    for key, value in expected.items():
        if not isinstance(config, dict) or config.get(key) != value:
            raise ValueError(f"Expected src/config.json {key} = {value}")
    if any(key.startswith(("pdk::", "scl::")) for key in config):
        raise ValueError("Review conditional configuration overrides before using the timing budget")
    macros = config.get("MACROS")
    if not isinstance(macros, dict) or list(macros) != [SRAM] or not isinstance(macros[SRAM], dict):
        raise ValueError(f"Expected only the {SRAM} SRAM macro")
    instances = macros[SRAM].get("instances")
    banks = [f"system_i.engines.memory.bank{i}.sram" for i in range(2)]
    if not isinstance(instances, dict) or sorted(instances) != banks:
        raise ValueError("Expected the two SRAM instances in bank0 and bank1")
    libs = {f"nom_{logic}": [f"pdk_dir::libs.ref/sg13cmos5l_sram/lib/{SRAM}_{sram}.lib"]
            for logic, _, sram in CORNERS}
    corners = config.get("STA_CORNERS", list(libs))
    if not isinstance(corners, list) or len(corners) != len(libs) or not all(c in corners for c in libs):
        raise ValueError("STA_CORNERS must cover the same three SRAM corners")
    if macros[SRAM].get("lib") != libs:
        raise ValueError("Expected all three SRAM Liberty mappings including the -55 C fast proxy")
    _check_ports(src)
    period = config["CLOCK_PERIOD"]
    return {
        "clock_hz": hz, "clock_port": config["CLOCK_PORT"], "period_ns": period,
        "sdc_file": "src/mpe.sdc", **_check_sdc(src / "mpe.sdc", period),
        "hold_repair_margin_ns": {"placement": config["PL_RESIZER_HOLD_SLACK_MARGIN"],
                                  "global_routing": config["GRT_RESIZER_HOLD_SLACK_MARGIN"]},
        "sram_instances": banks, "sram_liberty": libs,
        "fast_sram_proxy": {"standard_cell_c": -40, "sram_c": -55},
    }
