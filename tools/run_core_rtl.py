"""Differentially check both processor cores with the pinned IHP SRAM models."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.fetch_sram_models import DEFAULT_DIRECTORY, FILES, fetch_models
from tools.report_memory import MACRO
from emulator.isa import Opcode


def parse_simulation(log, manifest):
    summaries = re.findall(r'^CORE_RTL_PASS cases=(\d+) ticks=(\d+) checks=(\d+)', log, re.M)
    cases = re.findall(r'^CASE_PASS (\S+)', log, re.M)
    if len(summaries) != 1 or re.search(r'CORE_RTL_FAIL|\b(?:FAIL|FATAL|ERROR):', log):
        raise RuntimeError('core simulation lacks a clean success summary')
    count, ticks, checks = map(int, summaries[0])
    expected = [case['name'] for case in manifest['cases']]
    if count != len(cases) or len(set(cases)) != count or cases != expected:
        raise RuntimeError('core simulation did not complete the expected cases in order')
    if ticks != manifest['total_ticks'] or ticks < 1 or checks != 3 * ticks:
        raise RuntimeError('core simulation tick/check totals are inconsistent')
    if set(manifest['executed_opcodes']) != set(Opcode):
        raise RuntimeError(f'core vectors do not cover all {len(Opcode)} ISA opcodes')
    return {'status': 'pass', 'case_count': count, 'cases': cases,
            'clock_edges_compared': ticks, 'assertion_checks': checks,
            'executed_opcodes': manifest['executed_opcodes']}


def inspect_structure(netlist):
    cells = netlist['modules']['mpe_dual_core']['cells']
    macros = [name for name, cell in cells.items() if cell['type'] == MACRO]
    if len(macros) != 2:
        raise RuntimeError(f'expected two retained SRAM macros, found {len(macros)}')
    forbidden = [cell['type'] for cell in cells.values()
                 if 'latch' in cell['type'].lower() or cell['type'].startswith('$mem')]
    if forbidden:
        raise RuntimeError(f'unexpected inferred memory or latch: {forbidden}')
    registers = [name for name, cell in cells.items() if 'DFF' in cell['type'].upper()]
    if len(registers) < 256:
        raise RuntimeError('too little retained sequential state for two eight-register cores')
    return {'status': 'pass', 'macro_count': 2, 'retained_sram_instances': sorted(macros),
            'generic_cells_including_macros': len(cells), 'generic_flip_flop_cells': len(registers),
            'inferred_memories': 0, 'inferred_latches': 0,
            'limits': 'Generic synthesis with debug outputs retained; not mapped area or timing/physical signoff'}


def run(output, model_dir=DEFAULT_DIRECTORY, offline=False):
    from tools.generate_core_vectors import generate
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    model_dir = Path(model_dir).resolve()
    manifest = fetch_models(model_dir, offline=offline)
    vector_dir = output / 'vectors'
    vectors = generate(vector_dir)
    commands = []

    def execute(args, name, timeout=180):
        result = subprocess.run(args, cwd=ROOT, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=timeout)
        (output / name).write_text(result.stdout, encoding='utf-8', newline='\n')
        commands.append([str(arg).replace(str(ROOT) + os.sep, '') for arg in args])
        if result.returncode:
            raise RuntimeError(f'{args[0]} failed; inspect {output / name}\n{result.stdout[-5000:]}')
        return result.stdout

    versions = {}
    for tool, flag in [('iverilog', '-V'), ('vvp', '-V'), ('yosys', '-V')]:
        versions[tool] = execute([tool, flag], f'{tool}-version.log').splitlines()[0]
    rtl = ['src/mpe_core.v', 'src/mpe_dual_core.v', 'src/mpe_core_memory.v', 'src/mpe_dual_memory.v']
    testbench = 'test/core/tb_core.v'
    compiled = output / 'core.vvp'
    execute(['iverilog', '-g2012', '-Wall', '-DFUNCTIONAL', '-s', 'tb_core', '-I', str(vector_dir),
             '-o', str(compiled), *rtl, *[str(model_dir / name) for name in FILES], testbench], 'compile.log')
    simulation = parse_simulation(execute(['vvp', '-n', str(compiled), f'+VECTORS={vector_dir}'],
                                         'simulation.log', timeout=300), vectors)

    # Drive real instructions into both SRAMs. A separate, hand-scored
    # trace checks monitor and core failures on the very same clock edge.
    monitor = ['src/mpe_timing_rules.v', 'src/mpe_monitor_record.v', 'src/mpe_timing_monitor.v',
               'test/core/tb_monitor_cores.v']
    bench = output / 'monitor_cores.vvp'
    execute(['iverilog', '-g2012', '-Wall', '-DFUNCTIONAL', '-s', 'tb_monitor_cores',
             '-o', str(bench), *rtl, *[str(model_dir / name) for name in FILES], *monitor],
            'monitor_compile.log')
    if execute(['vvp', '-n', str(bench)], 'monitor_cores.log').strip() != 'MONITOR_CORES_PASS':
        raise RuntimeError('missing clean three-record simulation result')

    netlist = output / 'core_netlist.json'
    script = output / 'core_check.ys'
    quote = lambda path: '"' + str(path).replace('\\', '/').replace('"', '\\"') + '"'
    script.write_text(
        f'read_verilog -lib -DSYNTHESIS -DFUNCTIONAL {quote(model_dir / FILES[0])}\n'
        + 'read_verilog ' + ' '.join(rtl) + '\n'
        + 'hierarchy -check -top mpe_dual_core\n'
        + 'synth -top mpe_dual_core -flatten\ncheck -assert\nstat\n'
        + f'write_json {quote(netlist)}\n', encoding='utf-8', newline='\n')
    execute(['yosys', '-s', str(script)], 'structural.log', timeout=300)
    structure = inspect_structure(json.loads(netlist.read_text(encoding='utf-8')))
    tracked = sorted(set([*rtl, testbench, *monitor, 'tools/run_core_rtl.py', 'tools/generate_core_vectors.py',
                          'tools/bit_count_fixture.py',
                          'tools/fetch_sram_models.py', 'tools/report_memory.py',
                          *[str(path.relative_to(ROOT)).replace('\\', '/') for path in ROOT.glob('emulator/*.py')],
                          *[path.relative_to(ROOT).as_posix() for path in ROOT.glob('firmware/examples/*.asm')],
                          *[path.relative_to(ROOT).as_posix() for path in ROOT.glob('firmware/*/*.asm.in')]]))
    report = {
        'scope': 'Two processor cores and directional mailboxes with actual SRAM functional models; direct synchronous control only',
        'ci_source_sha': os.environ.get('GITHUB_SHA'),
        'source_files_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in tracked},
        'pdk_models': manifest, 'tools': versions, 'simulation': simulation, 'structure': structure,
        'monitor_cores': {'status': 'pass', 'bench': 'test/core/tb_monitor_cores.v',
                          'scope': 'Three concurrent records, FIFO transfers, wrap, replacement and independent ACK'},
        'vector_manifest': vectors, 'commands': commands,
        'limits': ['FUNCTIONAL simulation and generic synthesis do not establish ASIC frequency, area or physical feasibility.',
                   'Control and memory requests are already synchronous; no serial SPI, CRC loader or CDC RTL is included.',
                   'COMMIT trusts the enclosing loader to validate complete image contents and CRC.',
                   'The timestamp is a shared external input; its final system counter is not integrated here.',
                   'The monitor uses a separate direct-control simulation. Core synthesis excludes the monitor.',
                   'Both simulations bypass the serial host and Tiny Tapeout wrapper.']}
    (output / 'core_rtl.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(f"Core RTL PASS: {simulation['case_count']} cases, {simulation['clock_edges_compared']} edges, "
          f"{simulation['assertion_checks']} checks; all {len(Opcode)} opcodes; two SRAM macros; "
          "three-record test passed")
    print(f'Wrote {output / "core_rtl.json"}')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'reports/local/core-rtl')
    parser.add_argument('--model-dir', type=Path, default=DEFAULT_DIRECTORY)
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    run(args.output_dir, args.model_dir, args.offline)


if __name__ == '__main__':
    main()
