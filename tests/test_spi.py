"""GPIO controller firmware, data boundaries and host-visible behavior."""
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest

from emulator.assembler import assemble
from emulator.host import Command, HostClient, HostEndpoint
from emulator.model import Machine
from emulator.spi import controller_source
from emulator.spi_target import SpiTarget
from tools.firmware_io import read_words, write_words
from tools.run_spi_demo import run_demo


class SpiFirmwareTests(unittest.TestCase):
    def test_mode_and_timing_matrix(self):
        # Check the shortest CS delays, a non-symmetric profile, and slower SCK.
        for mode in range(4):
            for half, setup, hold in [(40, 6, 20), (50, 63, 57), (100, 125, 143)]:
                with self.subTest(mode=mode, half=half):
                    result = run_demo(mode, half, setup, hold, b'\x80\x01\x00\xff', b'\x01\x80\xff\x00')
                    self.assertEqual(result['observed_edges'], 64)
                    self.assertEqual(result['sck_hz'], 10_000_000 / half)
                    self.assertEqual(result['program_words'], 56 if mode in (0, 2) else 53)
                    self.assertEqual(result['first_edge'] - result['selected_tick'], setup)
                    self.assertEqual(result['last_edge'] - result['first_edge'], 63 * half)
                    self.assertEqual(result['deselected_tick'] - result['last_edge'], hold)
                    self.assertEqual(result['pin_transition_differences'], 0)
                    self.assertEqual(result['peer_bit_count'], 29)

    def test_single_byte_and_nonrepeating_host_chunks(self):
        rng = random.Random(0x5a14)
        for mode in range(4):
            for n in (1, 15, 16, 17):
                tx, reply = rng.randbytes(n), rng.randbytes(n)
                with self.subTest(mode=mode, length=n):
                    result = run_demo(mode, 43, 19, 23, tx, reply)
                    self.assertEqual(result['observed_edges'], 16 * n)
                    self.assertEqual(result['rx_hex'], reply.hex())

    def test_max_burst_uses_last_payload_slot_before_count(self):
        tx = bytes(range(254))
        reply = bytes(reversed(tx))
        result = run_demo(2, 40, 6, 20, tx, reply)
        self.assertEqual(result['observed_edges'], 4064)
        self.assertEqual(result['rx_hex'], reply.hex())

    def test_parameter_validation_and_largest_immediates(self):
        for mode in range(4):
            self.assertLessEqual(len(assemble(controller_source(mode, 65535, 65535, 65535))), 256)
        for key, values in [('mode', (-1, 4, True, 1.0)), ('half_ticks', (39, 65536, 50.0)),
                            ('setup_ticks', (5, 65536, False)), ('hold_ticks', (19, 65536, None))]:
            for value in values:
                with self.assertRaisesRegex(ValueError, key):
                    controller_source(**{'mode': 0, key: value})
        for tx, reply in [(b'', b''), (bytes(255), bytes(255)), (b'ab', b'a'), (2, 2)]:
            with self.assertRaises(ValueError):
                run_demo(tx=tx, reply=reply)

    def test_exported_images_and_count(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            result = run_demo(output_dir=path)
            words = assemble((path / 'controller.asm').read_text(encoding='ascii'))
            self.assertEqual([int(w, 16) for w in (path / 'program.hex').read_text().split()], words)
            self.assertEqual((path / 'data.hex').read_text().split(), ['0003', '0096', '0003', '0081'])
            self.assertEqual(json.loads((path / 'result.json').read_bytes()), result)

    def test_malformed_counts_never_select_or_read_payload(self):
        for n in (0, 255, 256, 65535):
            machine = Machine()
            machine.configure_pins(0, 0x0b)
            machine.load(0, assemble(controller_source(0)))
            machine.write_data(0, 0, n)
            machine.write_data(0, 255, 0xdead)
            machine.start(0)
            for _ in range(30):
                self.assertEqual(machine.tick().oe, 0)
            state = machine.cores[0]
            self.assertFalse(state.running)
            self.assertIsNone(state.snapshot)
            self.assertEqual(state.data[255], 0)
            self.assertIsNone(state.data[1])

    def test_stop_mid_second_byte_releases_bus_and_only_counts_first(self):
        machine = Machine()
        host = HostClient(HostEndpoint(machine))
        host.transact(Command.CONFIG_PINS, 0, payload=bytes([11, 0]))
        host.load_program(0, assemble(controller_source(1)))
        write_words(host, 0, [3, 0x44, 0x55, 0x66])
        host.transact(Command.START, 0)
        target = SpiTarget(1, b'\x12\x34\x56', 50, 50, 50)
        for tick in range(2000):
            frame = machine.tick(target.miso << 2)
            target.observe(tick, frame.output, frame.oe)
            if len(target.edge_ticks) == 21:
                break
        self.assertEqual(len(target.edge_ticks), 21)
        host.transact(Command.STOP, 0)
        self.assertEqual(machine.tick().oe, 0)
        self.assertEqual(read_words(host, 0, 255, 1), [1])
        self.assertEqual(read_words(host, 0, 1, 3), [0x12, 0x55, 0x66])
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            target.finish()
