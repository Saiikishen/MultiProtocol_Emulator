"""Compare timing decisions and retained records against the cycle model and synthesize both."""
import argparse
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import random
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator.timing_monitor import MonitorRecord, Rule, RuleConfig, TimingMonitor
from tools.run_monitor_demo import controller_trace

RTL = ['src/mpe_timing_rules.v', 'src/mpe_monitor_record.v', 'src/mpe_timing_monitor.v']
TB = 'test/core/tb_timing_rules.v'
SEED = 0x5a16
CONTEXT_SEED = 0x5a17


@dataclass
class Trace:
    name: str
    config: RuleConfig
    samples: list[int] | bytes
    off: tuple[int, ...] = ()
    ack: tuple[int, ...] = ()
    start: int = 0
    contexts: list[dict] | None = None


def cases():
    """Inputs and control schedules, independent of observed RTL behavior."""
    bounds = RuleConfig(width=(3, 6), window=(3, 6), deadline=6)
    for ticks in (2, 3, 4, 5, 6, 7):
        yield Trace(f'interval_{ticks}', bounds, [1] + [0] * ticks + [3])
    yield Trace('collision', RuleConfig(width=(4, 5), deadline=2), [1, 0, 0, 1])
    yield Trace('disarm', bounds, [1, 0, 3, 0, 3, 1, 0, 0, 3], off=(2,))
    yield Trace('retrigger', RuleConfig(window=(0, 2), deadline=2), [1, 0, 1, 1, 0, 0, 0, 2])
    yield Trace('instant', RuleConfig(window=(1, 2), deadline=0), [1, 2, 1, 0, 2], ack=(1, 3, 4))
    # A retrigger makes the WIDTH interval 2 while WINDOW or MISSING reports 4.
    yield Trace('width_window', RuleConfig(width=(1, 1), window=(0, 1)), [1, 0, 1, 0, 0, 0xa7])
    yield Trace('width_missing', RuleConfig(width=(1, 1), deadline=4), [1, 0, 1, 0, 0, 0xa5])
    late = RuleConfig(window=(0, 1), deadline=1)
    yield Trace('ack_wrap', late, [1, 0, 0x84, 2, 3, 0, 0, 2], ack=(3, 5), start=0xfffffffd)
    yield Trace('hold', late, [1, 0, 0, 2, 1, 1, 0, 0, 2, 1], off=(4, 9), ack=(9,))
    max_cfg = RuleConfig(width=(0, 65535), window=(0, 65535), deadline=65535)
    for ticks in (65535, 65539):
        # ACK the earlier timeout on the closing edge to retain the overflow.
        yield Trace(f'interval_{ticks}', max_cfg, [1] + [0] * ticks + [3],
                    ack=(ticks + 1,) if ticks > 65535 else ())
    # WIDTH would win on the previous trace. Let WINDOW alone carry the
    # seventeenth interval bit across a timestamp wrap.
    yield Trace('window_overflow', RuleConfig(window=(0, 65535)),
                [1] + [0] * 65536 + [2], start=0xffff0000)

    # Replay the actual two-stage samples of the prior controller experiment.
    for stretch in (0, 29, 30, 31, 37, 255, 100000):
        config = RuleConfig(width=(100, 130), window=(0, 99), deadline=355,
                            i2c=True, response_level=0)
        samples, states = controller_trace(stretch)
        yield Trace(f'i2c_{stretch}', config, samples, contexts=states)
    # Force each real SDA data change to trip, keeping both STARTs and STOP quiet.
    nominal, states = controller_trace(0)
    for level in (0, 1):
        cfg = RuleConfig(window=(100, 100), response_level=level, i2c=True)
        yield Trace(f'phase_{level}', cfg, nominal, contexts=states)

    # Vary selected pins, polarity, unrelated GPIO activity and enable masks.
    rng = random.Random(SEED)
    for index in range(128):
        a, b = rng.sample(range(8), 2)
        gated = bool(index & 8)
        enabled = index & 7
        cfg = RuleConfig(a, b, 0 if gated else rng.randrange(2), rng.randrange(2),
                         (rng.randrange(4), rng.randrange(4, 9)) if enabled & 1 else None,
                         (rng.randrange(4), rng.randrange(4, 9)) if enabled & 2 else None,
                         rng.randrange(10) if enabled & 4 else None, gated)
        yield Trace(f'seeded_{index}', cfg, rng.randbytes(128), off=(0, 37, 38, 95),
                    ack=tuple(range(9, 128, 11)))


