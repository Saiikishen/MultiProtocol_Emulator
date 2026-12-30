"""Check serial loading, dual-core execution and retained SRAM in one RTL system."""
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
from tools.monitor_traces import traces
from tools.report_memory import MACRO

RTL = ['src/mpe_core_memory.v', 'src/mpe_dual_memory.v', 'src/mpe_core.v',
       'src/mpe_dual_core.v', 'src/mpe_spi_link.v', 'src/mpe_host_controller.v',
       'src/mpe_timing_rules.v', 'src/mpe_monitor_record.v', 'src/mpe_timing_monitor.v',
       'src/mpe_system.v']


def parse_simulation(log, expected):
    summaries = re.findall(r'^HOST_RTL_PASS cases=(\d+) checks=(\d+)\s*$', log, re.M)
    cases = re.findall(r'^CASE_PASS (\S+)\s*$', log, re.M)
    if len(summaries) != 1 or re.search(r'HOST_RTL_FAIL|\b(?:FAIL|FATAL|ERROR):', log):
        raise RuntimeError('serial simulation lacks one clean success summary')
    count, checks = map(int, summaries[0])
    if count != len(cases) or cases != expected or len(set(cases)) != count or count == 0:
        raise RuntimeError('serial simulation did not complete every expected case in order')
    if checks < count:
        raise RuntimeError('serial simulation assertion count is inconsistent')
    return {'status': 'pass', 'cases': cases, 'case_count': count,
            'assertion_checks': checks}


def inspect_structure(netlist):
    top = netlist['modules']['mpe_system']
    cells = top['cells']
    macros = sorted(name for name, cell in cells.items() if cell['type'] == MACRO)
    if len(macros) != 2:
        raise RuntimeError(f'expected two real SRAM macros, found {len(macros)}')
    forbidden = [cell['type'] for cell in cells.values()
                 if 'latch' in cell['type'].lower() or cell['type'].startswith('$mem')]
    if forbidden:
        raise RuntimeError(f'unexpected inferred storage: {forbidden}')
    dffs = [cell for cell in cells.values() if 'DFF' in cell['type'].upper()]
    if len(dffs) < 256:
        raise RuntimeError('too little retained state for two eight-register processors')
    # Every sequential bit must use the system clock. SPI SCK is data, not a clock.
    clock = top['ports']['clk']['bits']
    if len(clock) != 1 or any(cell['connections'].get('C') != clock for cell in dffs):
        raise RuntimeError('sequential logic uses an unexpected clock or unsupported flop type')
    return {'status': 'pass', 'macro_count': 2, 'retained_sram_instances': macros,
            'generic_cells_including_macros': len(cells), 'generic_flip_flop_cells': len(dffs),
            'inferred_memories': 0, 'inferred_latches': 0,
            'all_flip_flops_use_system_clock': True,
            'limits': 'Generic synthesis at the serial system boundary; no mapped area, STA or physical acceptance'}


def write_traces(path, cases, *, early=False):
    """Attach the independent decision to its raw launch. RTL bench models the two input flops."""
    with path.open('w', encoding='ascii', newline='\n') as stream:
        for case in cases:
            config = int.from_bytes(case.config, 'little')
            stream.write(f'{case.name} {config:024x} {case.pins[0]:02x} {len(case.pins)}\n')
            decisions = {e.tick - int(early): e for e in case.events}
            for index, pins in enumerate(case.pins):
                row = pins << 56
                if (e := decisions.get(index)) is not None:
                    row |= e.mask << 53 | e.width << 36 | e.window << 19 | e.interval << 2 | e.rule
                stream.write(f'{row:016x}\n')


