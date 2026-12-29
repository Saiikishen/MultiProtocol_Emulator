"""Load and run UART TX and a bit counter through the byte-level host model."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator.assembler import assemble
from emulator.host import Command, HostClient, HostEndpoint
from emulator.model import Machine
from tools.bit_count_fixture import EXPECTED_COUNT, PEER_BYTES


def run_demo():
    machine = Machine()
    endpoint = HostEndpoint(machine)
    host = HostClient(endpoint)
    info = host.transact(Command.INFO).payload
    if info != bytes([1, 2, 32, 4, 2, 2, 8, 16]) + (256).to_bytes(4, 'little') * 2:
        raise RuntimeError('unexpected host geometry')
    host.transact(Command.CONFIG_PINS, core=0, payload=bytes([1, 0]))
    programs = {}
    for core, name in enumerate(('uart_tx', 'bit_count')):
        words = assemble((ROOT / 'firmware/examples' / f'{name}.asm').read_text(encoding='utf-8'))
        host.load_program(core, words)
        programs[name] = len(words)
    data = [len(PEER_BYTES), *PEER_BYTES]
    host.transact(Command.WRITE_DATA, core=1, address=0, count=len(data),
                  payload=b''.join(value.to_bytes(2, 'little') for value in data))
    host.transact(Command.START_BOTH, payload=bytes(4))
    frames, transitions, halt_ticks = [], [], [None, None]
    previous = (0, 0)
    for _ in range(2000):
        frame = machine.tick()
        frames.append(frame)
        pins = (frame.output, frame.oe)
        if pins != previous:
            transitions.append({'cycle': frame.cycle, 'output': pins[0], 'enable': pins[1]})
            previous = pins
        for core in range(2):
            if not machine.cores[core].running and halt_ticks[core] is None:
                halt_ticks[core] = machine.cycle
        if machine.cycle % 32 == 0:
            for core in range(2):
                host.transact(Command.STATUS, core=core)
        if all(tick is not None for tick in halt_ticks):
            break
    else:
        raise RuntimeError('demo did not terminate within its tick budget')
    # Independently check every tick of the expected 8N1 frame, not just edges.
    bit_values = [0] + [(0xa5 >> bit) & 1 for bit in range(8)] + [1]
    for bit_index, expected in enumerate(bit_values):
        for cycle in range(25 + 16 * bit_index, 25 + 16 * (bit_index + 1)):
            frame = frames[cycle]
            if frame.output & 1 != expected or frame.oe & 1 != 1:
                raise RuntimeError(f'UART mismatch at model cycle {cycle}')
    result = host.transact(Command.READ_DATA, core=1, address=255, count=1).payload
    if result != EXPECTED_COUNT.to_bytes(2, 'little') or halt_ticks != [188, 871]:
        raise RuntimeError('bit count or workload timing differs from the reference fixtures')
    snapshots = [host.transact(Command.READ_SNAPSHOT, core=core).payload for core in range(2)]
    if any(record != bytes(12) for record in snapshots):
        raise RuntimeError('unexpected first-failure record')
    if frames[-1].oe:
        raise RuntimeError('pins still driven after halt')
    paths = sorted([*ROOT.glob('emulator/*.py'), *ROOT.glob('firmware/examples/*.asm'),
                    ROOT / 'tools/run_host_demo.py', ROOT / 'tools/bit_count_fixture.py'])
    return {
        'scope': 'Byte-level host model and cycle-level engines; no SPI RTL, CDC or baud-rate proof',
        'ci_source_sha': os.environ.get('GITHUB_SHA'),
        'source_files_sha256': {
            path.relative_to(ROOT).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in paths
        },
        'program_words': programs,
        'halt_ticks': {'core0_uart_tx': halt_ticks[0], 'core1_bit_count': halt_ticks[1]},
        'uart_byte': '0xa5',
        'uart_ticks_per_bit': 16,
        'uart_frame_ticks_checked': 160,
        'bit_count_input_hex': PEER_BYTES.hex(),
        'peer_bit_count': int.from_bytes(result, 'little'),
        'first_failure_records_present': False,
        'gpio_changes': transitions,
        'limits': [
            'Host exchanges occur between ticks and have no modeled serial duration or CDC latency.',
            'UART sends a single byte while the second core counts set bits in private SRAM.',
            'All program loads, data initialization and control use the binary host command interface.',
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'reports/local/host_demo.json')
    args = parser.parse_args()
    result = run_demo()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(f"UART A5 verified over 160 frame ticks. Core 1 counted {result['peer_bit_count']} set bits.")
    print('Core 0 halted after 188 ticks and core 1 after 871 ticks with no failure records.')
    print(f'Wrote {args.output}')


if __name__ == '__main__':
    main()