def synthetic_context(rng):
    """Vary both PCs and all legal phase and occupancy values on successive edges."""
    a, b = rng.randrange(6), rng.randrange(6)
    return dict(pc=rng.getrandbits(34), phase=a | (b << 3), running=int(a != 0) | ((b != 0) << 1),
                mailbox_counts=rng.randrange(3) | (rng.randrange(3) << 2))


def pack_context(pc, phase, running, mailbox_counts):
    return (pc << 12) | (phase << 6) | (running << 4) | mailbox_counts


def pack_snapshot(saved):
    # Two hex columns keep each field below the testbench's 64-bit reader limit.
    if saved is None:
        return 0, 0
    header = ((1 << 62) | (saved.rule << 60) | (saved.hits << 57) | (saved.interval << 40)
              | (saved.timestamp << 8) | saved.pins)
    return header, pack_context(saved.pc, saved.phase, saved.running, saved.mailbox_counts)


def vectors(path):
    counts, hits, masks = Counter(), Counter(), Counter()
    captures, actions = Counter(), Counter()
    rng = random.Random(CONTEXT_SEED)
    replays = {}
    rows = 0
    with path.open('w', encoding='ascii', newline='\n') as stream:
        for number, trace in enumerate(cases(), 1):
            name, cfg = trace.name, trace.config
            model = TimingMonitor(cfg)
            model.cycle = trace.start
            record = MonitorRecord()
            group = name.split('_')[0] if name.startswith(('seeded_', 'i2c_', 'phase_')) else 'directed'
            counts[group] += 1
            enable = ((cfg.width is not None) | ((cfg.window is not None) << 1)
                      | ((cfg.deadline is not None) << 2))
            settings = (cfg.pin_a, cfg.pin_b, cfg.start_level, cfg.response_level, int(cfg.i2c),
                        enable, *(cfg.width or (0, 0)), *(cfg.window or (0, 0)), cfg.deadline or 0)
            config = ' '.join(f'{v:x}' for v in settings)
            stream.write(f'0 0 0 {config} 0 0 0 {number:x} 0 0 0 0 0 0\n')
            rows += 1
            phase_hits = 0
            if group == 'i2c':
                replays[name] = []
            for tick, pins in enumerate(trace.samples):
                armed, ack = tick not in trace.off, tick in trace.ack
                ctx = trace.contexts[tick] if trace.contexts is not None else synthetic_context(rng)
                timestamp = (trace.start + tick) & 0xffffffff
                events = model.tick(pins, armed)
                previous = record.snapshot
                saved = record.tick(events, ack=ack, **ctx)
                if events and (ack or previous is None):
                    captures[saved.rule.name] += 1
                    actions['replace' if previous else 'capture'] += 1
                elif events:
                    actions['retain_on_hit'] += 1
                elif ack and previous:
                    actions['clear'] += 1
                header, context = pack_snapshot(saved)
                mask = width = window = 0
                for hit in events:
                    mask |= 1 << (hit.rule - 1)
                    hits[hit.rule.name] += 1
                    if hit.rule == Rule.WIDTH:
                        width = hit.interval
                    if hit.rule == Rule.WINDOW:
                        window = hit.interval
                    if group == 'i2c':
                        replays[name].append([hit.rule.name, hit.interval, tick])
                    if group == 'phase':
                        if hit.rule != Rule.WINDOW or pins & 1:
                            raise RuntimeError('incorrect I2C data phase')
                        phase_hits += 1
                masks[mask] += 1
                stream.write(f'1 {int(armed)} {pins:x} {config} {mask:x} {width:x} {window:x} '
                             f'{number:x} {tick:x} {timestamp:x} {int(ack)} {pack_context(**ctx):x} '
                             f'{header:x} {context:x}\n')
                rows += 1
            if group == 'phase' and phase_hits != (16, 17)[cfg.response_level]:
                raise RuntimeError('unexpected number of qualified SDA changes')
    if set(hits) != {rule.name for rule in Rule} or not masks[3] or not masks[5]:
        raise RuntimeError('missing individual or simultaneous rule coverage')
    if set(captures) != set(hits) or not all(actions[k] for k in ('capture', 'replace', 'retain_on_hit', 'clear')):
        raise RuntimeError('missing monitor record coverage')
    return {'cases': dict(counts), 'seed': hex(SEED), 'context_seed': hex(CONTEXT_SEED),
            'rows_including_reset': rows, 'record_actions': dict(actions), 'captures_by_rule': dict(captures),
            'rule_hits': dict(hits), 'i2c_hits_rule_interval_tick': replays}