def run(output, model_dir=DEFAULT_DIRECTORY, offline=False):
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    model_dir = Path(model_dir).resolve()
    manifest = fetch_models(model_dir, offline=offline)
    expected_path = ROOT / 'test/host/cases.json'
    expected = json.loads(expected_path.read_text(encoding='utf-8'))
    samples = list(traces())
    vectors = output / 'monitor.hex'
    write_traces(vectors, samples)
    expected = ['monitor_' + case.name for case in samples] + expected
    commands = []

    def execute(args, name, timeout=300):
        result = subprocess.run(args, cwd=ROOT, text=True, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=timeout)
        (output / name).write_text(result.stdout, encoding='utf-8', newline='\n')
        commands.append([str(arg).replace(str(ROOT) + os.sep, '') for arg in args])
        if result.returncode:
            raise RuntimeError(f'{args[0]} failed; inspect {output / name}\n{result.stdout[-5000:]}')
        return result.stdout

    versions = {}
    for tool in ('iverilog', 'vvp', 'yosys'):
        versions[tool] = execute([tool, '-V'], f'{tool}-version.log').splitlines()[0]
    testbench = 'test/host/tb_host.v'
    compiled = output / 'host.vvp'
    execute(['iverilog', '-g2012', '-Wall', '-DFUNCTIONAL', '-I', 'test/host', '-s', 'tb_host',
             '-o', str(compiled), *RTL, *[str(model_dir / name) for name in FILES], testbench],
            'compile.log')
    simulation = parse_simulation(execute(['vvp', '-n', str(compiled), f'+TRACES={vectors}',
                                          f'+NTRACES={len(samples)}'], 'simulation.log'), expected)
    # Moving one expected hit one sample early must fail on that exact check.
    bad = output / 'early.hex'
    write_traces(bad, [next(case for case in samples if case.events)], early=True)
    rejected = subprocess.run(['vvp', '-n', str(compiled), f'+TRACES={bad}', '+NTRACES=1'],
                              cwd=ROOT, text=True, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=30)
    (output / 'early.log').write_text(rejected.stdout, encoding='utf-8', newline='\n')
    if not rejected.returncode or 'detail=synchronized decision' not in rejected.stdout:
        raise RuntimeError('bench missed or misdiagnosed one-tick monitor misalignment')
    fault_testbench = 'test/host/tb_host_faults.v'
    fault_expected = json.loads((ROOT / 'test/host/fault_cases.json').read_text(encoding='utf-8'))
    fault_compiled = output / 'host_faults.vvp'
    execute(['iverilog', '-g2012', '-Wall', '-s', 'tb_host_faults', '-o', str(fault_compiled),
             'src/mpe_host_controller.v', fault_testbench], 'compile_faults.log')
    controller_faults = parse_simulation(execute(['vvp', '-n', str(fault_compiled)],
                                                'controller_faults.log'), fault_expected)
    netlist_path = output / 'host_netlist.json'
    script = output / 'host_check.ys'
    quote = lambda path: '"' + str(path).replace('\\', '/').replace('"', '\\"') + '"'
    script.write_text(
        f'read_verilog -lib -DSYNTHESIS -DFUNCTIONAL {quote(model_dir / FILES[0])}\n'
        + 'read_verilog ' + ' '.join(RTL) + '\n'
        + 'hierarchy -check -top mpe_system\n'
        + 'synth -top mpe_system -flatten\ncheck -assert\nstat\n'
        + f'write_json {quote(netlist_path)}\n', encoding='utf-8', newline='\n')
    execute(['yosys', '-s', str(script)], 'structural.log')
    structure = inspect_structure(json.loads(netlist_path.read_text(encoding='utf-8')))
    tracked = sorted(set([*RTL, testbench, 'test/host/cases.json', fault_testbench,
                          'tools/monitor_traces.py', 'test/host/monitor_checks.vh',
                          'test/host/wrap_checks.vh', 'test/host/ack_checks.vh',
                          'test/host/fault_cases.json', 'tools/run_host_rtl.py',
                          'tools/fetch_sram_models.py', 'tools/report_memory.py',
                          *[p.relative_to(ROOT).as_posix() for p in ROOT.glob('emulator/*.py')]]))
    report = {
        'scope': 'Serial host, synchronized timing monitor and dual-core RTL with functional SRAM models',
        'ci_source_sha': os.environ.get('GITHUB_SHA'),
        'source_files_sha256': {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in tracked},
        'pdk_models': manifest, 'tools': versions,
        'simulation': simulation, 'controller_faults': controller_faults,
        'monitor': {'trace_count': len(samples), 'raw_samples': sum(len(c.pins) for c in samples),
                    'no_hit_traces': sum(not c.events for c in samples),
                    'deciding_edges': sum(len(c.events) for c in samples),
                    'input_pipeline_edges': 2, 'additional_capture_edges': 0,
                    'one_tick_early_rejected': True,
                    'vectors_sha256': hashlib.sha256(vectors.read_bytes()).hexdigest(),
                    'events': {case.name: [vars(event) for event in case.events] for case in samples}},
        'structure': structure, 'commands': commands,
        'serial_contract': {'mode': 0, 'bit_order': 'MSB first',
                            'minimum_sck_half_period_system_ticks': 8,
                            'minimum_cs_setup_hold_high_gap_system_ticks': 8,
                            'maximum_request_bytes': 43, 'response_fetch_bytes': 40},
        'limits': [
            'FUNCTIONAL simulation and generic synthesis do not establish ASIC area, clock or pad timing.',
            'Digital asynchronous-phase tests do not model metastability or prove MTBF; physical CDC/reset/timing review remains required.',
            'This test exercises mpe_system directly. The Tiny Tapeout wrapper and physical flow have separate checks.',
            'Reset or disable invalidates programs and uploads without clearing SRAM; reinitialize required data.',
            'Uninitialized data has no hardware validity tracking; initialize it before reading.',
            'INTERNAL_ERROR signals a bus integration failure; reset/reload after it, since acknowledged writes cannot be rolled back.',
            'Full firmware and external wrapper tests run separately.'
        ]}
    (output / 'host_rtl.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(f"Host RTL PASS: {simulation['case_count']} cases, {simulation['assertion_checks']} checks; two SRAM macros")
    print(f"Controller fault checks PASS: {controller_faults['case_count']} cases, "
          f"{controller_faults['assertion_checks']} checks")
    print(f'Wrote {output / "host_rtl.json"}')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'reports/local/host-rtl')
    parser.add_argument('--model-dir', type=Path, default=DEFAULT_DIRECTORY)
    parser.add_argument('--offline', action='store_true')
    args = parser.parse_args()
    run(args.output_dir, args.model_dir, args.offline)


if __name__ == '__main__':
    main()
