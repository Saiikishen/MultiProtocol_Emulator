"""Estimate area with Yosys + ABC. Run python3 tools/map_emulator.py [--offline]."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parents[1]
WORK = Path('reports/local/day7-audit')
# LibreLane 3.1.0rc1's IHP pin. Both files match the earlier 8x4 baseline too.
REVISION = 'e73adb4045731ddec21634146d536380057f6a26'
BASE = f'https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/{REVISION}/ihp-sg13cmos5l'
LIB = 'libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib'
EXCLUDE = 'libs.tech/librelane/sg13cmos5l_stdcell/synth_exclude.cells'
PINS = {
    LIB: '34163f3e7de9f854afac57332ba06f1739b78e7ac35660a8a5ddd39c570124ad',
    EXCLUDE: '2f54a4f8fb71ca60c1655aed4704874819a7e27c2b87ef1b0c28e9805a6e1f14',
}
MACRO = 'RM_IHPSG13_1P_512x32_c2_bm_bist'


def fetch(name, offline):
    path = ROOT / WORK / Path(name).name
    if not path.exists() and not offline:
        with urlopen(f'{BASE}/{name}', timeout=60) as response:
            data = response.read()
    else:
        data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != PINS[name]:
        raise ValueError(f'Wrong PDK file digest for {name}')
    if not path.exists():
        path.write_bytes(data)
    return data.decode()


def manifest(root=ROOT):
    # Accept the template's quoted, one-file-per-line format. Reject unexpected
    # syntax instead of silently dropping an input or passing it to Yosys.
    info = (root / 'info.yaml').read_text()
    top = re.search(r'^  top_module: "(\w+)"$', info, re.M)
    if not top or not re.search(r'^  tiles: "8x4"$', info, re.M):
        raise ValueError('Expected a named top module and the 8x4 footprint')
    entries = info.split('  source_files:\n', 1)[1].split('\n\n', 1)[0].splitlines()
    items = [re.fullmatch(r'    - "(\w+\.v)"', line) for line in entries]
    if not items or not all(items):
        raise ValueError('Expected a quoted Verilog source list in info.yaml')
    return top[1], ['src/' + item[1] for item in items]


def map_design(root, offline, *, keep_names=False):
    """Map one staged RTL tree. Reuse the pinned PDK cache across runs."""
    work = root / WORK
    work.mkdir(exist_ok=True, parents=True)
    design, sources = manifest(root)
    inputs = sources + ['info.yaml', 'src/config.json', 'tools/map_emulator.py']
    hashes = {p: hashlib.sha256((root / p).read_bytes()).hexdigest() for p in inputs}
    config = json.loads((root / 'src/config.json').read_text())
    instances = sorted(config['MACROS'][MACRO]['instances'])

    # The pinned Liberty has two-space cell blocks. Exclude these masters for
    # both flop and combinational mapping, and verify none survive in the design.
    (ROOT / WORK).mkdir(exist_ok=True, parents=True)
    raw = fetch(LIB, offline)
    excluded = set(fetch(EXCLUDE, offline).split())
    filtered = re.sub(r'^  cell \((\w+)\) \{.*?^  \}$',
                      lambda m: '' if m[1] in excluded else m[0], raw, flags=re.M | re.S)
    if any(f'cell ({cell})' in filtered for cell in excluded):
        raise ValueError('Failed to remove a synthesis exclusion')
    (work / 'screen.lib').write_text(filtered)
    lib = (WORK / 'screen.lib').as_posix()
    commands = [
        f'read_liberty -lib -ignore_miss_func {lib}',
        'read_verilog -DSYNTHESIS ' + ' '.join(sources),
        f'hierarchy -check -top {design}', f'synth -flatten -noabc -top {design}',
        f'dfflibmap -liberty {lib}', f'abc -liberty {lib}', 'clean' if keep_names else 'clean -purge',
        'check -assert', f'stat -liberty {lib}', f'write_json {WORK.as_posix()}/screen.json',
        f'write_verilog -noattr {WORK.as_posix()}/gate_level_netlist.v',
    ]
    (work / 'screen.ys').write_text('\n'.join(commands) + '\n')
    subprocess.run(['yosys', '-q', '-l', work / 'screen.log', '-s', work / 'screen.ys'],
                   cwd=root, check=True)
    cells = json.loads((work / 'screen.json').read_text())['modules'][design]['cells']
    macros = sorted(name for name, cell in cells.items() if cell['type'] == MACRO)
    if len(macros) != 2 or macros != instances:
        raise ValueError(f'Expected both configured SRAMs after flattening, found {macros}')
    counts = Counter(c['type'] for c in cells.values() if c['type'] != MACRO)
    areas = {name: float(area) for name, area in re.findall(
        r'^  cell \((\w+)\) \{\s+area\s*:\s*([0-9.]+)', filtered, re.M)}
    unknown = set(counts) - areas.keys()
    if unknown or excluded.intersection(counts):
        raise ValueError(f'Unmapped or excluded cells: {unknown | excluded.intersection(counts)}')
    mapped = sum(areas[cell] * count for cell, count in counts.items())
    # Outline dimensions in microns from the 8x4 DEF and the 512x32 SRAM LEF.
    die = 1724.16 * 710.64
    sram = len(macros) * 416.64 * 191.34
    return {
        'scope': 'Pre-placement Yosys/ABC area screen of the complete Tiny Tapeout wrapper',
        'design': design, 'source_files_sha256': hashes,
        'yosys': subprocess.check_output(['yosys', '-V'], text=True).strip(),
        'commands': commands, 'pdk_base': BASE, 'pdk_files_sha256': PINS,
        'excluded_cells': sorted(excluded), 'macro': MACRO, 'instance_names': macros,
        'mapped_standard_cells': sum(counts.values()), 'counts': dict(sorted(counts.items())),
        'mapped_area_um2': round(mapped, 4), 'die_um2': round(die, 4),
        'sram_um2': round(sram, 4), 'mapped_plus_sram_um2': round(mapped + sram, 4),
        'mapped_plus_sram_percent_die': round(100 * (mapped + sram) / die, 4),
        'limits': [
            'Default ABC mapping differs from LibreLane synthesis. SRAMs contribute LEF outlines only.',
            'Full die area is the denominator. The estimate excludes halos, power, ties, CTS, fill and routing.',
            'No physical, timing, DRC, LVS or shuttle acceptance claim.',
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--offline', action='store_true', help='Use cached PDK files only')
    parser.add_argument('--output', type=Path, default=ROOT / WORK / 'area_screen.json',
                        help='Write the estimate here. Defaults to the local work directory.')
    args = parser.parse_args()
    result = map_design(ROOT, args.offline)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(f"{result['mapped_standard_cells']} standard cells + {len(result['instance_names'])} SRAMs occupy "
          f"{result['mapped_plus_sram_percent_die']}% of the die by outline. See {args.output}")


if __name__ == '__main__':
    main()
