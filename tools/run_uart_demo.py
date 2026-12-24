"""D1. Load separate UART streams, compare each alone and together, export images."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator.assembler import assemble
from emulator.host import Command, HostClient, HostEndpoint
from emulator.model import Machine
from emulator.uart import BAUDS, CLOCK_HZ, FORMATS, MAX_RECORDS, bit_ticks, rx_source, tx_source


def serial_bits(data, framing):
    """Independent wire specification. Bit 0 goes first on the wire."""
    cells = bytearray()
    for value in data:
        cells.append(0)
        cells.extend(int(bit) for bit in f'{value:08b}'[::-1])
        if framing == '8E1':
            cells.append(value.bit_count() % 2)
        cells.append(1)
        if framing == '8N2':
            cells.append(1)
    return cells


def write_words(host, core, words):
    for address in range(0, len(words), 16):
        chunk = words[address:address + 16]
        host.transact(Command.WRITE_DATA, core, address, len(chunk),
                      b''.join(word.to_bytes(2, 'little') for word in chunk))


def read_words(host, address, count):
    words = []
    while count:
        length = min(count, 16)
        raw = host.transact(Command.READ_DATA, 1, address, length).payload
        if len(raw) != 2 * length:
            raise RuntimeError('short UART data read')
        words.extend(int.from_bytes(raw[i:i + 2], 'little') for i in range(0, len(raw), 2))
        address += length
        count -= length
    return words


def _trial(active, programs, data, expected_tx, incoming, baud, ppm):
    machine = Machine()
    host = HostClient(HostEndpoint(machine))
    for core in active:
        host.transact(Command.CONFIG_PINS, core, payload=bytes([int(core == 0), 0]))
        host.load_program(core, programs[core])
        write_words(host, core, data[core])
    if len(active) == 2:
        host.transact(Command.START_BOTH, payload=bytes(4))
    else:
        host.transact(Command.START, active[0])

    # The external source has its own phase and fractional clock. Do not use
    # the emulator's rounded divider to generate the input waveform.
    ticks = bit_ticks(baud)
    start = ticks + 37
    rate = baud * (1_000_000 + ppm)
    scale = CLOCK_HZ * 1_000_000
    rx_end = start + (len(incoming) * scale + rate - 1) // rate
    tx_end = 1 + ticks * len(expected_tx)
    deadline = max(tx_end, rx_end) + ticks
    edges, previous = [], (0, 0)
    halts = {}
    for cycle in range(deadline):
        pos = (cycle - start) * rate // scale
        level = incoming[pos] if 1 in active and 0 <= pos < len(incoming) else 1
        frame = machine.tick(0xfd | (level << 1))
        driven = 0 in active and 1 <= cycle < tx_end
        expected = expected_tx[(cycle - 1) // ticks] if driven else 0
        pins = (frame.oe, frame.output)
        if pins != (int(driven), expected):
            raise RuntimeError(f'wrong TX at tick {cycle}: {pins}')
        if pins != previous:
            edges.append([cycle, *pins])
            previous = pins
        if cycle == 3 * ticks:
            for core in active:
                if host.transact(Command.STATUS, core).payload[:2] != b'\x01\x01':
                    raise RuntimeError(f'core {core} stopped early')
        for core in active:
            if not machine.cores[core].running:
                halts.setdefault(core, cycle)
        if len(halts) == len(active):
            break
    else:
        raise RuntimeError(f'UART exceeded {deadline} ticks')
    for core in active:
        if host.transact(Command.READ_SNAPSHOT_EXT, core).payload != bytes(14):
            raise RuntimeError(f'core {core} captured an unexpected failure')
    if 0 in active and halts[0] != tx_end:
        raise RuntimeError('TX did not hold its final stop or release on time')
    records = []
    if 1 in active:
        count = data[1][0]
        if read_words(host, 254, 2) != [0, count]:
            raise RuntimeError('unexpected false starts or incomplete record count')
        records = read_words(host, 1, count)
    return edges, records, halts


def run_demo(framing='8E1', baud=115200, tx=b'\x00\xff\xa5\x13\x81',
             rx=b'\x93\x00\xe7\x42\xff', ppm=0, output_dir=None):
    """Run D1 through the binary host model. No host SPI time or pad delay."""
    if any(not isinstance(stream, bytes) or not 1 <= len(stream) <= MAX_RECORDS for stream in (tx, rx)):
        raise ValueError(f'each UART stream must contain 1..{MAX_RECORDS} bytes')
    if type(ppm) is not int or abs(ppm) > 20_000:
        raise ValueError('RX source offset must be an integer within +/-20000 ppm')
    sources = [tx_source(framing, baud), rx_source(framing, baud)]
    programs = [assemble(source) for source in sources]
    data = [[len(tx), *tx], [len(rx)]]
    args = (programs, data, bytearray([1]) + serial_bits(tx, framing), serial_bits(rx, framing), baud, ppm)
    solo_tx, _, halt_tx = _trial((0,), *args)
    _, solo_rx, halt_rx = _trial((1,), *args)
    edges, records, halts = _trial((0, 1), *args)
    if solo_tx != edges or halts != {**halt_tx, **halt_rx}:
        raise RuntimeError('running both cores changed a scheduled transition or halt')
    if records != list(rx) or records != solo_rx:
        raise RuntimeError('received bytes or flags differ from the independent stream')
    result = {
        'scope': 'Cycle model with binary host commands and already synchronized RX samples',
        'framing': framing, 'clock_hz': CLOCK_HZ, 'nominal_baud': baud,
        'ticks_per_bit': bit_ticks(baud), 'tx_baud': round(CLOCK_HZ / bit_ticks(baud), 3),
        'rx_source_offset_ppm': ppm, 'tx_hex': tx.hex(), 'rx_hex': rx.hex(),
        'program_words': dict(zip(('tx', 'rx'), map(len, programs))),
        'halt_ticks_alone_and_together': {'tx': halts[0], 'rx': halts[1]},
        'tx_edge_differences': 0, 'rx_record_differences': 0,
        'tx_transitions_tick_enable_value': edges, 'rx_records': records,
    }
    if output_dir is not None:
        directory = Path(output_dir)
        directory.mkdir(exist_ok=True, parents=True)
        for core, role in enumerate(('tx', 'rx')):
            (directory / f'{role}.asm').write_text(sources[core], encoding='ascii', newline='\n')
            for space, words, width in [('program', programs[core], 8), ('data', data[core], 4)]:
                (directory / f'{role}_{space}.hex').write_text(
                    ''.join(f'{word:0{width}x}\n' for word in words), encoding='ascii', newline='\n')
        (directory / 'result.json').write_text(json.dumps(result, indent=2) + '\n', encoding='ascii', newline='\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--framing', choices=FORMATS, default='8E1')
    parser.add_argument('--baud', type=int, choices=BAUDS, default=115200)
    parser.add_argument('--tx', type=bytes.fromhex, default='00ffa51381', metavar='HEX')
    parser.add_argument('--rx', type=bytes.fromhex, default='9300e742ff', metavar='HEX')
    parser.add_argument('--ppm', type=int, default=0, help='Incoming baud offset, -20000 to +20000')
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'reports/local/uart')
    args = parser.parse_args()
    try:
        result = run_demo(**vars(args))
    except ValueError as error:
        parser.error(str(error))
    print(f"D1 {args.framing} at {args.baud} baud passed. TX {result['tx_hex']}, RX {result['rx_hex']}.")
    print(f"Identical isolated and concurrent traces and records. Outputs in {args.output_dir}")


if __name__ == '__main__':
    main()
