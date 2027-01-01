"""Measure complete SPI driver calls in wrapper RTL or verify an existing pin log."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.pin_capture import pin_capture


CLOCK_HZ = 20_000_000
# Core 1 executes four instructions + SLEEP 8, or six + SLEEP 0/16.
PERIOD = {"idle": 0, "peer_only": 16, "balanced": 12, "uneven": 28}


def burst(rows, command, rejected):
    """Check SPI framing and turn the exact wire intervals into a useful payload rate."""
    request = 43 if command == "WRITE_DATA" else 11
    payload = 0 if rejected else (24 if command == "STATUS" else 32)
    status = "CORE_RUNNING" if rejected else "OK"
    lengths, gaps = [], []
    for op, result, request_bits, fetch_bits, gap, ticks in rows:
        if (op, result, request_bits, fetch_bits) != (command, status, request * 8, 320):
            raise ValueError(f"Unexpected {command} request, result or fetch")
        # Eight ticks for driver idle, each of two final SCK holds and final idle.
        # The observed CS-high gap includes any extra READY polling delay.
        if (type(gap) is not int or not 8 <= gap <= 512 * 8 or gap % 8 or type(ticks) is not int
                or ticks != 16 * (request_bits + fetch_bits) + 32 + gap):
            raise ValueError(f"Inconsistent {command} wire time")
        lengths.append(ticks)
        gaps.append(gap)
    elapsed = sum(lengths)
    return {
        "result": status, "commands": len(rows), "request_bytes": request,
        "min_submit_to_fetch_ticks": min(gaps), "max_submit_to_fetch_ticks": max(gaps),
        "min_call_ticks": min(lengths), "max_call_ticks": max(lengths),
        "jitter_ticks": max(lengths) - min(lengths), "burst_ticks": elapsed,
        "commands_per_second": round(CLOCK_HZ * len(rows) / elapsed, 3),
        "useful_bytes_per_second": round(CLOCK_HZ * len(rows) * payload / elapsed, 3),
    }


def summarize(capture):
    if set(capture) != set(PERIOD):
        raise ValueError("Incomplete host workloads")
    cases = {}
    for case, period in PERIOD.items():
        sample = capture[case]
        rows, stamps = sample["rows"], sample["timestamps"]
        if (len(rows) != 12 or len(stamps) != 6
                or any(type(t) is not int or not 0 <= t < 2**32 for t in stamps)):
            raise ValueError(f"Incomplete {case} burst")
        rejected = case in ("balanced", "uneven")
        groups = {"STATUS": burst(rows[:6], "STATUS", False),
                  "WRITE_DATA": burst(rows[6:9], "WRITE_DATA", rejected),
                  "READ_DATA": burst(rows[9:], "READ_DATA", rejected)}
        # Back-to-back driver calls must reproduce the chip's own STATUS timestamp spacing.
        if any((b - a) % 2**32 != row[-1] for a, b, row in zip(stamps, stamps[1:], rows)):
            raise ValueError(f"Incorrect STATUS spacing for {case}")
        duration = sum(group["burst_ticks"] for group in groups.values())
        rises = sample["rises"]
        if (type(rises) is not int or sample["periods"] != ([period] if period else [])
                or (abs(rises * period - duration) >= period if period else rises != 0)):
            raise ValueError(f"Missing or perturbed peer pulse train for {case}")
        cases[case] = {"elapsed_ticks": duration, "peer_period_ticks": period,
                       "peer_rises": rises,
                       "inferred_mailbox_word_pairs_per_second": round(CLOCK_HZ / period, 3) if rejected else 0,
                       "bursts": groups}
    if any(case["bursts"]["STATUS"] != cases["idle"]["bursts"]["STATUS"] for case in cases.values()):
        raise ValueError("STATUS timing changed with peer activity")
    if cases["idle"]["bursts"] != cases["peer_only"]["bursts"]:
        raise ValueError("Active peer changed stopped-target timing")
    if cases["balanced"]["bursts"] != cases["uneven"]["bursts"]:
        raise ValueError("Slower peer changed running-target timing")
    return {
        "scope": "Simulated wrapper pins, SpiHost with fixed GPIO delay, target core 0.",
        "clock_hz": CLOCK_HZ, "sck_hz": CLOCK_HZ // 16, "fetch_bytes": 40, "cases": cases,
    }


def simulate(offline):
    from tools.fetch_sram_models import DEFAULT_DIRECTORY, FILES, fetch_models
    from tools.run_regression import execute, stage_inputs

    fetch_models(offline=offline)
    parent = ROOT / "reports/local/day28-host"
    parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="run-", dir=parent))
    files = ["info.yaml", "test/Makefile", "test/tb.v", "test/host_driver.py", "test/host_timing.py",
             "tools/spi_host.py", "tools/mpe_host.py", "tools/linux_gpio.py",
             "tools/fetch_sram_models.py", "tools/report_memory.py"]
    files += [p.relative_to(ROOT) for pattern in ("emulator/*.py", "src/*.v") for p in ROOT.glob(pattern)]
    files += [(DEFAULT_DIRECTORY / name).relative_to(ROOT) for name in FILES]
    stage_inputs(stage, files)
    log = stage / "host_timing.log"
    print(f"Host timing log: {log}", flush=True)
    execute(["make", "-C", "test", "PWD=.", "OFFLINE=yes", "COCOTB_TEST_MODULES=host_timing"],
            log, cwd=stage)
    return log


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--rtl-log", type=Path)
    source.add_argument("--offline", action="store_true")
    parser.add_argument("--output", type=Path, default=ROOT / "reports/local/day28-host/timing.json")
    args = parser.parse_args()
    log = args.rtl_log or simulate(args.offline)
    capture = pin_capture(log.read_text(encoding="utf-8"), "HOST_TIMING", "host_timing.measure_spi_host")
    report = summarize(capture)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Verified 48 SPI calls across four workloads. Report saved to {args.output}")


if __name__ == "__main__":
    main()
