"""Compare I2C controller results with timing decisions and retained monitor records."""
import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator.assembler import assemble
from emulator.host import CAUSE_CODES, PHASE_CODES, Command, HostClient, HostEndpoint
from emulator.i2c import I2C_PINS, controller_source
from emulator.i2c_target import I2CTarget
from emulator.model import Machine
from emulator.timing_monitor import MonitorRecord, MonitorSnapshot, Rule, RuleConfig, TimingMonitor, Violation
from tools.firmware_io import read_words, write_words
from tools.run_i2c_demo import check_clocks

PULSE = 4  # Zero-based fifth SCL low, in the write address.
WIDTH = (100, 130)
DEADLINE = 355
BUDGET = 12000
# The target resolves the bus after tick t. The two input registers sample
# at t+1 and t+2, then the core and monitor consume the new sample at t+3.
SAMPLE_DELAY = 3


@dataclass
class Trial:
    target: I2CTarget
    trace: list[tuple[int, int, int, int]]
    hits: list[Violation]
    counts: list[int]
    snapshot: bytes
    contexts: list[dict]
    record: MonitorSnapshot | None


def _context(machine):
    """Read the same pre-transfer buses as the RTL, core 0 in the low bits."""
    a, b = machine.cores
    sent0, sent1 = machine.mailbox_counts
    return dict(pc=a.pc | (b.pc << 17), phase=PHASE_CODES[a.phase] | (PHASE_CODES[b.phase] << 3),
                running=int(a.running) | (b.running << 1), mailbox_counts=sent0 | (sent1 << 2))


def _trial(program, stretch, monitor):
    machine = Machine()
    host = HostClient(HostEndpoint(machine))
    host.transact(Command.CONFIG_PINS, 0, payload=bytes([I2C_PINS, I2C_PINS]))
    host.load_program(0, program)
    write_words(host, 0, [0x50, 1, 2, 0x23])
    host.transact(Command.START, 0)
    target = I2CTarget(0x50, b'\xa5\x5a', stretch_at=PULSE, stretch_ticks=stretch)
    lines = meta = sync = 3
    trace, hits, contexts = [], [], []
    record = MonitorRecord()
    for tick in range(BUDGET):
        contexts.append(_context(machine))
        frame = machine.tick(0xfc | sync)
        if monitor is not None:
            events = monitor.tick(frame.inputs)
            hits.extend(events)
            record.tick(events, **contexts[-1])
        sync, meta = meta, lines
        lines = target.step(tick, frame.output, frame.oe)
        trace.append((frame.inputs, frame.output, frame.oe, lines))
        if not machine.cores[0].running:
            break
    else:
        raise RuntimeError('I2C controller exceeded its run budget')

    counts = read_words(host, 0, 253, 3)
    snapshot = host.transact(Command.READ_SNAPSHOT_EXT, 0).payload
    if frame.oe:
        raise RuntimeError('controller failed to release both drivers')
    if stretch >= BUDGET:
        if (counts != [0, 0, 3] or lines & 1 or target.stops or len(target.rising_ticks) != PULSE
                or snapshot[:3] != bytes([1, CAUSE_CODES['WAIT_TIMEOUT'], 0]) or snapshot[3] & 1):
            raise RuntimeError('held SCL must cause bounded release and a WAIT_TIMEOUT snapshot')
    else:
        check_clocks(target, 1, 2, stretch)
        if (target.addresses != [0xa0, 0xa1] or target.writes != b'\x23'
                or target.read_acks != [True, False] or lines != 3 or any(snapshot)
                or counts != [1, 2, 0] or read_words(host, 0, 128, 2) != [0xa5, 0x5a]):
            raise RuntimeError('register read or host readback mismatch')
    return Trial(target, trace, hits, counts, snapshot, contexts, record.snapshot)


def controller_trace(stretch_ticks):
    """Synchronized pin samples and pre-edge execution context for RTL replay."""
    trial = _trial(assemble(controller_source(timeout=256)), stretch_ticks, None)
    return bytes(frame[0] for frame in trial.trace), trial.contexts


def controller_samples(stretch_ticks):
    """Synchronized GPIO inputs for a successful read or a clock held past the run budget."""
    return controller_trace(stretch_ticks)[0]


