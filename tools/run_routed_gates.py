"""Run the repository's pin test on a LibreLane post-route, post-fill netlist.

Activate the test virtual environment and run on Linux with Icarus 13.
python3 tools/run_routed_gates.py RUN_DIRECTORY --pdk-root PDK_ROOT
Use --icarus-prefix /path/to/extracted/usr for a relocatable Icarus install.
Use --wait-benchmark to run only the WAIT versus polling pin comparison.
Use --concurrent-stress to run only the concurrent mailbox and monitor pin test.
Use --fault-recovery to test delayed inspection and recovery through the SPI pins.
No files in test/ or in the original run directory are modified.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / 'reports/local/day9-gates'
MACRO = 'RM_IHPSG13_1P_512x32_c2_bm_bist'
INPUTS = ('info.yaml', 'test/Makefile', 'test/tb.v', 'test/test.py',
          'firmware/examples/mailbox_worker.asm', 'firmware/examples/mailbox_client.asm',
          'firmware/examples/mailbox_failure.asm', 'firmware/uart/tx.asm.in', 'firmware/uart/rx.asm.in',
          'firmware/spi/controller.asm.in', 'firmware/i2c/controller.asm.in',
          'tools/fetch_sram_models.py', 'tools/report_memory.py')
TESTS = ('test_serial_dual_core_pins', 'test_uart_duplex_pins', 'test_spi_controller_pins',
         'test_i2c_controller_pins')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stage_inputs(stage, inputs=INPUTS):
    """Mirror the relative paths used by the testbench and its assembly files."""
    for name in inputs:
        (stage / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, stage / name)


def passing_times(results, *, wait_benchmark=False, concurrent_stress=False, fault_recovery=False):
    """Require each expected pin test exactly once, without skips or errors."""
    if sum((wait_benchmark, concurrent_stress, fault_recovery)) > 1:
        raise ValueError('Select only one pin test suite')
    expected = TESTS
    if wait_benchmark:
        expected = ('compare_wait_pins',)
    elif concurrent_stress:
        expected = ('concurrent_mailbox_pins',)
    elif fault_recovery:
        expected = ('fault_recovery_pins',)
    cases = ET.parse(results).findall('.//testcase')
    if (len(cases) != len(expected) or {case.get('name') for case in cases} != set(expected)
            or any(len(case) for case in cases)):
        raise ValueError(f'Expected passing cases {expected} in {results}')
    return {case.get('name'): float(case.get('sim_time_ns')) for case in cases}


def run(args):
    # The unpowered netlist used by Tiny Tapeout must already include routing
    # repairs. Reject a synthesis-only run or a stale netlist under test/.
    fill, = args.run.glob('*-openroad-fillinsertion/state_out.json')
    state = json.loads(fill.read_text())
    metrics = state['metrics']
    netlist = fill.parent / Path(state['nl']).name
    if not netlist.name.endswith('.nl.v') or metrics.get('route__wirelength', 0) <= 0:
        raise ValueError('Expected an unpowered post-route netlist with routing metrics')
    instances = re.findall(r'^\s*' + MACRO + r'\s+\S+\s*\(', netlist.read_text(), re.M)
    if len(instances) != 2:
        raise ValueError('Expected both SRAM banks in the routed netlist')

    # A fresh tree provides the filenames expected by test/Makefile and keeps
    # an earlier results.xml, netlist or simulation build from being reused.
    WORK.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(dir=WORK, prefix='run-'))
    inputs = INPUTS
    if args.wait_benchmark:
        inputs += ('test/benchmark_wait.py',)
    elif args.concurrent_stress:
        inputs += ('test/concurrent_stress.py', 'firmware/examples/stream_tx.asm',
                   'firmware/examples/stream_rx.asm')
    elif args.fault_recovery:
        inputs += ('test/fault_recovery.py', 'firmware/examples/fault_recovery.asm',
                   'firmware/examples/fault_peer.asm')
    stage_inputs(stage, inputs)
    test = stage / 'test'
    shutil.copyfile(netlist, test / 'gate_level_netlist.v')
    refs = args.pdk_root / 'ihp-sg13cmos5l/libs.ref'
    models = {}
    for library, names in (
        ('io', ('sg13cmos5l_io.v',)),
        ('stdcell', ('sg13cmos5l_udp.v', 'sg13cmos5l_stdcell.v')),
        ('sram', (MACRO + '.v', 'RM_IHPSG13_1P_core_behavioral_bm_bist.v')),
    ):
        for name in names:
            src = refs / ('sg13cmos5l_' + library) / 'verilog' / name
            models[name] = digest(src)
            if library == 'sram':
                dest = stage / 'reports/local/pdk-sram'
                dest.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(src, dest / name)

    command = ['make', 'GATES=yes', 'OFFLINE=yes', 'SIM=icarus', 'PWD=.',
               'PDK_ROOT=' + os.path.relpath(args.pdk_root, test)]
    if args.wait_benchmark:
        command.append('COCOTB_TEST_MODULES=benchmark_wait')
    elif args.concurrent_stress:
        command.append('COCOTB_TEST_MODULES=concurrent_stress')
    elif args.fault_recovery:
        command.append('COCOTB_TEST_MODULES=fault_recovery')
    if args.icarus_prefix:
        prefix = os.path.relpath(args.icarus_prefix, test)
        command += ['ICARUS_BIN_DIR=' + prefix + '/bin',
                    'COMPILE_ARGS=-DFUNCTIONAL -DSIM -DGL_TEST -B' + prefix + '/lib/ivl']
    log = stage / 'simulation.log'
    print(f'Running {netlist.name}, log in {log.relative_to(ROOT)}', flush=True)
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONDONTWRITEBYTECODE='1')
    with log.open('w') as stream:
        subprocess.run(command, cwd=test, env=env, stdout=stream,
                       stderr=subprocess.STDOUT, check=True)
    times = passing_times(test / 'results.xml', wait_benchmark=args.wait_benchmark,
                          concurrent_stress=args.concurrent_stress, fault_recovery=args.fault_recovery)
    text = log.read_text(errors='replace')
    simulator = re.search(r'Running on (Icarus Verilog version [^\n]+)', text)
    cocotb = re.search(r'Initialized cocotb v([\d.]+)', text)
    if not (simulator and cocotb):
        raise ValueError('Could not identify the simulator and cocotb versions')
    return {
        'scope': 'Functional external-pin simulation of the unpowered routed netlist after fill insertion',
        'stage': fill.parent.name, 'netlist': netlist.name, 'netlist_sha256': digest(netlist),
        'instances_in_flow_report': metrics['design__instance__count'], 'sram_instances': len(instances),
        'tests_ns': times, 'result': 'pass', 'simulated_ns': sum(times.values()),
        'simulator': simulator[1], 'cocotb': cocotb[1], 'pdk_models_sha256': models,
        'source_files_sha256': {
            p: digest(ROOT / p) for p in (*inputs, 'tools/run_routed_gates.py',
                                         *(f'emulator/{p.name}' for p in sorted((ROOT / 'emulator').glob('*.py'))))
        },
        'limits': 'Functional cell and SRAM views, no SDF. Omits supply integrity and pad timing.',
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run', type=Path)
    parser.add_argument('--pdk-root', type=Path, required=True)
    parser.add_argument('--icarus-prefix', type=Path)
    suite = parser.add_mutually_exclusive_group()
    suite.add_argument('--wait-benchmark', action='store_true',
                       help='Run the WAIT versus polling benchmark as a separate pin test')
    suite.add_argument('--concurrent-stress', action='store_true',
                       help='Run the concurrent mailbox and monitor stress test separately')
    suite.add_argument('--fault-recovery', action='store_true',
                       help='Run the delayed inspection and fault recovery pin test separately')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    name = 'summary.json'
    if args.wait_benchmark:
        name = 'wait-benchmark.json'
    elif args.concurrent_stress:
        name = 'concurrent-stress.json'
    elif args.fault_recovery:
        name = 'fault-recovery.json'
    output = args.output or WORK / name
    result = run(args)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    count = len(result['tests_ns'])
    print(f"{count} pin test{'s' if count != 1 else ''} passed, {result['simulated_ns']} ns. See {output}")


if __name__ == '__main__':
    main()
