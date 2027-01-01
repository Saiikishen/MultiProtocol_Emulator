"""Measure two-slot FIFO service under fixed, skewed and delayed firmware schedules."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator.assembler import assemble
from emulator.isa import decode, Opcode
from emulator.model import Machine
from emulator.stream_stress import PAIRS, PERIOD, WORDS, word

HZ = 20_000_000


@dataclass(frozen=True)
class Trial:
    images: tuple
    words: int                    # target per active direction
    block: int                    # omit the first block when computing sustained rates
    duplex: bool = False
    pattern: bool = False         # four preloaded registers, no per-word arithmetic
    max_ticks: int = 15_000


def baseline():
    """Keep the original first 26 instructions and skip the intentional restart experiment."""
    images = []
    for role in ("tx", "rx"):
        image = assemble((ROOT / f"firmware/examples/stream_{role}.asm").read_text(encoding="utf-8"))
        image[26] = assemble("HALT")[0]
        images.append(image)
    return Trial(tuple(images), WORDS, 2, duplex=True, max_ticks=PAIRS * PERIOD + 32)


def burst(duplex, skew=0):
    """A 64-word unrolled block. Loop bookkeeping adds four ticks between blocks."""
    images = []
    for core in (0, 1):
        lines = [f"LDI R{i}, {word(core, i)}" for i in range(4)]
        lines += ["LDI R4, 32", "block:"]
        for i in range(64):
            if duplex or core == 0:
                lines.append(f"SEND R{i % 4}, 255")
            if duplex or core == 1:
                lines.append("RECV R6, 255")
            if core == 1 and skew:
                lines.append(f"SLEEP {skew - 2}")
        lines += ["ADDI R4, -1", "JNZ R4, block", "HALT"]
        images.append(assemble("\n".join(lines)))
    return Trial(tuple(images), 2048, 64, duplex, pattern=True, max_ticks=30_000)


def paced(tx, rx, *, start_tx=0, start_rx=0, deadline=32, blocks=8):
    """Periods include JTO and sequence generation. One extra SLEEP costs at least two ticks."""
    if tx not in (6, 8, 12, 20) or rx < 6:
        raise ValueError("Unsupported producer or consumer period")
    images = []
    for core, delay in enumerate((start_tx, start_rx)):
        lines = [f"SLEEP {delay}", f"LDI R0, {word(0, 0)}", f"LDI R4, {blocks}", "block:"]
        if core:
            body = [f"RECV R6, {deadline}", "JTO done", f"SLEEP {rx - 6}"]
        else:
            body = [f"SEND R0, {deadline}", "JTO done", "ADDI R0, 257"]
            if tx > 6:
                body.append(f"SLEEP {tx - 8}")
        lines += body * 32 + ["ADDI R4, -1", "JNZ R4, block", "done: HALT"]
        images.append(assemble("\n".join(lines)))
    return Trial(tuple(images), 32 * blocks, 32)


def both_full():
    images = []
    for core in (0, 1):
        lines = [f"LDI R0, {word(core, 0)}"] + ["SEND R0, 8", "JTO done", "ADDI R0, 257"] * 3
        images.append(assemble("\n".join(lines + ["done: HALT"])))
    return Trial(tuple(images), 3, 3, duplex=True)


def trials():
    cases = {"day21": baseline(), "one_way": burst(False), "duplex": burst(True),
             "duplex_slow_peer": burst(True, 4), "both_full": both_full()}
    for tx in (6, 8, 12, 20):
        for rx in (6, 8, 12, 20):
            cases[f"periods_{tx}_{rx}"] = paced(tx, rx)
    for side, offsets in (("tx", range(11)), ("rx", range(23))):
        for offset in offsets:
            cases[f"delay_{side}_{offset}"] = paced(6, 6, deadline=8, blocks=1, **{f"start_{side}": offset})
    return cases


@dataclass(frozen=True)
class Transfer:
    issue: int
    tick: int
    limit: int
    value: int
    timeout: bool


def simulate(case):
    machine = Machine()
    code = []
    for core, image in enumerate(case.images):
        machine.configure_pins(core, 1 << core)
        machine.load(core, image)
        machine.start(core)
        code.append([decode(insn) for insn in image])
    events = []
    # Each channel is indexed by sender, even for the receiving operation.
    channels = [dict(send=[], recv=[]), dict(send=[], recv=[])]
    issued = [None, None]
    for tick in range(1, case.max_ticks + 1):
        ops = []
        for core, state in enumerate(machine.cores):
            insn = code[core][state.pc] if state.phase in ("EXEC", "WAIT") else None
            ops.append(insn)
            if state.phase == "EXEC":
                issued[core] = tick
        machine.tick(0)
        for core, (state, insn) in enumerate(zip(machine.cores, ops)):
            if insn is None or state.phase == "WAIT":
                continue
            if insn.op == Opcode.HALT:
                events.append((tick, core, "halt", 0))
            elif insn.op in (Opcode.SEND, Opcode.RECV):
                kind = insn.op.name.lower()
                sender = core if kind == "send" else 1 - core
                timeout = state.wait_result == "TIMEOUT"
                value = 0 if timeout else state.regs[insn.a]
                channels[sender][kind].append(Transfer(issued[core], tick, insn.imm, value, timeout))
                events.append((tick, core, ("timeout_" if timeout else "") + kind, value))
        if not any(s.running for s in machine.cores):
            break
    if sum(e[2] == "halt" for e in events) != 2:
        raise ValueError("Both programs must halt within the simulation budget")
    summaries = []
    for sender, channel in enumerate(channels):
        if sender == 1 and not case.duplex:
            if any(channel.values()) or machine.mailboxes[sender]:
                raise ValueError("Unexpected reverse traffic")
            continue
        summaries.append(measure(case, sender, channel["send"], channel["recv"],
                                 machine.mailboxes[sender], tick))
    return events, summaries


def check_ready(operations, peer, slots):
    # Read i needs write i. Write i needs read i-2 to free a slot. Either
    # change becomes visible on the next edge, even on an exact deadline.
    for i, op in enumerate(operations):
        needed = i - slots
        ready = 0 if needed < 0 else (peer[needed].tick + 1 if needed < len(peer) else float("inf"))
        due = op.issue + op.limit
        if (op.timeout != (ready > due) or op.tick != min(due, max(op.issue, ready))
                or (op.timeout and i != len(operations) - 1)):
            raise ValueError(f"Wrong service edge or deadline for operation {i}: {op}")


def measure(case, sender, sends, receives, queued, halt):
    accepted = [op for op in sends if not op.timeout]
    delivered = [op for op in receives if not op.timeout]
    check_ready(sends, delivered, 2)
    check_ready(receives, accepted, 0)
    n = len(delivered)
    expected = [word(sender, i % 4 if case.pattern else i) for i in range(len(accepted))]
    if ([op.value for op in accepted] != expected or [op.value for op in delivered] != expected[:n]
            or queued != expected[n:] or len(queued) > 2 or len(accepted) > case.words):
        raise ValueError("Bad data, order or FIFO conservation")
    failures = {kind: ops[-1].tick for kind, ops in (("send", sends), ("recv", receives))
                if ops and ops[-1].timeout}
    if not failures and n != case.words:
        raise ValueError("Incomplete stream without timeout")
    # A queue is full from acceptance of word i until word i-1 is taken.
    # A simultaneous pop and push at depth one contributes zero full ticks.
    full_ticks = sum(max(0, (delivered[i-1].tick if i <= n else halt) - s.tick)
                     for i, s in enumerate(accepted) if i)
    delays = [r.tick - s.issue for s, r in zip(accepted, delivered)]
    residence = [r.tick - s.tick for s, r in zip(accepted, delivered)]
    gaps = [b.tick - a.tick for a, b in zip(delivered, delivered[1:])]
    result = {"accepted": len(accepted), "delivered": n, "queued": queued,
              "timeout_ticks": failures, "full_ticks": full_ticks,
              "send_wait_ticks": sum(op.tick - op.issue for op in sends),
              "recv_wait_ticks": sum(op.tick - op.issue for op in receives),
              "max_send_wait": max(op.tick - op.issue for op in sends),
              "max_recv_wait": max((op.tick - op.issue for op in receives), default=0),
              "latency_ticks": [min(delays), max(delays)] if delays else None,
              "max_residence_ticks": max(residence, default=None),
              "delivery_gap_ticks": [min(gaps), max(gaps)] if gaps else None}
    if not failures and n > case.block:
        ticks = delivered[-1].tick - delivered[case.block - 1].tick
        result["window"] = {"words": n - case.block, "ticks": ticks,
                            "words_per_second": round(HZ * (n - case.block) / ticks, 3)}
    return result


def check_baseline(events):
    """Absolute schedule from Day 21, relative to START_BOTH and without its restart tail."""
    expected = []
    for pair in range(PAIRS):
        rising = 14 + pair * PERIOD
        for offset, kind, index in ((2, "send", 0), (6, "send", 1), (10, "recv", 0), (22, "recv", 1)):
            for core in (0, 1):
                sender = core if kind == "send" else 1 - core
                expected.append((rising + offset, core, kind, word(sender, pair * 2 + index)))
    expected.extend((14 + PERIOD * PAIRS, core, "halt", 0) for core in (0, 1))
    compare("Day 21", expected, events)


def compare(name, expected, observed):
    if len(expected) != len(observed):
        raise ValueError(f"{name}: expected {len(expected)} events, got {len(observed)}")
    for i, (wanted, actual) in enumerate(zip(expected, observed)):
        if wanted != actual:
            raise ValueError(f"{name} event {i}: expected {wanted}, got {actual}")


def sweep(rtl_dir=None, offline=True):
    cases = trials()
    rtl = None
    if rtl_dir is not None:
        from tools.mailbox_timing_rtl import run_rtl
        rtl = run_rtl({name: (*c.images, c.max_ticks) for name, c in cases.items()}, rtl_dir, offline)
        if set(cases) != set(rtl):
            raise ValueError("Missing or extra RTL cases")
    results, edges = {}, {}
    for name, case in cases.items():
        events, channels = simulate(case)
        if name == "day21":
            check_baseline(events)
        if rtl is not None:
            compare(name, events, rtl[name])
        edges[name] = events
        results[name] = channels
    thresholds = {}
    for side, limit in (("tx", 11), ("rx", 23)):
        steps = [results[f"delay_{side}_{i}"][0] for i in range(limit)]
        failed = [i for i, step in enumerate(steps) if step["timeout_ticks"]]
        if not failed or failed != list(range(failed[0], limit)):
            raise ValueError("No unique deadline crossing")
        thresholds[side] = {"last_success": failed[0] - 1, "first_timeout": failed[0]}
    return {
        "scope": "Cycle model" + (" and direct dual-core RTL with functional SRAM" if rtl is not None else ""),
        "clock_hz": HZ, "tick_zero": "START_BOTH", "case_count": len(cases),
        "events": sum(map(len, edges.values())),
        "rtl_fifo_count_checks": 2 * sum(events[-1][0] for events in edges.values()) if rtl is not None else 0,
        "events_sha256": sha256(json.dumps(edges, sort_keys=True).encode()).hexdigest(),
        "start_delay_ticks_at_timeout_8": thresholds, "cases": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-only", action="store_true", help="Skip RTL, producing a model-only report")
    parser.add_argument("--offline", action="store_true", help="Use cached SRAM views only")
    parser.add_argument("--output", type=Path, default=ROOT / "reports/local/day28/mailbox.json")
    args = parser.parse_args()
    result = sweep(None if args.model_only else args.output.parent / "mailbox-rtl", args.offline)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"{result['scope']}: {result['case_count']} cases, {result['events']} events")


if __name__ == "__main__":
    main()
