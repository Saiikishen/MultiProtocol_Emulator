"""Run a batch of two-core mailbox programs through the functional IHP SRAMs."""
from pathlib import Path
import re
import subprocess

from tools.fetch_sram_models import DEFAULT_DIRECTORY, FILES, ROOT, fetch_models


def _vectors(cases):
    if not cases:
        raise ValueError("Expected at least one mailbox timing case")
    rows = [str(len(cases))]
    for name, (left, right, limit) in cases.items():
        if type(limit) is not int or not 2 <= limit <= 0x7fffffff:
            raise ValueError(f"Invalid tick limit for {name}")
        rows.append(f"{len(left)} {len(right)} {limit}")
        for words in (left, right):
            if not 1 <= len(words) <= 256 or any(type(w) is not int or not 0 <= w <= 0xffffffff for w in words):
                raise ValueError(f"Invalid image for {name}")
            rows.extend(f"{word:08x}" for word in words)
    return "\n".join(rows) + "\n"


def _events(log, cases):
    """Reject truncated runs, unknown data, duplicate retirements and missing HALTs."""
    lines = iter(log.splitlines())
    results = {}
    for index, (name, (_, _, limit)) in enumerate(cases.items()):
        halted = set()
        events = []
        for line in lines:
            if line == f"END {index}":
                break
            match = re.fullmatch(r"(\d+) ([01]) (send|recv|timeout_send|timeout_recv|halt) (\d+)", line)
            if not match:
                raise ValueError(f"Unexpected mailbox output for {name}: {line}")
            tick, core, kind, value = match.groups()
            tick, core, value = int(tick), int(core), int(value)
            if (not 2 <= tick <= limit or core in halted or value > 0xffff
                    or (kind not in ("send", "recv") and value)
                    or (events and (tick, core) <= events[-1][:2])):
                raise ValueError(f"Invalid event for {name}: {line}")
            if kind == "halt":
                halted.add(core)
            events.append((tick, core, kind, value))
        else:
            raise ValueError(f"Missing end of mailbox case {name}")
        if halted != {0, 1}:
            raise ValueError(f"Missing HALT for {name}")
        results[name] = events
    if list(lines) != ["MAILBOX_TIMING_PASS"]:
        raise ValueError("Missing clean mailbox timing summary")
    return results


def run_rtl(cases, output_dir, offline=True):
    """Map names to (tick, core, kind, value) events. START_BOTH is tick zero.

    Each input is (core0_words, core1_words, inclusive_tick_limit). Both engines
    start at PC 0, own their respective GPIO bits and see constant zero inputs.
    Use self-contained images. The reset between cases does not clear SRAM.
    """
    output = Path(output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    (output / "mailbox_cases.txt").write_text(_vectors(cases), encoding="ascii", newline="\n")
    fetch_models(offline=offline)
    rtl = ("mpe_core", "mpe_dual_core", "mpe_core_memory", "mpe_dual_memory")
    subprocess.run(["iverilog", "-g2012", "-Wall", "-DFUNCTIONAL", "-s", "tb_mailbox_timing",
                    "-o", "mailbox.vvp", *(ROOT / f"src/{name}.v" for name in rtl),
                    *(DEFAULT_DIRECTORY / name for name in FILES), ROOT / "test/core/tb_mailbox_timing.v"],
                   cwd=output, check=True, timeout=60)
    sim = subprocess.run(["vvp", "-n", "mailbox.vvp"], cwd=output, timeout=300,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    (output / "mailbox.log").write_text(sim.stdout, encoding="utf-8", newline="\n")
    if sim.returncode:
        raise RuntimeError(f"Mailbox simulation failed in {output}:\n{sim.stdout[-600:]}")
    return _events(sim.stdout, cases)
