"""Replay a Day 21 pin capture in the cycle model and verify the ordered streams."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator.assembler import assemble
from emulator.host import Command, HostClient, HostEndpoint
from emulator.model import Machine
from emulator.stream_stress import (
    CONFIG, PAIRS, PERIOD, RESUME_PC, STREAM, WORDS, check_pins, check_status, last_words,
    missing_record, word,
)


def read_capture(log, *, gates=False):
    builds = [line for line in log.splitlines() if "iverilog -o " in line]
    if (len(builds) != 1 or ("-DGL_TEST" in builds[0]) != gates
            or ("gate_level_netlist.v" in builds[0]) != gates
            or ("src/mpe_system.v" in builds[0]) == gates):
        raise ValueError("Expected a fresh " + ("gate" if gates else "RTL") + " build")
    summaries = re.findall(r"TESTS=(\d+)\s+PASS=(\d+)\s+FAIL=(\d+)\s+SKIP=(\d+)", log)
    rows = [line.split("STREAM ", 1)[1] for line in log.splitlines() if "STREAM " in line]
    if (len(rows) != 1 or summaries != [("1", "1", "0", "0")]
            or log.count("concurrent_stress.concurrent_mailbox_pins passed") != 1):
        raise ValueError("Missing, duplicated or failing concurrent pin test")
    capture = json.loads(rows[0])
    fields = {"first", "host_commands", "status", "monitor", "sha256", "ticks",
              "stop1", "restart1", "stop0"}
    if (set(capture) != fields or capture["host_commands"] != 36
            or len(capture["status"]) != 2
            or not PERIOD <= capture["status"][0] < capture["status"][1] < STREAM - PERIOD
            or not STREAM + 11 < capture["stop1"] < capture["restart1"] < capture["stop0"]
            or not capture["stop0"] + 3 == capture["ticks"] <= STREAM + 100000
            or capture["monitor"] != missing_record(capture["first"]).hex()):
        raise ValueError("Invalid control timing, command count or monitor record")
    return capture


def check_queues(queues, tick):
    """Independently predict the contents after each simultaneous transfer."""
    pair, phase = divmod(tick, PERIOD)
    sent = 2 * pair + (phase >= 2) + (phase >= 6)
    received = 2 * pair + (phase >= 10) + (phase >= 22)
    for sender, queue in enumerate(queues):
        expected = [word(sender, n) for n in range(received, sent)]
        if queue != expected:
            raise AssertionError(f"FIFO {sender}, tick {tick}: {queue} != {expected}")


def replay(capture):
    # Use the observed control edges. The model host handles logical commands,
    # while the pin test checks all SPI framing and the actual control windows.
    machine = Machine()
    host = HostClient(HostEndpoint(machine))
    for core, role in enumerate(("tx", "rx")):
        path = ROOT / f"firmware/examples/stream_{role}.asm"
        host.transact(Command.CONFIG_PINS, core, payload=bytes([1 << core, 0]))
        host.load_program(core, assemble(path.read_text(encoding="utf-8")))
    host.transact(Command.CONFIG_MONITOR, payload=CONFIG)
    host.transact(Command.ARM_MONITOR, payload=b"\x01")
    host.transact(Command.START_BOTH, payload=bytes(4))

    # Six setup instructions, then the first PIN HIGH executes at index 13.
    first = capture["first"]
    machine.cycle = first - 13
    outputs, enables = bytearray(), bytearray()
    stop1, restart, stop0 = (capture[key] for key in ("stop1", "restart1", "stop0"))
    for tick in range(-13, stop0 + 1):
        if tick in capture["status"]:
            core = capture["status"].index(tick)
            check_status(core, host.transact(Command.STATUS, core).payload, first)
        if tick == stop1:
            host.transact(Command.STOP, 1)
        if tick == restart - 1:  # FETCH precedes the first visible PIN by one tick.
            if machine.mailboxes != [[word(0, WORDS), word(0, WORDS + 1)], []]:
                raise AssertionError("STOP lost the retained pair")
            host.transact(Command.START, 1, address=RESUME_PC)
        if tick == stop0:
            host.transact(Command.STOP, 0)
        pins = outputs[-3] if len(outputs) >= 3 else 0
        frame = machine.tick(pins)
        if tick >= -2:
            outputs.append(frame.output)
            enables.append(frame.oe)
        if 0 <= tick < STREAM:
            check_queues(machine.mailboxes, tick)
        if tick == STREAM + 11 and host.transact(Command.READ_MONITOR).payload != missing_record(first):
            raise AssertionError("Missing response was not recorded on the deadline")

    result = check_pins(outputs, enables, range(stop1, stop1 + 1),
                        range(restart, restart + 1), range(stop0, stop0 + 1))
    if any(capture[k] != v for k, v in result.items()):
        raise AssertionError("Model disagrees with the captured GPIO or control edges")
    if machine.mailbox_counts != (0, 0) or host.transact(Command.READ_MONITOR).payload.hex() != capture["monitor"]:
        raise AssertionError("Queued words remain or the first monitor record changed")
    for core in (0, 1):
        pair = last_words(1 - core)
        if (machine.cores[core].running or machine.cores[core].snapshot
                or host.transact(Command.READ_DATA, core, count=len(pair) // 2).payload != pair):
            raise AssertionError(f"Core {core} failed to halt cleanly with the expected data")
    return {
        "scope": "GPIO loopback and mailbox traffic under SPI control, RTL pins and cycle model",
        "clock_ns": 50,
        "steady_stream": {
            "pairs_per_direction": PAIRS, "period_ticks": PERIOD, "ticks": STREAM,
            "words_per_direction": WORDS, "bits_per_word": 16,
            "words_per_second_per_direction": WORDS * 20_000_000 // STREAM,
            "high_ticks": [8, 10], "response_delay_ticks": 8, "response_jitter_ticks": 0,
            "model_fifo_checks": 2 * STREAM,
        },
        "readback_little_endian": {"core0": last_words(1).hex(), "core1": last_words(0).hex()},
        "capture": capture,
        "timing": "first is absolute. Control edges and STATUS ticks are relative to first GPIO 0 rise.",
        "sha256_order": "Output bytes followed by enable bytes, from first enable to final STOP inclusive.",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rtl-log", type=Path, required=True)
    parser.add_argument("--gate-log", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "reports/local/day21/stream.json")
    args = parser.parse_args()
    capture = read_capture(args.rtl_log.read_text(encoding="utf-8"))
    if args.gate_log:
        gate = read_capture(args.gate_log.read_text(encoding="utf-8"), gates=True)
        if gate != capture:
            raise ValueError("RTL and gate captures differ")
        print("RTL and gate captures agree")
    result = replay(capture)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Matched {capture['ticks']} pin ticks and {WORDS} streamed words per direction")


if __name__ == "__main__":
    main()
