"""Program an I2C transfer over the SPI host model and check every bus clock."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator.assembler import assemble
from emulator.host import Command, HostClient, HostEndpoint
from emulator.i2c import I2C_PINS, MAX_BYTES, controller_source
from emulator.i2c_target import I2CTarget
from emulator.model import Machine
from tools.firmware_io import read_words, write_words


def check_clocks(target, tx_count, rx_count, stretch_ticks):
    """Check each physical interval, including the setup and hold around START."""
    combined = bool(tx_count and rx_count)
    frames = tx_count + rx_count + 1 + combined
    restart = 9 * (1 + tx_count) if combined else None
    rises, falls = target.rising_ticks, target.falling_ticks
    if len(rises) != 9 * frames + combined + 1 or len(falls) != len(rises):
        raise RuntimeError('wrong number of I2C clock edges')
    if len(target.starts) != 1 + combined or len(target.stops) != 1:
        raise RuntimeError('wrong number of START or STOP conditions')
    for i, rise in enumerate(rises):
        low = rise - falls[i]
        high = (target.stops[0] if i == len(rises) - 1 else falls[i + 1]) - rise
        if low != 100 + (stretch_ticks if i == 4 else 0) or high != (200 if i == restart else 100):
            raise RuntimeError(f'clock {i} has unexpected low/high durations {low}/{high}')
    if falls[0] - target.starts[0] != 100 or combined and target.starts[1] - rises[restart] != 100:
        raise RuntimeError('incorrect START timing')
    return 9 * frames


def run_demo(address=0x50, tx=b'\x23', reply=b'\xa5\x5a', stretch_ticks=37, timeout=256,
             output_dir=None):
    """Run a successful write, read, or pointer write followed by a repeated START."""
    source = controller_source(timeout)
    if not all(isinstance(buf, bytes) and len(buf) <= MAX_BYTES for buf in (tx, reply)) or not (tx or reply):
        raise ValueError(f'supply 0..{MAX_BYTES} bytes per direction and at least one byte total')
    if type(stretch_ticks) is not int or not 0 <= stretch_ticks < timeout:
        raise ValueError('stretch_ticks must be nonnegative and less than timeout')
    target = I2CTarget(address, reply, stretch_at=4, stretch_ticks=stretch_ticks)
    program = assemble(source)
    data = [address, len(tx), len(reply), *tx]
    machine = Machine()
    host = HostClient(HostEndpoint(machine))
    host.transact(Command.CONFIG_PINS, 0, payload=bytes([I2C_PINS, I2C_PINS]))
    host.load_program(0, program)
    write_words(host, 0, data)
    host.transact(Command.START, 0)

    lines = meta = sync = 3
    budget = (len(tx) + len(reply) + 2) * 1800 + 1200 + stretch_ticks
    for tick in range(budget):
        # The core observes the previous bus sample through the wrapper's two flops.
        frame = machine.tick(0xfc | sync)
        sync, meta = meta, lines
        lines = target.step(tick, frame.output, frame.oe)
        if not machine.cores[0].running:
            break
    else:
        raise RuntimeError(f'I2C transaction exceeded {budget} ticks')

    if frame.oe or lines != 3 or host.transact(Command.READ_SNAPSHOT_EXT, 0).payload != bytes(14):
        raise RuntimeError('bus still driven or unexpected snapshot')
    addresses = ([address << 1] if tx else []) + ([address << 1 | 1] if reply else [])
    if target.addresses != addresses or target.writes != tx:
        raise RuntimeError('target decoded a different address, direction or payload')
    if target.read_acks != [i + 1 < len(reply) for i in range(len(reply))]:
        raise RuntimeError('expected controller ACKs followed by one final NACK')
    counts = read_words(host, 0, 253, 3)
    received = read_words(host, 0, 128, len(reply))
    if counts != [len(tx), len(reply), 0] or received != list(reply):
        raise RuntimeError('I2C readback, byte counts or result code did not match')
    pulses = check_clocks(target, len(tx), len(reply), stretch_ticks)
    report = {
        'scope': 'Digital cycle model with SPI host commands, two input stages and ideal pull-ups',
        'clock_hz': 20_000_000, 'nominal_scl_hz': 100_000, 'program_words': len(program),
        'address': address, 'address_bytes_hex': bytes(target.addresses).hex(),
        'tx_hex': target.writes.hex(), 'rx_hex': bytes(received).hex(),
        'read_acks': target.read_acks, 'acked_tx': counts[0], 'complete_rx': counts[1],
        'result': counts[2], 'timeout_ticks': timeout, 'stretch_ticks': stretch_ticks,
        'stretched_low_ticks': target.rising_ticks[4] - target.falling_ticks[4],
        'data_and_ack_clocks': pulses, 'start_ticks': target.starts, 'stop_tick': target.stops[0],
        'halt_tick': tick,
    }
    if output_dir is not None:
        path = Path(output_dir)
        path.mkdir(parents=True, exist_ok=True)
        (path / 'controller.asm').write_text(source, encoding='ascii', newline='\n')
        for name, words, width in [('program', program, 8), ('data', data, 4)]:
            (path / f'{name}.hex').write_text(''.join(f'{w:0{width}x}\n' for w in words),
                                             encoding='ascii', newline='\n')
        (path / 'result.json').write_text(json.dumps(report, indent=2) + '\n', encoding='ascii', newline='\n')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--address', type=lambda s: int(s, 0), default=0x50)
    parser.add_argument('--tx', type=bytes.fromhex, default='23', metavar='HEX')
    parser.add_argument('--reply', type=bytes.fromhex, default='a55a', metavar='HEX')
    parser.add_argument('--stretch-ticks', type=int, default=37)
    parser.add_argument('--timeout', type=int, default=256)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'reports/local/i2c')
    args = parser.parse_args()
    try:
        report = run_demo(**vars(args))
    except ValueError as error:
        parser.error(str(error))
    print(f"I2C at 0x{args.address:02x} passed with {report['acked_tx']} written, "
          f"{report['complete_rx']} read and {report['data_and_ack_clocks']} data/ACK clocks.")
    print(f"100 kHz nominal, {args.stretch_ticks} ticks of stretch. Outputs in {args.output_dir}")


if __name__ == '__main__':
    main()