def execute(args, cwd):
    result = subprocess.run(args, cwd=cwd, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=180)
    if result.returncode:
        raise RuntimeError(f'{args[0]} failed\n{result.stdout[-3000:]}')
    return result.stdout


def reject_corruption(work):
    """Both a false reset hit and a single wrong saved FIFO bit must fail."""
    rows = []
    with (work / 'vectors.txt').open(encoding='ascii') as stream:
        for line in stream:
            fields = line.split()
            rows.append(fields)
            if int(fields[22], 16):
                break
        else:
            raise RuntimeError('no retained record in vectors')
    for row, column, marker in ((0, 14, 'TIMING_RULES_FAIL'), (len(rows) - 1, 23, 'MONITOR_RECORD_FAIL')):
        bad_rows = [' '.join(fields) for fields in rows[:row + 1]]
        corrupted = rows[row].copy()
        corrupted[column] = f'{int(corrupted[column], 16) ^ 1:x}'
        bad_rows[row] = ' '.join(corrupted)
        (work / 'bad.txt').write_text('\n'.join(bad_rows) + '\n', encoding='ascii')
        bad = subprocess.run(['vvp', 'rules.vvp', '+VECTORS=bad.txt', f'+COUNT={row + 1}'], cwd=work,
                             text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=10)
        if not bad.returncode or f'{marker} row={row} ' not in bad.stdout:
            raise RuntimeError(f'testbench missed deliberately incorrect column {column} at row {row}')


def run():
    # Keep the large per-cycle trace, simulation binary and Yosys netlist temporary.
    with TemporaryDirectory() as directory:
        work = Path(directory)
        versions = {tool: execute([tool, '-V'], work).splitlines()[0]
                    for tool in ('iverilog', 'vvp', 'yosys')}
        sim = vectors(work / 'vectors.txt')
        execute(['iverilog', '-g2012', '-s', 'tb_timing_rules', '-o', 'rules.vvp',
                 *(ROOT / p for p in RTL), ROOT / TB], work)
        rows = sim['rows_including_reset']
        output = execute(['vvp', 'rules.vvp', '+VECTORS=vectors.txt', f'+COUNT={rows}'], work)
        if output.strip() != f'TIMING_RULES_PASS rows={rows}':
            raise RuntimeError(f'incomplete timing rule simulation\n{output[-1000:]}')

        reject_corruption(work)

        (work / 'monitor.v').write_bytes(b'\n'.join((ROOT / p).read_bytes() for p in RTL))
        execute(['yosys', '-q', '-p', 'read_verilog monitor.v; synth -flatten -top mpe_timing_monitor; '
                 'check -assert; write_json netlist.json'], work)
        cells = json.loads((work / 'netlist.json').read_bytes())['modules']['mpe_timing_monitor']['cells']
        types = [cell['type'] for cell in cells.values()]
        flops = sum('DFF' in kind.upper() for kind in types)
        # At minimum retain the record and the independently registered
        # hit mask and both measured intervals, before counting timer state.
        if flops < 109 + 3 + 2 * 17 or any('LATCH' in kind.upper() or kind.startswith('$mem') for kind in types):
            raise RuntimeError('missing registers or unexpected inferred storage')

    inputs = [*RTL, TB, 'tools/run_timing_rules.py', 'tools/run_monitor_demo.py',
              'tools/run_i2c_demo.py', 'tools/firmware_io.py', 'firmware/i2c/controller.asm.in',
              *(f'emulator/{p.name}' for p in (ROOT / 'emulator').glob('*.py'))]
    return {'scope': 'Standalone detector and first-violation RTL with synchronized samples and pre-edge context',
            'status': 'pass', 'simulation': sim, 'tools': versions,
            'bad_expectations_rejected': ['reset hit', 'saved FIFO count bit'],
            'synthesis': {'generic_cells': len(cells), 'generic_flip_flops': flops},
            'limits': 'No serial host or chip integration. Generic synthesis gives no physical timing or area.',
            'source_files_sha256': {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in sorted(inputs)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'reports/local/timing-rules/result.json')
    args = parser.parse_args()
    report = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n')
    sim = report['simulation']
    print(f"Timing rules and record PASS: {sum(sim['cases'].values())} cases, "
          f"{sim['rows_including_reset']} rows. Report in {args.output}")


if __name__ == '__main__':
    main()
