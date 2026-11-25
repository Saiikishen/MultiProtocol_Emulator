"""Decode emitted UART samples and compare firmware CRC to a distinct oracle."""
from pathlib import Path
import random
import unittest

from emulator.assembler import assemble
from emulator.model import Machine

EXAMPLES = Path(__file__).resolve().parents[1] / 'firmware/examples'


def example(name):
    return (EXAMPLES / f'{name}.asm').read_text(encoding='utf-8')


def reflected(value, width):
    return int(f'{value:0{width}b}'[::-1], 2)


def crc_oracle(message):
    # MSB-first polynomial division with reflected bytes, unlike the firmware's
    # LSB-first 0xA001 routine. Specification: Modbus Serial Line Guide appendix B.
    remainder = 0xffff
    for byte in message:
        remainder ^= reflected(byte, 8) << 8
        for _ in range(8):
            remainder = ((remainder << 1) ^ (0x8005 if remainder & 0x8000 else 0)) & 0xffff
    return reflected(remainder, 16)


class ExampleTests(unittest.TestCase):
    def uart_trace(self, payload, peer=False):
        machine = Machine()
        machine.load(0, assemble(example('uart_tx').replace('0x00A5', f'0x{payload:04x}')))
        machine.configure_pins(0, 1)
        machine.start(0)
        if peer:
            machine.load(1, assemble('WAIT 7,LOW,65535\nHALT'))
            machine.configure_pins(1, 2)
            machine.start(1)
        trace = []
        for _ in range(200):
            if peer and machine.cycle == 80:
                machine.stop(1)
                machine.load(1, assemble('PIN 1,HIGH\nSLEEP 30\nHALT'))
                machine.start(1)
            frame = machine.tick(0xff)
            trace.append((frame.cycle, frame.output & 1 if frame.oe & 1 else 1, frame.oe & 1))
        self.assertIsNone(machine.cores[0].snapshot)
        return trace

    def test_uart_decoder_all_bytes_and_exact_bit_intervals(self):
        for payload in range(256):
            with self.subTest(payload=payload):
                trace = self.uart_trace(payload)
                levels = [level for _, level, _ in trace]
                start = next(i for i in range(1, len(levels)) if levels[i-1] == 1 and levels[i] == 0)
                self.assertEqual(start, 25)
                self.assertEqual([enable for _, _, enable in trace[start:start+160]], [1]*160)
                expected = [0] + [(payload >> bit) & 1 for bit in range(8)] + [1]
                for cell, bit in enumerate(expected):
                    self.assertEqual(levels[start+cell*16:start+(cell+1)*16], [bit]*16)
                decoded = sum(levels[start+16*(bit+1)+8] << bit for bit in range(8))
                self.assertEqual(decoded, payload)

    def test_uart_timing_unchanged_during_peer_wait_stop_reload(self):
        for payload in (0, 0x55, 0xa5, 0xff):
            self.assertEqual(self.uart_trace(payload), self.uart_trace(payload, peer=True))

    def test_i2c_release_wait_boundary_and_bounded_recovery(self):
        for rising, expected in [(18, 1), (19, 1), (20, 0xffff), (None, 0xffff)]:
            machine = Machine()
            machine.load(0, assemble(example('i2c_wait')))
            machine.configure_pins(0, 1, 1)
            machine.start(0)
            trace = []
            for _ in range(40):
                high = rising is not None and machine.cycle >= rising
                trace.append(machine.tick(int(high)))
                if not machine.cores[0].running:
                    break
            self.assertFalse(machine.cores[0].running)
            self.assertEqual(machine.cores[0].regs[0], expected)
            self.assertEqual(trace[9].oe & 1, 0)
            self.assertTrue(all(f.output & f.oe & 1 == 0 for f in trace))
            if expected == 0xffff:
                self.assertEqual(machine.cores[0].snapshot.timestamp, 19)

    def test_crc_known_vectors_and_seeded_messages(self):
        rng = random.Random(20261125)
        vectors = [b'', b'123456789', bytes.fromhex('0207'), bytes.fromhex('01030000000a')]
        vectors += [bytes(rng.randrange(256) for _ in range(size)) for size in (1, 2, 8, 32, 64, 254)]
        self.assertEqual(crc_oracle(b'123456789'), 0x4b37)
        # Published worked example produces register0x1241, wire bytes41 12.
        self.assertEqual(crc_oracle(bytes.fromhex('0207')), 0x1241)
        words = assemble(example('modbus_crc'))
        for message in vectors:
            with self.subTest(length=len(message)):
                machine = Machine()
                machine.load(0, words)
                machine.write_data(0, 0, len(message))
                for address, byte in enumerate(message, 1):
                    machine.write_data(0, address, byte)
                machine.start(0)
                for _ in range(60000):
                    machine.tick()
                    if not machine.cores[0].running:
                        break
                self.assertFalse(machine.cores[0].running)
                self.assertIsNone(machine.cores[0].snapshot)
                self.assertEqual(machine.cores[0].regs[0], crc_oracle(message))
                self.assertEqual(machine.cores[0].data[255], crc_oracle(message))


if __name__ == '__main__':
    unittest.main()
