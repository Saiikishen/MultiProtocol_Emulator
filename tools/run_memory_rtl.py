"""Run actual PDK-model simulation and check retention of two SRAM black boxes."""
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


def parse_simulation(log):
    summaries = re.findall(r'^MEMORY_RTL_PASS cases=(\d+) checks=(\d+) randomized_cycles=(\d+) seed=(\S+)', log, re.M)
    cases = re.findall(r'^CASE_PASS (\S+)', log, re.M)
    if len(summaries) != 1 or re.search(r'\b(?:FAIL|FATAL|ERROR):', log):
        raise RuntimeError('simulation lacks one clean success summary')
    count, checks, random_cycles, seed = summaries[0]
    if int(count) != len(cases) or len(set(cases)) != len(cases) or not cases or int(checks) == 0:
        raise RuntimeError('simulation case totals are inconsistent')
    return {'status': 'pass', 'cases': cases, 'case_count': int(count), 'assertion_checks': int(checks),
            'randomized_cycles': int(random_cycles), 'seed': seed}


def inspect_netlist(netlist):
    top = netlist['modules']['mpe_dual_memory']
    cells = top['cells']
    macros = [name for name, cell in cells.items() if cell['type'] == MACRO]
    if len(macros) != 2:
        raise RuntimeError(f'expected two retained SRAM instances, found {len(macros)}')
    forbidden = [cell['type'] for cell in cells.values()
                 if 'latch' in cell['type'].lower() or cell['type'].startswith('$mem')]
    if forbidden:
        raise RuntimeError(f'unexpected inferred storage: {forbidden}')
    return {'status': 'pass', 'retained_sram_instances': sorted(macros),
            'macro_count': len(macros), 'generic_cell_count_including_macros': len(cells),
            'inferred_memories': 0, 'inferred_latches': 0,
            'limits': 'Generic synthesis structure only; no mapped area, STA, placement or physical acceptance'}


def run(output, model_dir=DEFAULT_DIRECTORY, offline=False):
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    model_dir = Path(model_dir).resolve()
    manifest = fetch_models(model_dir, offline=offline)
    commands = []

    def execute(args, name):
        result = subprocess.run(args, cwd=ROOT, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=120)
        (output / name).write_text(result.stdout, encoding='utf-8', newline='\n')
        commands.append([str(arg).replace(str(ROOT) + os.sep, '') for arg in args])
        if result.returncode:
            raise RuntimeError(f'{args[0]} failed; inspect {output / name}\n{result.stdout[-3000:]}')
        return result.stdout

    versions = {}
    for executable, flag in [('iverilog', '-V'), ('vvp', '-V'), ('yosys', '-V')]:
        versions[executable] = execute([executable, flag], f'{executable}-version.log').splitlines()[0]
    rtl = ['src/mpe_core_memory.v', 'src/mpe_dual_memory.v']
    tb = 'test/memory/tb_memory.v'
    compiled = output / 'memory.vvp'
    execute(['iverilog', '-g2012', '-Wall', '-DFUNCTIONAL', '-s', 'tb_memory', '-o', str(compiled),
             *rtl, *[str(model_dir / name) for name in FILES], tb], 'compile.log')
    simulation = parse_simulation(execute(['vvp', '-n', str(compiled)], 'simulation.log'))
    # -lib reads the exact vendor port declaration as a black box. The functional
    # behavioral array must never be synthesized into replacement registers.
    netlist_path = output / 'memory_netlist.json'
    yosys_script = output / 'memory_check.ys'
    quote = lambda path: '"' + str(path).replace('\\', '/').replace('"', '\\"') + '"'
    yosys_script.write_text(
        f'read_verilog -lib -DSYNTHESIS -DFUNCTIONAL {quote(model_dir / FILES[0])}\n'
        + 'read_verilog ' + ' '.join(rtl) + '\n'
        + 'hierarchy -check -top mpe_dual_memory\n'
        + 'synth -top mpe_dual_memory -flatten\ncheck -assert\nstat\n'
        + f'write_json {quote(netlist_path)}\n', encoding='utf-8', newline='\n')
    execute(['yosys', '-s', str(yosys_script)], 'structural.log')
    structure = inspect_netlist(json.loads(netlist_path.read_text(encoding='utf-8')))
    tracked = [*rtl, tb, 'tools/run_memory_rtl.py', 'tools/fetch_sram_models.py', 'tools/report_memory.py']
    report = {
        'scope': 'Day 4 SRAM adapter RTL and pinned functional PDK simulation; no integrated processor or physical signoff',
        'ci_source_sha': os.environ.get('GITHUB_SHA'),
        'source_files_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in tracked},
        'pdk_models': manifest,
        'tools': versions, 'simulation': simulation, 'structure': structure,
        'commands': commands,
        'limits': ['FUNCTIONAL omits macro timing checks; the test clock is not a supported chip frequency.',
                   'Requests are already synchronous; SPI pins, CRC loading and CDC are not implemented in this RTL.',
                   'The external core_running signal supplies ownership; no processor or upload-validity FSM is integrated.',
                   'This test covers the memory adapters. See the separate Tiny Tapeout build for physical results.']}
    (output / 'memory_rtl.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(f"Memory RTL PASS: {simulation['case_count']} cases, {simulation['assertion_checks']} checks; two retained SRAM macros")
    print(f'Wrote {output / "memory_rtl.json"}')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'reports/local/memory-rtl')
    parser.add_argument('--model-dir', type=Path, default=DEFAULT_DIRECTORY)
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    run(args.output_dir, args.model_dir, args.offline)


if __name__ == '__main__':
    main()
