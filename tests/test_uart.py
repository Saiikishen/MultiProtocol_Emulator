"""Wire-level UART tests. RX stimuli do not use the firmware divider."""
import random
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from emulator.assembler import assemble
from emulator.model import Machine
from emulator.uart import bit_ticks, rx_source, tx_source
from tools.run_uart_demo import run_demo


class UartPrograms(unittest.TestCase):
    def test_supported_combinations_and_independent_remote_clock(self):
        for mode, width in [('8N1', 10), ('8E1', 11), ('8N2', 11)]:
            for baud, ticks in [(9600, 2083), (19200, 1042), (115200, 174)]:
                for ppm in (-20000, 0, 20000):
                    with self.subTest(mode=mode, baud=baud, ppm=ppm):
                        result = run_demo(mode, baud, b'\x55', b'\x80', ppm)
                        self.assertEqual(result['ticks_per_bit'], ticks)
                        self.assertEqual(result['rx_records'], [0x80])
                        self.assertEqual(result['halt_ticks_alone_and_together']['tx'],
                                         1 + ticks * (1 + width))
                        self.assertEqual(result['tx_edge_differences'], 0)
                        self.assertEqual(result['rx_record_differences'], 0)

    def test_back_to_back_frames_across_host_chunks_and_opposite_lengths(self):
        rng = random.Random(0xd113)
        for mode, ppm in [('8N1', -20000), ('8E1', 20000), ('8N2', -20000)]:
            tx = bytes.fromhex('00 ff 55 aa') + rng.randbytes(14)
            rx = bytes.fromhex('ff 00 aa 55') + rng.randbytes(13)
            if mode == '8E1':
                tx, rx = rx, tx
            with self.subTest(mode=mode):
                self.assertEqual(run_demo(mode, 115200, tx, rx, ppm)['rx_records'], list(rx))

    def test_exported_images_match_loadable_programs(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            result = run_demo(output_dir=path)
            for role in ('tx', 'rx'):
                words = assemble((path / f'{role}.asm').read_text(encoding='ascii'))
                image = (path / f'{role}_program.hex').read_text().splitlines()
                self.assertEqual(words, [int(word, 16) for word in image])
                self.assertEqual(len(words), result['program_words'][role])
            self.assertEqual((path / 'tx_data.hex').read_text().splitlines(),
                             ['0005', '0000', '00ff', '00a5', '0013', '0081'])
            self.assertEqual((path / 'rx_data.hex').read_text().splitlines(), ['0005'])

    def test_reject_unsupported_profiles_and_lengths(self):
        for source in (tx_source, rx_source):
            with self.assertRaises(ValueError):
                source('7O1', 9600)
        for baud in (True, 9600.0, 0, 100000):
            with self.assertRaises(ValueError):
                bit_ticks(baud)
        for invalid in ({'tx': b''}, {'rx': bytes(254)}, {'ppm': 20001}):
            with self.assertRaises(ValueError):
                run_demo(**invalid)

    def test_invalid_counts_halt_without_accessing_payload(self):
        for i, source in enumerate((tx_source, rx_source)):
            for count in (0, 254, 255, 65535):
                machine = Machine()
                machine.configure_pins(i, 1 - i)
                machine.load(i, assemble(source('8N1', 115200)))
                machine.write_data(i, 0, count)
                machine.start(i)
                for _ in range(32):
                    pins = machine.tick()
                self.assertFalse(machine.cores[i].running)
                self.assertIsNone(machine.cores[i].snapshot)
                self.assertEqual(pins.oe, 0)
                self.assertIsNone(machine.cores[i].data[1])

    def test_last_record_does_not_overlap_counters(self):
        # Use alternating, contiguous frames right through the last payload slot.
        records = [0x55, 0xaa] * 126 + [0x7b]
        bits = ''.join('0' + f'{v:08b}'[::-1] + '1' for v in records)
        state = self.receive('8N1', 253, '1' + bits)
        self.assertEqual(state.data[1:254], records)
        self.assertEqual(state.data[254:], [0, 253])

    def receive(self, mode, count, cells, *, prefix='', tail=1, extra=400):
        machine = Machine()
        machine.load(1, assemble(rx_source(mode, 115200)))
        machine.write_data(1, 0, count)
        machine.start(1)
        state = machine.cores[1]
        samples = prefix + ''.join(cell * 174 for cell in cells)
        for cycle in range(len(samples) + extra):
            level = int(samples[cycle]) if cycle < len(samples) else tail
            # Toggle all unrelated input lanes to check the lane mask.
            pins = (0xfd if cycle % 2 else 0) | (level << 1)
            if machine.tick(pins).oe:
                self.fail('RX must not drive any pins')
            if not state.running:
                return state
        self.fail('receiver exceeded its execution budget')

    def test_false_start_and_each_stop_position_then_clean_byte(self):
        # 0xA5 is symmetric, 0x53 arrives low bit first as 11001010.
        for mode, bad_stop in [('8N1', '0'), ('8N2', '01'), ('8N2', '10')]:
            with self.subTest(mode=mode, stop=bad_stop):
                cells = '1' + '0' + '10100101' + bad_stop + '1' + '0' + '11001010' + '11'
                state = self.receive(mode, 2, cells, prefix='1' * 100 + '0' * 43)
                self.assertEqual(state.data[1:3], [0x2a5, 0x53])
                self.assertEqual(state.data[254:], [1, 2])
                self.assertIsNone(state.snapshot)

    def test_simultaneous_parity_and_framing_flags(self):
        # 0x01 needs even parity bit 1. 0x00 needs bit 0.
        state = self.receive('8E1', 2, '1' + '01000000000' + '1' + '00000000001')
        self.assertEqual(state.data[1:3], [0x301, 0])
        self.assertEqual(state.data[254:], [0, 2])
        self.assertIsNone(state.snapshot)

    def test_missing_start_and_stuck_low_are_bounded(self):
        for level in (0, 1):
            state = self.receive('8E1', 1, '', tail=level, extra=65600)
            self.assertEqual(state.data[254:], [0, 0])
            self.assertIsNone(state.data[1])
            self.assertEqual(state.snapshot.cause, 'WAIT_TIMEOUT')
            self.assertEqual(state.snapshot.pins & 2, level << 1)

    def test_continuous_glitches_are_bounded_without_overwriting_payload(self):
        prefix = ('1' * 174 + '0' * 43) * 16
        state = self.receive('8N1', 1, '', prefix=prefix)
        self.assertEqual(state.data[254:], [16, 0])
        self.assertIsNone(state.data[1])
        self.assertIsNone(state.snapshot)
