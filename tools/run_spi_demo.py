"""Compare a GPIO SPI burst alone and alongside a bit counter, then export firmware."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator.assembler import assemble
from emulator.host import Command, HostClient, HostEndpoint
from emulator.model import Machine
from emulator.spi import MAX_BYTES, SPI_OUTPUTS, controller_source
from emulator.spi_target import SpiTarget
from tools.bit_count_fixture import EXPECTED_COUNT, PEER_BYTES
from tools.firmware_io import read_words, write_words

CLOCK_HZ = 20_000_000


def _trial(program, mode, tx, reply, half, setup, hold, peer):
    machine = Machine()
    host = HostClient(HostEndpoint(machine))
    host.transact(Command.CONFIG_PINS, 0, payload=bytes([SPI_OUTPUTS, 0]))
    host.load_program(0, program)
    write_words(host, 0, [len(tx), *tx])
    host.transact(Command.WRITE_DATA, 0, address=255, count=1, payload=b'\xff\xff')
    if peer:
        counter = (ROOT / 'firmware/examples/bit_count.asm').read_text(encoding='utf-8')
        host.load_program(1, assemble(counter))
        write_words(host, 1, [len(PEER_BYTES), *PEER_BYTES])
        host.transact(Command.START_BOTH, payload=bytes(4))
    else:
        host.transact(Command.START, 0)

    target = SpiTarget(mode, reply, half, setup, hold)
    changes = []
    previous = (0, 0)
    meta = sync = 0
    # Allow the counter to finish even for a one-byte burst.
    budget = max(1000, (16 * len(tx) + 1) * half + setup + hold + 128)
    for tick in range(budget):
        raw = (target.miso << 2) | (previous[1] & SPI_OUTPUTS) | ((tick & 15) << 4)
        # Model two synchronous GPIO input stages, with no analog delay.
        frame = machine.tick(sync)
        sync, meta = meta, raw
        target.observe(tick, frame.output, frame.oe)
        pins = (frame.oe, frame.output)
        if pins != previous:
            changes.append((tick, *pins))
            previous = pins
        if peer and tick == target.selected_tick:
            if host.transact(Command.STATUS, 0).payload[:2] != b'\x01\x01':
                raise RuntimeError('controller stopped before first edge')
        if not any(core.running for core in machine.cores):
            break
    else:
        raise RuntimeError(f'burst exceeded {budget} ticks')

    mosi = target.finish()
    if mosi != tx:
        raise RuntimeError(f'target decoded unexpected MOSI: {mosi.hex()}')
    if read_words(host, 0, 255, 1) != [len(tx)]:
        raise RuntimeError('incomplete transfer count')
    if read_words(host, 0, 1, len(reply)) != list(reply):
        raise RuntimeError('MISO data mismatch')
    for core in range(2 if peer else 1):
        if host.transact(Command.READ_SNAPSHOT_EXT, core).payload != bytes(14):
            raise RuntimeError(f'core {core} captured an unexpected failure')
    if peer and read_words(host, 1, 255, 1) != [EXPECTED_COUNT]:
        raise RuntimeError('unexpected peer bit count')
    return target, changes


def run_demo(mode=0, half_ticks=50, setup_ticks=63, hold_ticks=57,
             tx=b'\x96\x03\x81', reply=b'\x42\xd9\x17', output_dir=None):
    if not isinstance(tx, bytes) or not isinstance(reply, bytes) or not 1 <= len(tx) <= MAX_BYTES:
        raise ValueError(f'TX and reply must be byte strings of length 1..{MAX_BYTES}')
    if len(tx) != len(reply):
        raise ValueError('SPI transfers one byte in each direction at a time')
    source = controller_source(mode, half_ticks, setup_ticks, hold_ticks)
    program = assemble(source)
    args = (program, mode, tx, reply, half_ticks, setup_ticks, hold_ticks)
    _, solo = _trial(*args, peer=False)
    target, concurrent = _trial(*args, peer=True)
    if solo != concurrent:
        raise RuntimeError('peer activity changed SPI pin transitions')
    edges = target.edge_ticks
    report = {
        'scope': 'Digital cycle model with binary host commands and two input stages',
        'mode': mode, 'clock_hz': CLOCK_HZ, 'sck_hz': CLOCK_HZ / (2 * half_ticks),
        'program_words': len(program), 'tx_hex': tx.hex(), 'rx_hex': reply.hex(),
        'observed_edges': len(edges), 'half_ticks': edges[1] - edges[0],
        'setup_ticks': edges[0] - target.selected_tick,
        'hold_ticks': target.deselected_tick - edges[-1],
        'enabled_tick': target.enabled_tick, 'selected_tick': target.selected_tick,
        'first_edge': edges[0], 'last_edge': edges[-1],
        'deselected_tick': target.deselected_tick, 'released_tick': target.released_tick,
        'peer_bit_count': EXPECTED_COUNT, 'pin_transition_differences': 0,
    }
    if output_dir is not None:
        path = Path(output_dir)
        path.mkdir(parents=True, exist_ok=True)
        (path / 'controller.asm').write_text(source, encoding='ascii', newline='\n')
        for name, words, width in [('program', program, 8), ('data', [len(tx), *tx], 4)]:
            (path / f'{name}.hex').write_text(''.join(f'{w:0{width}x}\n' for w in words),
                                             encoding='ascii', newline='\n')
        (path / 'result.json').write_text(json.dumps(report, indent=2) + '\n', encoding='ascii', newline='\n')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', type=int, choices=range(4), default=0)
    parser.add_argument('--half-ticks', type=int, default=50)
    parser.add_argument('--setup-ticks', type=int, default=63)
    parser.add_argument('--hold-ticks', type=int, default=57)
    parser.add_argument('--tx', type=bytes.fromhex, default='960381', metavar='HEX')
    parser.add_argument('--reply', type=bytes.fromhex, default='42d917', metavar='HEX')
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'reports/local/spi')
    args = parser.parse_args()
    try:
        result = run_demo(**vars(args))
    except ValueError as error:
        parser.error(str(error))
    print(f"SPI mode {args.mode} passed at {result['sck_hz']:g} Hz. "
          f"MOSI {result['tx_hex']}, MISO {result['rx_hex']}.")
    print(f"Identical controller transitions with and without the bit counter. Outputs in {args.output_dir}")


if __name__ == '__main__':
    main()
