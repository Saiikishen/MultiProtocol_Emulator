"""Reproduce software-model occupancy and cycle counts; no hardware PPA claims."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator.assembler import assemble
from emulator.model import Machine


def report():
    examples = []
    for name in ('uart_tx', 'i2c_wait', 'modbus_crc'):
        source = ROOT / 'firmware/examples' / f'{name}.asm'
        words = assemble(source.read_text(encoding='utf-8'))
        machine = Machine()
        machine.load(0, words)
        if name != 'modbus_crc':
            machine.configure_pins(0, 1, int(name == 'i2c_wait'))
        else:
            message = bytes.fromhex('01030000000a')
            machine.write_data(0, 0, len(message))
            for address, byte in enumerate(message, 1):
                machine.write_data(0, address, byte)
        machine.start(0)
        instructions = 0
        transitions = []
        previous = (0, 0)
        for _ in range(60000):
            instructions += machine.cores[0].phase == 'EXEC'
            inputs = int(machine.cycle >= 19) if name == 'i2c_wait' else 255
            frame = machine.tick(inputs)
            current = (frame.output, frame.oe)
            if current != previous:
                transitions.append({'cycle': frame.cycle, 'output': frame.output, 'enable': frame.oe})
                previous = current
            if not machine.cores[0].running:
                break
        if machine.cores[0].running or machine.cores[0].snapshot is not None:
            raise RuntimeError(f'{name}: unexpected nontermination or failure record')
        if name == 'i2c_wait' and machine.cores[0].regs[0] != 1:
            raise RuntimeError('I2C deadline-edge event did not win')
        if name == 'modbus_crc' and machine.cores[0].data[255] != 0xcdc5:
            raise RuntimeError('CRC fixture result mismatch')
        addresses = [i for i, value in enumerate(machine.cores[0].data) if value is not None]
        examples.append({
            'example': name,
            'source': source.relative_to(ROOT).as_posix(),
            'program_words': len(words), 'program_bytes': 4*len(words),
            'program_capacity_words': machine.program_words,
            'initialized_data_words': len(addresses),
            'highest_initialized_data_address': max(addresses, default=None),
            'data_capacity_words': machine.data_words,
            'system_ticks_through_halt': machine.cycle,
            'executed_instructions': instructions,
            'r0_at_halt': machine.cores[0].regs[0],
            'gpio_changes': transitions,
            'program_sha256': hashlib.sha256(b''.join(w.to_bytes(4, 'little') for w in words)).hexdigest(),
        })
    paths = sorted([*ROOT.glob('emulator/*.py'), *ROOT.glob('firmware/examples/*.asm'),
                    *ROOT.glob('tests/*.py'), ROOT / 'tools/report_model.py'])
    return {
        'scope': 'Provisional v0.1 Python model only; no synthesized emulator RTL or bus-speed claim',
        'ci_source_sha': os.environ.get('GITHUB_SHA'),
        'source_files_sha256': {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
        'candidate_storage_bits_two_cores': 2*(256*32 + 256*16),
        'examples': examples,
        'limits': [
            'These are small example programs, not complete protocol stacks or minimum capacity measurements.',
            'The CRC result slot at address255 is a fixture choice, not evidence that256 datawords are necessary.',
            'Inputs are already synchronized; host APIs do not implement the serial SPI loader.',
            'Physical reports apply only to the separate template-adder baseline.'
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'reports/model_examples_v0.1.json')
    args = parser.parse_args()
    result = report()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8', newline='\n')
    for item in result['examples']:
        print(f"{item['example']}: {item['program_words']} words / {item['program_bytes']} bytes, "
              f"{item['system_ticks_through_halt']} ticks")
    print(f'Wrote {args.output}')


if __name__ == '__main__':
    main()
