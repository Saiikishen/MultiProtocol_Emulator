"""Synthetic GPIO traces with no firmware, assembler or CPU model."""
import unittest

from emulator.i2c_target import I2CTarget


class Trace:
    """Play short, manually clocked bus sequences through the target."""

    def __init__(self, target):
        self.target = target
        self.tick = -1

    def sample(self, pulls):
        self.tick += 1
        # Unrelated GPIOs may actively drive high throughout the transfer.
        return self.target.step(self.tick, 0xfc, 0xfc | pulls)

    def start(self):
        if self.tick >= 0:
            self.sample(1)
        self.sample(0)
        self.sample(2)
        self.sample(3)

    def stop(self):
        self.sample(3)
        self.sample(2)
        self.sample(0)

    def pulse(self, bit):
        sda_pull = 0 if bit else 2
        self.sample(1 | sda_pull)
        bus = self.sample(sda_pull)
        if not bus & 1:
            raise AssertionError('unexpected clock stretch')
        self.sample(1 | sda_pull)
        return bus >> 1

    def send(self, bits):
        for bit in bits:
            self.pulse(int(bit))
        return self.pulse(1) == 0

    def receive(self, ack):
        bits = ''.join(str(self.pulse(1)) for _ in range(8))
        self.pulse(not ack)
        return bits


class I2CTargetTests(unittest.TestCase):
    def test_combined_exchange_and_physical_edges(self):
        target = I2CTarget(0x50, b'\xa5\x36')
        bus = Trace(target)
        bus.start()
        self.assertTrue(bus.send('10100000'))
        self.assertTrue(bus.send('00100011'))
        bus.start()
        self.assertTrue(bus.send('10100001'))
        self.assertEqual(bus.receive(True), '10100101')
        self.assertEqual(bus.receive(False), '00110110')
        bus.stop()
        self.assertEqual(target.addresses, [0xa0, 0xa1])
        self.assertEqual(target.writes, b'\x23')
        self.assertEqual(target.read_acks, [True, False])
        self.assertEqual(target.starts, [1, 59])
        self.assertEqual(target.stops, [144])
        self.assertEqual(target.rising_ticks, [*range(4, 59, 3), *range(62, 144, 3)])
        self.assertEqual(target.falling_ticks, [*range(2, 57, 3), *range(60, 142, 3)])

    def test_wrong_address_and_forced_address_nack(self):
        for target in (I2CTarget(0x51), I2CTarget(0x50, nack_address=True)):
            bus = Trace(target)
            bus.start()
            self.assertFalse(bus.send('10100001'))
            bus.stop()
            self.assertEqual(target.addresses, [0xa1])
            self.assertEqual(target.writes, b'')
            self.assertEqual(target.read_acks, [])
            self.assertEqual(target.stops, [32])

    def test_data_nack_logs_attempt_then_ignores_more_data(self):
        target = I2CTarget(0x50, nack_data=1)
        bus = Trace(target)
        bus.start()
        self.assertTrue(bus.send('10100000'))
        self.assertTrue(bus.send('00000000'))
        self.assertFalse(bus.send('11111111'))
        self.assertFalse(bus.send('10000001'))
        bus.stop()
        self.assertEqual(target.writes, b'\x00\xff')
        self.assertEqual(target.stops, [113])

    def test_stretch_during_ack_delays_only_one_rising_edge(self):
        target = I2CTarget(0x50, stretch_at=8, stretch_ticks=3)
        bus = Trace(target)
        bus.start()
        for bit in '10100000':
            bus.pulse(int(bit))
        self.assertEqual(bus.sample(1), 0)
        # SDA stays low throughout the stretch and the eventual ACK clock.
        self.assertEqual([bus.sample(0) for _ in range(4)], [0, 0, 0, 1])
        self.assertEqual(bus.sample(1), 2)
        bus.stop()
        self.assertEqual(target.rising_ticks, [*range(4, 26, 3), 31, 34])
        self.assertEqual(target.stops, [35])

    def test_releasing_both_lines_under_stretch_cannot_create_stop(self):
        target = I2CTarget(0x50, stretch_at=0, stretch_ticks=10000)
        bus = Trace(target)
        bus.start()
        self.assertEqual(bus.sample(2), 0)
        for _ in range(300):
            self.assertEqual(bus.sample(0), 2)
        self.assertEqual(target.rising_ticks, [])
        self.assertEqual(target.stops, [])

    def test_reject_controller_driving_ack_or_read_data(self):
        bus = Trace(I2CTarget(0x50))
        bus.start()
        for bit in '10100000':
            bus.pulse(int(bit))
        with self.assertRaisesRegex(ValueError, 'target ACK'):
            bus.pulse(0)
        bus = Trace(I2CTarget(0x50, b'\x00'))
        bus.start()
        self.assertTrue(bus.send('10100001'))
        with self.assertRaisesRegex(ValueError, 'target read data'):
            bus.pulse(0)

    def test_reject_extra_read_and_mid_byte_glitch(self):
        bus = Trace(I2CTarget(0x50, b'\x55'))
        bus.start()
        self.assertTrue(bus.send('10100001'))
        with self.assertRaisesRegex(ValueError, 'reply exhausted'):
            bus.receive(True)
        bus = Trace(I2CTarget(0x50))
        bus.start()
        bus.pulse(1)
        bus.sample(3)
        bus.sample(2)
        with self.assertRaisesRegex(ValueError, 'SCL high'):
            bus.sample(0)

    def test_reject_bad_configuration_drive_and_missing_ticks(self):
        for kwargs in (dict(address=128), dict(address=-1), dict(address=0, reply=[0]),
                       dict(address=0, nack_address=1), dict(address=0, nack_data=-1),
                       dict(address=0, stretch_at=1.5), dict(address=0, stretch_ticks=-1)):
            with self.assertRaises(ValueError):
                I2CTarget(**kwargs)
        for pin in (1, 2):
            with self.assertRaisesRegex(ValueError, 'active high'):
                I2CTarget(0x50).step(0, pin, pin)
        target = I2CTarget(0x50)
        self.assertEqual(target.step(10, 3, 0), 3)
        with self.assertRaisesRegex(ValueError, 'consecutive'):
            target.step(12, 0, 0)
