"""Map the Day 17 and current fabrication tops under matching Yosys/ABC settings."""
import argparse
from functools import cache
from graphlib import TopologicalSorter
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.map_emulator import MACRO, WORK, manifest, map_design

BASELINE = 'b42f20ce0f247c52bca4895836016b2774381e8e'
OUT = ROOT / 'reports/local/monitor-area'
MONITOR = 'system_i.monitor_i.'


def stage(directory, revision=None):
    """Read only the manifest-selected files. Both stages use the current mapper."""
    def copy(name):
        if revision:
            data = subprocess.check_output(['git', 'show', f'{revision}:{name}'], cwd=ROOT)
        else:
            data = (ROOT / name).read_bytes()
        (directory / name).write_bytes(data)

    (directory / 'src').mkdir(parents=True, exist_ok=True)
    (directory / 'tools').mkdir(exist_ok=True)
    (directory / 'tools/map_emulator.py').write_bytes((ROOT / 'tools/map_emulator.py').read_bytes())
    copy('info.yaml')
    copy('src/config.json')
    for source in manifest(directory)[1]:
        copy(source)


def connectivity(module):
    """Treat registers and SRAMs as boundaries. Count one level per mapped gate."""
    gates, flops, reads, writes, labels = {}, {}, set(), {}, {}
    for name, wire in sorted(module['netnames'].items(), key=lambda item: -len(item[0])):
        if not wire['hide_name']:
            for index, bit in enumerate(wire['bits']):
                labels[bit] = name if len(wire['bits']) == 1 else f'{name}[{index}]'
    for name, cell in module['cells'].items():
        pins = cell['connections']
        if cell['type'] == MACRO:
            reads.update(pins['A_DOUT'])
            for pin in ('A_MEN', 'A_REN', 'A_WEN', 'A_ADDR', 'A_DIN', 'A_BM'):
                for index, bit in enumerate(pins[pin]):
                    if isinstance(bit, int):
                        writes[f'{name}.{pin}[{index}]'] = bit
        elif 'CLK' in pins:
            if pins['CLK'] != module['ports']['clk']['bits'] or 'D' not in pins or 'Q' not in pins:
                raise ValueError(f'Unexpected sequential cell {name}')
            flops[pins['Q'][0]] = pins['D'][0]
        else:
            inputs = [bit for pin, direction in cell['port_directions'].items() if direction == 'input'
                      for bit in pins[pin] if isinstance(bit, int)]
            for pin, direction in cell['port_directions'].items():
                if direction == 'output':
                    for bit in pins[pin]:
                        gates[bit] = inputs
    return gates, flops, reads, writes, labels


def inspect(module, monitored):
    gates, flops, reads, writes, labels = connectivity(module)
    order = tuple(TopologicalSorter(gates).static_order())

    def registered(prefix, fields):
        found = set()
        for name, width in fields.items():
            bits = module['netnames'][prefix + name]['bits']
            if len(bits) != width or not set(bits) <= flops.keys():
                raise ValueError(f'{prefix}{name} is not a retained {width}-bit register')
            found.update(bits)
        if len(found) != sum(fields.values()):
            raise ValueError(f'Unexpected aliases in {prefix}{list(fields)}')
        return found

    @cache
    def paths(sources):
        # Each value identifies the depth and original launch bit. External
        # inputs, constants and clocks cannot start synchronous data paths.
        result = {bit: (0, bit) for bit in sources}
        for bit in order:
            best = max((result[i] for i in gates.get(bit, ()) if i in result), default=None)
            if best is not None:
                result[bit] = (best[0] + 1, best[1])
        return result

    def longest(sources, endpoints):
        distances = paths(frozenset(sources))
        ends = endpoints if isinstance(endpoints, dict) else {
            labels.get(q, f'net_{q}'): flops[q] for q in endpoints}
        candidates = [(*distances[d], name) for name, d in ends.items() if d in distances]
        if not candidates:
            raise ValueError('Expected a connected synchronous path')
        depth, launch, capture = max(candidates)
        return {'levels': depth, 'from': labels.get(launch, f'net_{launch}'), 'to': capture}

    cores = registered('system_i.engines.', {f'cores[{i}].engine.registers': 128 for i in range(2)})
    sync = registered('system_i.', {'pin_sync': 8})
    retained = {'flip_flops': len(flops), 'core_register_file_bits': len(cores)}
    levels = {'register_to_register': longest(flops, flops.keys()),
              'sram_to_register': longest(reads, flops.keys()),
              'register_to_sram': longest(flops, writes)}
    if monitored:
        config = registered(MONITOR, {'pin_a': 3, 'pin_b': 3, 'start_level': 1, 'response_level': 1,
                                     'i2c': 1, 'enable': 3, 'width_min': 16, 'width_max': 16,
                                     'window_min': 16, 'window_max': 16, 'deadline': 16, 'armed': 1})
        counters = registered(MONITOR + 'rules.', {'width_age': 17, 'window_age': 17, 'remaining': 16})
        record = registered(MONITOR + 'first_violation.', {
            'record_valid': 1, 'record_rule': 2, 'record_hits': 3, 'record_interval': 17,
            'record_timestamp': 32, 'record_pins': 8, 'record_pc': 34, 'record_phase': 6,
            'record_running': 2, 'record_mailbox_counts': 4})
        nets = module['netnames']
        for field in ('pins', 'timestamp', 'pc', 'phase', 'running', 'mailbox_counts'):
            bus = 'pin_sync' if field == 'pins' else field
            if nets[MONITOR + field]['bits'] != nets['system_i.' + bus]['bits']:
                raise ValueError(f'Unexpected monitor connection for {field}')
        response = set(nets['system_i.controller.response_bytes']['bits']) & flops.keys()
        # Walk each response D input back to its sequential startpoints.
        cone = {flops[q] for q in response}
        for bit in reversed(order):
            if bit in cone:
                cone.update(gates.get(bit, ()))
        if not record <= cone:
            raise ValueError('One or more monitor bits cannot reach an SPI response register')
        retained.update(config_and_arm_bits=len(config), counter_bits=len(counters),
                        record_bits_reaching_response=len(record))
        levels.update(register_to_record=longest(flops, record), pin_sync_to_record=longest(sync, record),
                      counter_to_record=longest(counters, record), record_to_response=longest(record, response))
    return {'retained': retained, 'longest_combinational_paths': levels}


