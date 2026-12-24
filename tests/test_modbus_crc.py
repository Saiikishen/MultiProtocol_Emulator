"""Modbus checksum byte order, frame boundaries and firmware agreement."""
from pathlib import Path
import unittest

from emulator.assembler import assemble
from emulator.modbus_crc import append_crc, check_crc, crc16
from emulator.model import Machine


KERNEL = Path(__file__).resolve().parents[1] / 'firmware/examples/modbus_crc.asm'

# Full wire frames. The first is the Modbus Serial Line Guide, appendix B.
FRAMES = (
    '02 07 41 12',
    '01 03 00 00 00 0a c5 cd',
    '11 06 00 01 00 03 9a 9b',
    '00 06 00 01 00 03 99 da',
    '01 83 02 c0 f1',
)


class ModbusCrcTests(unittest.TestCase):
    def test_fixed_frames_and_register_values(self):
        self.assertEqual(crc16(b''), 0xffff)
        self.assertEqual(crc16(b'123456789'), 0x4b37)
        for vector in FRAMES:
            with self.subTest(vector=vector):
                frame = bytes.fromhex(vector)
                self.assertEqual(crc16(frame[:-2]), int.from_bytes(frame[-2:], 'little'))
                self.assertEqual(append_crc(frame[:-2]), frame)
                self.assertTrue(check_crc(frame))
                self.assertFalse(check_crc(frame[:-2] + frame[-2:][::-1]))

    def test_every_single_bit_error_in_read_request(self):
        frame = bytes.fromhex(FRAMES[1])
        for bit in range(len(frame) * 8):
            damaged = bytearray(frame)
            damaged[bit // 8] ^= 1 << (bit % 8)
            self.assertFalse(check_crc(damaged), bit)

    def test_length_limits_even_for_zero_remainder(self):
        for length in (0, 1, 255):
            body = bytes(length)
            with self.assertRaises(ValueError):
                append_crc(body)
            frame = body + crc16(body).to_bytes(2, 'little')
            self.assertEqual(crc16(frame), 0)
            self.assertFalse(check_crc(frame))
        body = bytes(range(254))
        frame = append_crc(memoryview(body))
        self.assertEqual(len(frame), 256)
        self.assertTrue(check_crc(frame))
        for function in (crc16, append_crc, check_crc):
            with self.assertRaises(TypeError):
                function(6)

    def test_firmware_produces_wire_crc_on_both_cores(self):
        words = assemble(KERNEL.read_text(encoding='utf-8'))
        for index, vector in enumerate(FRAMES):
            with self.subTest(vector=vector):
                machine = Machine()
                core = index % 2
                frame = bytes.fromhex(vector)
                body = frame[:-2]
                machine.load(core, words)
                machine.write_data(core, 0, len(body))
                for address, byte in enumerate(body, 1):
                    machine.write_data(core, address, byte)
                machine.start(core)
                state = machine.cores[core]
                for _ in range(2000):
                    machine.tick()
                    if not state.running:
                        break
                self.assertFalse(state.running)
                self.assertIsNone(state.snapshot)
                self.assertEqual(state.regs[0], crc16(body))
                self.assertEqual(body + state.data[255].to_bytes(2, 'little'), frame)


if __name__ == '__main__':
    unittest.main()
