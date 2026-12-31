"""Exercise the firmware buffer boundaries on the real cores and pinned IHP SRAMs."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator import i2c, spi, uart
from emulator.assembler import assemble
from tools.fetch_sram_models import DEFAULT_DIRECTORY, FILES, fetch_models

OUTPUT = ROOT / 'reports/local/day24/rtl'
RTL = ('mpe_core', 'mpe_dual_core', 'mpe_core_memory', 'mpe_dual_memory')


def write_hex(path, words):
    path.write_text(''.join(f'{word:08x}\n' for word in words), encoding='ascii', newline='\n')


def i2c_bus(tx, rx):
    """Per SCL rise, bit 1 is controller SDA release and bit 0 is target SDA release."""
    def send(byte):
        for shift in reversed(range(8)):
            yield 1 | ((byte >> shift & 1) << 1)
        yield 2  # target ACK

    yield from send(0xa0)
    for byte in tx:
        yield from send(byte)
    yield 3  # raise SCL before repeated START
    yield from send(0xa1)
    for index, byte in enumerate(rx):
        for shift in reversed(range(8)):
            yield 2 | (byte >> shift & 1)
        yield 3 if index == len(rx) - 1 else 1  # final NACK, otherwise ACK
    yield 1  # raise SCL before STOP


def fixtures(output):
    programs = {
        'tx': assemble(uart.tx_source('8E1', 115200)),
        'rx': assemble(uart.rx_source('8E1', 115200)),
        'spi': assemble(spi.controller_source(0, 50, 63, 57)),
        'i2c': assemble(i2c.controller_source(timeout=256)),
    }
    for name, program in programs.items():
        write_hex(output / f'{name}.hex', program)
    tx = [(73 * i + 0x55) & 255 for i in range(254)]
    rx = [(37 * i + 0xc3) & 255 for i in range(125)]
    bus = list(i2c_bus(tx[:125], rx))
    write_hex(output / 'sda.hex', bus)
    # Each 256-word input bank starts with distinct poison in every unused slot.
    # Compare every word, including the high bytes on unchanged TX records.
    poison = [0xc000 + i for i in range(256)]
    payload = [0xa500 | byte for byte in tx]
    cases = {}

    def bank(name, before, after):
        assert len(before) == len(after) == 256
        write_hex(output / f'{name}.hex', before + after)

    for n in (253, 254):
        name = f'uart_{n}'
        words = [n, *payload[:253], *poison[254:]]
        bank(name + '_tx', words, words)
        initial = [n, *poison[1:]]
        result = tx[:253] if n == 253 else poison[1:254]
        bank(name + '_rx', initial, [n, *result, 0, n if n == 253 else 0])
        cases[name] = ('UART', n == 253)
    for n in (254, 255):
        name = f'spi_{n}'
        result = [byte ^ 255 for byte in tx] if n == 254 else payload
        bank(name, [n, *payload, poison[-1]], [n, *result, n if n == 254 else 0])
        cases[name] = ('SPI', n == 254)
    for nt, nr in ((125, 125), (126, 125), (125, 126)):
        name = f'i2c_{nt}_{nr}'
        legal = nt == nr == 125
        header = [0x50, nt, nr, *payload[:125]]
        result = [*rx, nt, nr, 0] if legal else [*poison[128:253], 0, 0, 5]
        bank(name, [*header, *poison[128:]], [*header, *result])
        cases[name] = ('I2C', legal)
    params = {key.upper() + '_WORDS': len(program) for key, program in programs.items()}
    params['SDA_RISES'] = len(bus)
    calls = [f'run_case("{name}", {protocol}, {int(valid)});'
             for name, (protocol, valid) in cases.items()]
    (output / 'capacity.vh').write_text(
        ''.join(f'localparam integer {k} = {v};\n' for k, v in params.items())
        + 'initial begin\n    ' + '\n    '.join(calls) + '\n    $finish;\nend\n',
        encoding='ascii', newline='\n')
    return cases, params


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--offline', action='store_true')
    parser.add_argument('--output', type=Path, default=OUTPUT)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    models = fetch_models(DEFAULT_DIRECTORY, offline=args.offline)
    cases, params = fixtures(output)
    subprocess.run(['iverilog', '-g2012', '-Wall', '-DFUNCTIONAL', '-s', 'tb_capacity',
                    '-o', 'capacity.vvp', *(ROOT / f'src/{name}.v' for name in RTL),
                    *(DEFAULT_DIRECTORY / name for name in FILES),
                    ROOT / 'test/core/tb_capacity.v'], cwd=output, check=True, timeout=60)
    simulation = subprocess.run(['vvp', '-n', 'capacity.vvp'], cwd=output, timeout=300,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    print(simulation.stdout, end='')
    (output / 'simulation.log').write_text(simulation.stdout, encoding='utf-8', newline='\n')
    simulation.check_returncode()
    passes = re.findall(r'^PASS (\w+) ticks=(\d+)$', simulation.stdout, re.MULTILINE)
    if [name for name, _ in passes] != list(cases):
        raise RuntimeError('incomplete capacity simulation')
    report = {
        'command': 'python3 tools/run_capacity_rtl.py --offline',
        'scope': 'mpe_dual_core, direct control and memory ports, functional IHP SRAM, ideal GPIO peers',
        'pdk_revision': models['revision'],
        'profiles': ['UART 8E1 115200 TX to RX', 'SPI mode 0 half/setup/hold 50/63/57 ticks, inverted MISO',
                     'I2C address 0x50, repeated START, no stretch, timeout 256'],
        'checks': ['Program and all 256 data words read back per active core after halt',
                   'No core fault, released pins, no transfer for oversized lengths',
                   'SPI MOSI bits and I2C SDA drive/release checked on rising clocks'],
        'limits': 'No host SPI transport, pad synchronizers, physical timing or hardware in this test.',
        'fixture_sizes': params,
        'passed': [{'case': name, 'expected': 'transfer' if cases[name][1] else 'reject',
                    'execution_ticks': int(ticks)} for name, ticks in passes],
    }
    (output / 'capacity_rtl.json').write_text(json.dumps(report, indent=2) + '\n',
                                              encoding='utf-8', newline='\n')


if __name__ == '__main__':
    main()