def check_configurations(reference, candidate):
    """Keep the comparison strict for synthesis. These maps do not run OpenROAD."""
    ignored = {'//', 'GRT_ADJUSTMENT', 'OPENROAD_THREADS'}
    def inputs(config):
        return {k: v for k, v in config.items() if k not in ignored}
    if inputs(reference) != inputs(candidate):
        raise ValueError('The implementation configuration changed outside routing settings')


def run(offline):
    results = {}
    for name, revision in [('day17', BASELINE), ('integrated', None)]:
        directory = OUT / name
        stage(directory, revision)
        mapped = map_design(directory, offline, keep_names=True)
        module = json.loads((directory / WORK / 'screen.json').read_bytes())['modules'][mapped['design']]
        mapped.update(inspect(module, monitored=revision is None))
        results[name] = mapped
    old, new = results['day17'], results['integrated']
    for key in ('design', 'yosys', 'pdk_files_sha256', 'excluded_cells', 'instance_names', 'die_um2', 'sram_um2'):
        if old[key] != new[key]:
            raise ValueError(f'Unmatched mapping inputs for {key}')
    check_configurations(*(json.loads((OUT / name / 'src/config.json').read_bytes())
                           for name in ('day17', 'integrated')))
    return {
        'scope': 'Matched pre-placement maps of both Tiny Tapeout wrappers including SPI and SRAMs',
        'reference_commit': BASELINE,
        'runner_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'change': {
            'standard_cells': new['mapped_standard_cells'] - old['mapped_standard_cells'],
            'flip_flops': new['retained']['flip_flops'] - old['retained']['flip_flops'],
            'mapped_area_um2': round(new['mapped_area_um2'] - old['mapped_area_um2'], 4),
            'mapped_area_percent_increase': round(100 * (new['mapped_area_um2'] / old['mapped_area_um2'] - 1), 4),
            'die_percentage_points': round(new['mapped_plus_sram_percent_die'] - old['mapped_plus_sram_percent_die'], 4),
        },
        'limits': [
            'Global routing reserve and OpenROAD thread count do not enter the Yosys/ABC area comparison.',
            'Changes include host control, readback and whole-design remapping.',
            'Levels count combinational cells on structural paths. No sensitization, cell delays, wire loads or STA.',
            'SRAM outputs and inputs terminate separate paths. Macro delays are excluded.',
        ],
        **results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--offline', action='store_true', help='Use cached Day 7 PDK files only')
    parser.add_argument('--output', type=Path, default=OUT / 'result.json')
    args = parser.parse_args()
    result = run(args.offline)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(f"Mapped area change {result['change']['mapped_area_percent_increase']:+.4f}% "
          f"with both SRAMs and all 109 monitor bits retained. See {args.output}")


if __name__ == '__main__':
    main()
