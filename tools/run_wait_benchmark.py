"""Measure the three assembled GPIO wait programs and optionally check pin-test logs."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator.assembler import assemble
from emulator.isa import Opcode, decode
from emulator.model import Machine
from emulator.wait_benchmark import (
    CASES, DEADLINE, PEER, PERIOD, WIDTHS, Trace, check_trace, detect, expected, source, trace_digest,
)


def standalone(method):
    """Observe instruction samples directly, including each stalled WAIT tick."""
    words = assemble(source(method))
    ops = [decode(word).op for word in words]
    machine = Machine()
    machine.configure_pins(0, 1)
    machine.load(0, words)
    core = machine.cores[0]
    rows = []
    for offset, width in CASES:
        machine.acknowledge(0)
        machine.start(0)
        start = machine.cycle
        first = None
        samples, outputs = [], []
        while core.running and machine.cycle - start < DEADLINE + 32:
            sampling = (core.phase in ("EXEC", "WAIT") and ops[core.pc] in (Opcode.IN, Opcode.WAIT))
            if sampling and first is None:
                first = machine.cycle
            tick = machine.cycle - first if first is not None else -1
            if sampling:
                samples.append(tick)
            high = offset is not None and offset <= tick < offset + width
            frame = machine.tick(0x7f | (0x80 if high else 0))
            if frame.oe:
                outputs.append((bool(frame.output), tick))
        hit = detect(method, offset, width)
        end = DEADLINE if hit is None else hit
        if core.running or samples != list(range(0, end + 1, PERIOD[method])):
            raise AssertionError(f"{method} onset {offset}, width {width}: bad samples {samples}")
        if (len(outputs) != 2 or outputs[0][0] != (hit is not None)
                or outputs[1] != (outputs[0][0], outputs[0][1] + 1)):
            raise AssertionError(f"{method} onset {offset}, width {width}: {outputs}")
        if method == "wait" and hit is None:
            record = core.snapshot
            if not record or record.cause != "WAIT_TIMEOUT" or record.timestamp != first + DEADLINE:
                raise AssertionError(f"Bad timeout record {record}")
        elif core.snapshot:
            raise AssertionError(f"Unexpected snapshot {core.snapshot}")
        rows.append((outputs[0], samples[-1]))
    return rows


def model_batch(method, busy):
    """Drive the same synchronized input schedule as the external pin test."""
    machine = Machine()
    machine.configure_pins(0, 3)
    machine.load(0, assemble(source(method, batch=True)))
    machine.start(0)
    if busy:
        machine.configure_pins(1, 4)
        machine.load(1, assemble(PEER))
        machine.start(1)
    for _ in range(16):
        frame = machine.tick(0)
        if frame.oe & 2:
            break
    else:
        raise AssertionError("Missing first marker")
    inputs = expected(method, busy).inputs
    enables, outputs = bytearray([frame.oe]), bytearray([frame.output])
    for pins in inputs[1:]:
        frame = machine.tick(pins)
        enables.append(frame.oe)
        outputs.append(frame.output)
    if machine.cores[0].running:
        raise AssertionError("Batch did not halt")
    return Trace(inputs, bytes(enables), bytes(outputs))


def stats(values):
    return {"min": min(values), "mean": sum(values) / len(values), "max": max(values),
            "peak_to_peak": max(values) - min(values)}


def measure(method):
    rows = standalone(method)
    digests = {}
    for busy in (False, True):
        trace = model_batch(method, busy)
        if check_trace(method, busy, trace) != [output for output, _ in rows]:
            raise AssertionError(f"{method}: standalone and batch outcomes differ")
        digests["busy" if busy else "idle"] = trace_digest(trace)
    widths = {}
    for width in WIDTHS:
        detected, responded = [], []
        for (offset, duration), ((hit, response), sample) in zip(CASES, rows, strict=True):
            if duration == width and offset is not None and offset < DEADLINE and hit:
                detected.append(sample - offset)
                responded.append(response - offset)
        widths[str(width)] = {
            "hits": len(detected), "misses": DEADLINE - len(detected),
            "detection_ticks": stats(detected), "response_ticks": stats(responded),
        }
    boundaries = {}
    for name, ((hit, response), sample) in zip(("tie", "late", "absent"), rows[-3:], strict=True):
        boundaries[name] = {"hit": hit, "last_sample_tick": sample, "output_tick": response}
    return {
        "standalone_words": len(assemble(source(method))),
        "batch_words": len(assemble(source(method, batch=True))),
        "sample_period_ticks": PERIOD[method],
        "pulse_width_ticks": widths, "boundary_probes": boundaries,
        "ticks_per_batch": len(trace.inputs), "trace_sha256": digests,
    }


def report():
    return {
        "scope": "Cycle model. GPIO 7 HIGH, synchronized inputs, ticks relative to first sample.",
        "deadline_inclusive": DEADLINE, "onset_range_inclusive": [0, DEADLINE - 1],
        "latency_basis": "Hits only, from synchronized onset to sample or GPIO 0 enable.",
        "trials_per_batch": len(CASES), "peer_words": len(assemble(PEER)),
        "trace_order": "Synchronized stimulus, GPIO enables, GPIO output. One byte per tick per field.",
        "methods": {method: measure(method) for method in PERIOD},
    }


def check_log(data, log, *, gates=False):
    """Require one successful cocotb run and all six model-matched trace hashes."""
    builds = [line for line in log.splitlines() if "iverilog -o " in line]
    if (len(builds) != 1 or ("-DGL_TEST" in builds[0]) != gates
            or ("gate_level_netlist.v" in builds[0]) != gates
            or ("src/mpe_system.v" in builds[0]) == gates):
        raise ValueError("Expected one fresh " + ("gate" if gates else "RTL") + " build")
    actual = [line.split("BENCH ", 1)[1].strip() for line in log.splitlines() if "BENCH " in line]
    wanted = [f"{method} busy={busy} trials={data['trials_per_batch']} "
              f"ticks={item['ticks_per_batch']} sha256={item['trace_sha256'][mode]}"
              for method, item in data["methods"].items() for busy, mode in enumerate(("idle", "busy"))]
    summaries = re.findall(r"TESTS=(\d+)\s+PASS=(\d+)\s+FAIL=(\d+)\s+SKIP=(\d+)", log)
    if (actual != wanted or log.count("benchmark_wait.compare_wait_pins passed") != 1
            or summaries != [("1", "1", "0", "0")]):
        raise ValueError("Incomplete or mismatched wait benchmark log")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "reports/local/wait_benchmark.json")
    parser.add_argument("--rtl-log", type=Path)
    parser.add_argument("--gate-log", type=Path)
    parser.add_argument("--program-dir", type=Path, help="Export the three standalone assembly sources")
    args = parser.parse_args()
    data = report()
    for path, gates in ((args.rtl_log, False), (args.gate_log, True)):
        if path:
            check_log(data, path.read_text(encoding="utf-8", errors="replace"), gates=gates)
            print(f"All six traces match {path}")
    if args.program_dir:
        args.program_dir.mkdir(parents=True, exist_ok=True)
        for method in PERIOD:
            (args.program_dir / f"{method}.asm").write_text(source(method), encoding="utf-8")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"{len(CASES)} trials per method and peer state. See {args.output}")


if __name__ == "__main__":
    main()
