"""Compare the standalone timing detector against the cycle model and synthesize it."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import random
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator.timing_monitor import Rule, RuleConfig, TimingMonitor
from tools.run_monitor_demo import controller_samples

RTL = 'src/mpe_timing_rules.v'
TB = 'test/core/tb_timing_rules.v'
SEED = 0x5a16


def cases():
    """Yield name, configuration, synchronized samples and disarmed sample indices."""
    bounds = RuleConfig(width=(3, 6), window=(3, 6), deadline=6)
    for ticks in (2, 3, 4, 5, 6, 7):
        yield f'interval_{ticks}', bounds, [1] + [0] * ticks + [3], ()
    yield 'collision', RuleConfig(width=(4, 5), deadline=2), [1, 0, 0, 1], ()
    yield 'disarm', bounds, [1, 0, 3, 0, 3, 1, 0, 0, 3], (2,)
    yield 'retrigger', RuleConfig(window=(0, 2), deadline=2), [1, 0, 1, 1, 0, 0, 0, 2], ()
    yield 'instant', RuleConfig(window=(1, 2), deadline=0), [1, 2, 1, 0, 2], ()
    max_cfg = RuleConfig(width=(0, 65535), window=(0, 65535), deadline=65535)
    for ticks in (65535, 65539):
        yield f'interval_{ticks}', max_cfg, [1] + [0] * ticks + [3], ()

    # Replay the actual two-stage samples of the prior controller experiment.
    for stretch in (0, 29, 30, 31, 37, 255, 100000):
        config = RuleConfig(width=(100, 130), window=(0, 99), deadline=355,
                            i2c=True, response_level=0)
        yield f'i2c_{stretch}', config, controller_samples(stretch), ()
    # Force each real SDA data change to trip, keeping both STARTs and STOP quiet.
    nominal = controller_samples(0)
    for level in (0, 1):
        cfg = RuleConfig(window=(100, 100), response_level=level, i2c=True)
        yield f'phase_{level}', cfg, nominal, ()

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
        yield f'seeded_{index}', cfg, rng.randbytes(128), (0, 37, 38, 95)


def vectors(path):
    counts, hits, masks = Counter(), Counter(), Counter()
    replays = {}
    rows = 0
    with path.open('w', encoding='ascii', newline='\n') as stream:
        for number, (name, cfg, samples, off) in enumerate(cases(), 1):
            model = TimingMonitor(cfg)
            group = name.split('_')[0] if name.startswith(('seeded_', 'i2c_', 'phase_')) else 'directed'
            counts[group] += 1
            enable = ((cfg.width is not None) | ((cfg.window is not None) << 1)
                      | ((cfg.deadline is not None) << 2))
            settings = (cfg.pin_a, cfg.pin_b, cfg.start_level, cfg.response_level, int(cfg.i2c),
                        enable, *(cfg.width or (0, 0)), *(cfg.window or (0, 0)), cfg.deadline or 0)
            config = ' '.join(f'{v:x}' for v in settings)
            stream.write(f'0 0 0 {config} 0 0 0 {number:x} 0\n')
            rows += 1
            phase_hits = 0
            if group == 'i2c':
                replays[name] = []
            for tick, pins in enumerate(samples):
                armed = tick not in off
                events = model.tick(pins, armed)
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
                             f'{number:x} {tick:x}\n')
                rows += 1
            if group == 'phase' and phase_hits != (16, 17)[cfg.response_level]:
                raise RuntimeError('unexpected number of qualified SDA changes')
    if set(hits) != {rule.name for rule in Rule} or not masks[3] or not masks[5]:
        raise RuntimeError('missing individual or simultaneous rule coverage')
    return {'cases': dict(counts), 'seed': hex(SEED), 'rows_including_reset': rows,
            'rule_hits': dict(hits), 'i2c_hits_rule_interval_tick': replays}


def execute(args, cwd):
    result = subprocess.run(args, cwd=cwd, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=180)
    if result.returncode:
        raise RuntimeError(f'{args[0]} failed\n{result.stdout[-3000:]}')
    return result.stdout


def run():
    # Keep the large per-cycle trace, simulation binary and Yosys netlist temporary.
    with TemporaryDirectory() as directory:
        work = Path(directory)
        versions = {tool: execute([tool, '-V'], work).splitlines()[0]
                    for tool in ('iverilog', 'vvp', 'yosys')}
        sim = vectors(work / 'vectors.txt')
        execute(['iverilog', '-g2012', '-s', 'tb_timing_rules', '-o', 'rules.vvp',
                 ROOT / RTL, ROOT / TB], work)
        rows = sim['rows_including_reset']
        output = execute(['vvp', 'rules.vvp', '+VECTORS=vectors.txt', f'+COUNT={rows}'], work)
        if output.strip() != f'TIMING_RULES_PASS rows={rows}':
            raise RuntimeError(f'incomplete timing rule simulation\n{output[-1000:]}')

        # Verify that a false expectation really fails the testbench.
        (work / 'bad.txt').write_text('0 0 0 0 1 0 1 0 7 1 2 1 2 3 1 0 0 0 0\n', encoding='ascii')
        bad = subprocess.run(['vvp', 'rules.vvp', '+VECTORS=bad.txt', '+COUNT=1'], cwd=work,
                             text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=10)
        if not bad.returncode or 'TIMING_RULES_FAIL row=0' not in bad.stdout:
            raise RuntimeError('testbench missed deliberately incorrect reset expectation')

        (work / 'rules.v').write_bytes((ROOT / RTL).read_bytes())
        execute(['yosys', '-q', '-p', 'read_verilog rules.v; synth -top mpe_timing_rules; '
                 'check -assert; write_json netlist.json'], work)
        cells = json.loads((work / 'netlist.json').read_bytes())['modules']['mpe_timing_rules']['cells']
        types = [cell['type'] for cell in cells.values()]
        flops = sum('DFF' in kind.upper() for kind in types)
        if flops < 3 or any('LATCH' in kind.upper() or kind.startswith('$mem') for kind in types):
            raise RuntimeError('missing registers or unexpected inferred storage')

    inputs = [RTL, TB, 'tools/run_timing_rules.py', 'tools/run_monitor_demo.py',
              'tools/run_i2c_demo.py', 'tools/firmware_io.py', 'firmware/i2c/controller.asm.in',
              *(f'emulator/{p.name}' for p in (ROOT / 'emulator').glob('*.py'))]
    return {'scope': 'Standalone timing rule RTL on synchronized samples, including controller model traces',
            'status': 'pass', 'simulation': sim, 'bad_expectation_rejected': True, 'tools': versions,
            'synthesis': {'generic_cells': len(cells), 'generic_flip_flops': flops},
            'limits': 'No host, sticky record or chip integration. Generic synthesis gives no physical timing or area.',
            'source_files_sha256': {p: sha256((ROOT / p).read_bytes()).hexdigest() for p in sorted(inputs)}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'reports/local/timing-rules/result.json')
    args = parser.parse_args()
    report = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n')
    sim = report['simulation']
    print(f"Timing rules PASS: {sum(sim['cases'].values())} cases, "
          f"{sim['rows_including_reset']} rows. Report in {args.output}")


if __name__ == '__main__':
    main()
