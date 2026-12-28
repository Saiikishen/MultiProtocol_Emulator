"""Compare complete Day 19 cocotb logs for RTL and routed functional gates.

Use fresh builds. Pass one complete log per view or one log per filtered test.
Run cocotb_tools.check_results on each XML file separately.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

if __package__:
    from .run_routed_gates import TESTS
else:
    from run_routed_gates import TESTS


# Standard 20 MHz workload. The pin test checks the actual samples and complete
# response. These expectations guard against missing or mislabeled experiments.
# Columns are sample count, rule ID, and interval (zeroes for an empty slot).
EXPECTED = {
    'uart_8e1': (9744, 1, 174),
    **{f'spi_mode{mode}': (2570, 1, 2470) for mode in range(4)},
    'i2c_137': (11320, 1, 137),
    'i2c_129': (11312, 0, 0),
    'i2c_130': (11313, 0, 0),
    'i2c_131': (11314, 1, 131),
    'i2c_stalled': (2995, 3, 355),
}


def collect(logs, *, gates):
    """Require all four pin tests and all ten comparisons, exactly once."""
    passed = Counter()
    rows = {}
    for log in logs:
        compile_lines = [line for line in log.splitlines() if 'iverilog -o ' in line]
        if (len(compile_lines) != 1
                or ('-DGL_TEST' in compile_lines[0]) != gates
                or ('gate_level_netlist.v' in compile_lines[0]) != gates
                or ('src/mpe_system.v' in compile_lines[0]) == gates):
            raise ValueError('Expected a fresh ' + ('gate' if gates else 'RTL') + ' build')
        names = re.findall(r'cocotb\.regression\s+test\.(\w+) passed\s*$', log, re.M)
        summaries = re.findall(r'TESTS=(\d+)\s+PASS=(\d+)\s+FAIL=(\d+)\s+SKIP=(\d+)', log)
        count = str(len(names))
        if not names or summaries != [(count, count, '0', '0')]:
            raise ValueError('Missing, incomplete or failing pin test results')
        passed.update(names)
        for line in log.splitlines():
            if 'ISOLATION ' not in line:
                continue
            match = re.fullmatch(r'(\w+) samples=(\d+) sha256=([0-9a-f]{64}) record=([0-9a-f]{48})',
                                 line.split('ISOLATION ', 1)[1].strip())
            if not match:
                raise ValueError('Malformed isolation result')
            label, count, digest, raw = match.groups()
            if label not in EXPECTED or label in rows:
                raise ValueError(f'Unknown or duplicate comparison {label}')
            record = bytes.fromhex(raw)
            samples, rule, interval = EXPECTED[label]
            if rule:
                valid = (record[:3] == bytes([1, rule, 1 << (rule - 1)])
                         and int.from_bytes(record[4:8], 'little') == interval and record[-1] == 3)
            else:
                valid = record == bytes(23) + b'\x03'
            if int(count) != samples or not valid:
                raise ValueError(f'Unexpected sample count or monitor result for {label}')
            rows[label] = {'samples': samples, 'trace_sha256': digest, 'read_monitor_hex': raw}
    if passed != Counter(TESTS):
        raise ValueError(f'Expected exactly one pass for each test, got {dict(passed)}')
    if rows.keys() != EXPECTED.keys():
        raise ValueError(f'Missing comparisons {sorted(EXPECTED.keys() - rows.keys())}')
    return rows


def compare(rtl_logs, gate_logs):
    rtl = collect(rtl_logs, gates=False)
    gates = collect(gate_logs, gates=True)
    for label in EXPECTED:
        if rtl[label] != gates[label]:
            raise ValueError(f'RTL and gates disagree on {label}')
    return {'status': 'pass', 'paired_samples_per_view': sum(row['samples'] for row in rtl.values()),
            'comparisons': {name: rtl[name] for name in EXPECTED}}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rtl', nargs='+', type=Path, required=True)
    parser.add_argument('--gates', nargs='+', type=Path, required=True)
    args = parser.parse_args()
    result = compare((p.read_text(encoding='utf-8') for p in args.rtl),
                     (p.read_text(encoding='utf-8') for p in args.gates))
    print(json.dumps(result, indent=2))