def run_demo():
    """Sweep one low pulse across the width limit and the independent edge deadline."""
    program = assemble(controller_source(timeout=256))
    # Check falling data transitions. Releasing SDA after a timeout is a rising edge.
    config = RuleConfig(pin_a=0, pin_b=1, start_level=0, response_level=0,
                        width=WIDTH, window=(0, 99), deadline=DEADLINE, i2c=True)
    cases = []
    for stretch in (0, 29, 30, 31, 37, 255, 100000):
        baseline = _trial(program, stretch, None)
        trial = _trial(program, stretch, TimingMonitor(config))
        if (baseline.trace != trial.trace or baseline.counts != trial.counts or
                baseline.snapshot != trial.snapshot or baseline.contexts != trial.contexts):
            raise RuntimeError('observing synchronized inputs changed the trace or host results')

        fall = baseline.target.falling_ticks[PULSE]
        rise = baseline.target.rising_ticks[PULSE] if stretch < BUDGET else None
        width = rise - fall if rise is not None else None
        snapshot = trial.snapshot
        timeout = int.from_bytes(snapshot[8:12], 'little') if snapshot[0] else None
        expected = []
        if rise is None:
            decision = fall + SAMPLE_DELAY + DEADLINE
            if timeout != decision:
                raise RuntimeError('WAIT timeout and SCL watchdog must coincide for this profile')
            expected.append((Rule.MISSING, DEADLINE, decision, baseline.trace[decision][0]))
        elif width > WIDTH[1]:
            decision = rise + SAMPLE_DELAY
            expected.append((Rule.WIDTH, width, decision, baseline.trace[decision][0]))
        if [(h.rule, h.interval, h.timestamp, h.pins) for h in trial.hits] != expected:
            raise RuntimeError(f'stretch {stretch}: expected {expected}, observed {trial.hits}')
        # Read only after the controller stops. Score against the unmonitored
        # run at the independently derived bus decision, not the final state.
        saved = None if trial.record is None else {**asdict(trial.record), 'rule': trial.record.rule.name}
        wanted = None
        if expected:
            rule, interval, when, pins = expected[0]
            wanted = dict(rule=rule.name, hits=1 << (rule - 1), interval=interval,
                          timestamp=when, pins=pins, **baseline.contexts[when])
        if saved != wanted:
            raise RuntimeError(f'stretch {stretch}: expected retained {wanted}, observed {saved}')
        hit = trial.hits[0] if trial.hits else None
        cases.append({
            'stretch_ticks': stretch, 'held_low': rise is None, 'scl_low_ticks': width,
            'raw_fall_tick': fall, 'raw_rise_tick': rise, 'halt_tick': len(trial.trace) - 1,
            'controller_result': trial.counts[2], 'wait_timeout_tick': timeout,
            'record_at_halt': saved,
            'hit': None if hit is None else {
                'rule': hit.rule.name, 'interval': hit.interval, 'timestamp': hit.timestamp, 'pins': hit.pins,
            },
        })
    return {
        'scope': 'Day 15 I2C controller and digital monitor model with two synchronized inputs',
        'clock_hz': 20_000_000, 'width_limits_ticks': list(WIDTH), 'deadline_ticks': DEADLINE,
        'falling_sda_window_ticks': list(config.window),
        'wire_to_sample_ticks': SAMPLE_DELAY, 'pulse_index': PULSE, 'pin_trace_differences': 0,
        'cases': cases,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'reports/local/monitor/result.json')
    args = parser.parse_args()
    report = run_demo()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='ascii', newline='\n')
    print('SCL low ticks   Controller result   Monitor record at halt')
    for case in report['cases']:
        hit = case['record_at_halt']
        event = (f"{hit['rule']} at tick {hit['timestamp']}, PC0={hit['pc'] & 0x1ffff}, "
                 f"pins=0x{hit['pins']:02x}") if hit else 'clear'
        low = case['scl_low_ticks'] if not case['held_low'] else 'held'
        print(f"{low!s:<15} {case['controller_result']:<19} {event}")
    print(f"Identical pin traces with and without monitoring. Report in {args.output}")


if __name__ == '__main__':
    main()
