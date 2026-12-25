"""I2C firmware timing, host readback, error handling and bounded release."""
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
import unittest

from emulator.assembler import assemble
from emulator.i2c import controller_source
from emulator.i2c_target import I2CTarget
from emulator.model import Machine
from tools.run_i2c_demo import run_demo


class I2CFirmwareTests(unittest.TestCase):
    def transfer(self, words, target=None, *, timeout=32, held=0, cancel_on_rx=False):
        """Supply a raw SRAM request. Preserve stale results to catch missing stores."""
        machine = Machine()
        machine.configure_pins(0, 3, 3)
        machine.load(0, assemble(controller_source(timeout)))
        for index, value in enumerate(words):
            machine.write_data(0, index, value)
        for index in (128, 129, 253, 254, 255):
            machine.write_data(0, index, 0xdead)
        machine.start(0)
        core = machine.cores[0]
        target = target or I2CTarget(0x50)
        sync = meta = lines = 3 & ~held
        for tick in range(20000):
            frame = machine.tick(sync | 0xfc)
            sync, meta = meta, lines
            self.assertFalse(frame.oe & ~3)
            if held:
                self.assertEqual(frame.oe, 0)
            else:
                lines = target.step(tick, frame.output, frame.oe)
            if cancel_on_rx and len(target.rising_ticks) == 22:
                machine.stop(0)
            if not core.running:
                break
        else:
            self.fail('controller failed to halt')
        self.assertEqual(core.oe, 0)
        return core, target, tick

    def test_combined_image_and_clock_intervals(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            report = run_demo(output_dir=path)
            self.assertEqual(report['address_bytes_hex'], 'a0a1')
            self.assertEqual(report['read_acks'], [True, False])
            self.assertEqual(report['data_and_ack_clocks'], 45)
            self.assertEqual(report['stretched_low_ticks'], 137)
            self.assertEqual(report['rx_hex'], 'a55a')
            self.assertEqual(json.loads((path / 'result.json').read_bytes()), report)
            self.assertEqual((path / 'data.hex').read_text().split(), ['0050', '0001', '0002', '0023'])
            words = assemble((path / 'controller.asm').read_text(encoding='ascii'))
            self.assertEqual(words, [int(x, 16) for x in (path / 'program.hex').read_text().split()])
            self.assertEqual(len(words), report['program_words'])
            self.assertLessEqual(len(words), 256)

    def test_write_read_and_host_chunk_boundaries(self):
        rng = random.Random(0x5a15)
        for tx, rx in [(1, 0), (0, 1), (13, 15), (16, 16), (17, 17)]:
            with self.subTest(tx=tx, rx=rx):
                sent, reply = rng.randbytes(tx), rng.randbytes(rx)
                result = run_demo(0x2d, sent, reply, stretch_ticks=0, timeout=1)
                self.assertEqual(result['tx_hex'], sent.hex())
                self.assertEqual(result['rx_hex'], reply.hex())
                self.assertEqual(result['read_acks'], [i + 1 < rx for i in range(rx)])
                # START hold, nine full periods per byte, then low and high for STOP.
                self.assertEqual(result['start_ticks'][-1] + 100 + 1800 * (1 + (rx or tx)) + 200,
                                 result['stop_tick'])

    def test_full_buffers_without_clobbering_counters(self):
        tx = bytes(range(125))
        rx = bytes(range(255, 130, -1))
        report = run_demo(0x77, tx, rx, stretch_ticks=0)
        self.assertEqual((report['acked_tx'], report['complete_rx']), (125, 125))
        self.assertEqual(report['rx_hex'], rx.hex())
        self.assertEqual(report['data_and_ack_clocks'], 2268)

    def test_reject_invalid_parameters_and_images(self):
        self.assertLessEqual(len(assemble(controller_source(65535))), 256)
        for timeout in (0, 65536, False, 1.0):
            with self.assertRaisesRegex(ValueError, 'timeout'):
                controller_source(timeout)
        for kwargs in [dict(tx=b'', reply=b''), dict(address=-1), dict(address=128),
                       dict(tx=bytes(126)), dict(reply=bytes(126)), dict(tx=42),
                       dict(stretch_ticks=-1), dict(stretch_ticks=256)]:
            with self.assertRaises(ValueError):
                run_demo(**kwargs)
        for words in ([128, 1, 0], [0x50, 0, 0], [1, 126, 1], [2, 1, 126], [0, 0xffff, 0]):
            core, bus, _ = self.transfer(words)
            self.assertEqual(core.data[253:], [0, 0, 5])
            self.assertIsNone(core.snapshot)
            self.assertFalse(bus.starts or bus.falling_ticks)

    def test_rejected_address_and_data_stop_cleanly(self):
        for target, expected, attempts in [
                (I2CTarget(0x51), [0, 0, 1], b''),
                (I2CTarget(0x50, nack_address=True), [0, 0, 1], b''),
                (I2CTarget(0x50, nack_data=0), [0, 0, 2], b'\xff'),
                (I2CTarget(0x50, nack_data=1), [1, 0, 2], b'\xff\x00')]:
            core, bus, _ = self.transfer([0x50, 3, 1, 255, 0, 0x81], target)
            self.assertEqual(core.data[253:], expected)
            self.assertIsNone(core.snapshot)
            self.assertEqual(bus.addresses, [0xa0])
            self.assertEqual(bus.writes, attempts)
            self.assertEqual(len(bus.stops), 1)
            self.assertEqual(bus.stops[0] - bus.rising_ticks[-1], 100)
            self.assertEqual(core.data[128], 0xdead)

    def test_repeated_address_nack_preserves_accepted_write(self):
        class RejectRead(I2CTarget):
            def step(self, tick, output, oe):
                if len(self.starts) == 2:
                    self._nack_address = True
                return super().step(tick, output, oe)

        core, bus, _ = self.transfer([0x50, 1, 1, 0x23], RejectRead(0x50))
        self.assertEqual(bus.addresses, [0xa0, 0xa1])
        self.assertEqual(core.data[253:], [1, 0, 1])
        self.assertEqual(len(bus.stops), 1)
        self.assertIsNone(core.snapshot)

    def test_deadline_tie_on_every_scl_release(self):
        # Five nine-clock frames, one repeated START and one STOP.
        for pulse in range(47):
            with self.subTest(pulse=pulse):
                target = I2CTarget(0x50, b'\x00\xff', stretch_at=pulse, stretch_ticks=31)
                core, bus, _ = self.transfer([0x50, 1, 2, 0x23], target)
                self.assertEqual(core.data[253:], [1, 2, 0])
                self.assertEqual(core.data[128:130], [0, 255])
                self.assertEqual(bus.rising_ticks[pulse] - bus.falling_ticks[pulse], 131)
                self.assertEqual(bus.stops[0] - bus.starts[0], 9600 + 31)
                self.assertEqual(bus.read_acks, [True, False])
                self.assertIsNone(core.snapshot)

    def test_stretch_one_tick_late_holds_low_data_before_abort(self):
        target = I2CTarget(0x50, stretch_at=4, stretch_ticks=32, allow_early_stop=True)
        core, bus, tick = self.transfer([0x50, 1, 0, 0xab], target)
        self.assertEqual(core.data[253:], [0, 0, 3])
        self.assertEqual(core.snapshot.cause, 'WAIT_TIMEOUT')
        self.assertEqual(core.snapshot.timestamp, bus.falling_ticks[4] + 100 + 2 + 32)
        self.assertEqual(len(bus.stops), 1)
        self.assertGreaterEqual(bus.stops[0] - bus.rising_ticks[4], 100)
        self.assertLess(tick - core.snapshot.timestamp, 125)

    def test_late_clock_during_abort_never_turns_timeout_into_success(self):
        # SCL can return arbitrarily close to SDA release. A STOP-like edge
        # in this window does not mean the transaction completed.
        for duration in (80, 120, 145, 150):
            with self.subTest(stretch=duration):
                target = I2CTarget(0x50, stretch_at=4, stretch_ticks=duration, allow_early_stop=True)
                core, bus, tick = self.transfer([0x50, 1, 0, 0xab], target)
                self.assertEqual(core.data[253:], [0, 0, 3])
                self.assertEqual(core.snapshot.cause, 'WAIT_TIMEOUT')
                self.assertLess(tick - core.snapshot.timestamp, 125)
                self.assertFalse(bus.writes)

    def test_sda_held_at_stop_preserves_ack_count(self):
        class HoldSDA(I2CTarget):
            def step(self, tick, output, oe):
                lines = super().step(tick, output, oe)
                # Another open-drain driver holds SDA during the final release.
                return lines & 1 if len(self.rising_ticks) == 19 else lines

        core, _, _ = self.transfer([0x50, 1, 0, 0x23], HoldSDA(0x50))
        self.assertEqual(core.data[253:], [1, 0, 4])
        self.assertEqual(core.snapshot.cause, 'WAIT_TIMEOUT')
        self.assertEqual(core.snapshot.pins & 3, 1)

    def test_permanently_held_scl_on_every_release(self):
        for pulse in range(47):
            with self.subTest(pulse=pulse):
                # The write ACK is pulse 17. Read ACK and NACK are 36 and 45.
                sent = int(pulse > 17)
                received = int(pulse > 36) + int(pulse > 45)
                target = I2CTarget(0x50, b'\xa5\x5a', stretch_at=pulse, stretch_ticks=100000)
                core, bus, tick = self.transfer([0x50, 1, 2, 0x23], target)
                self.assertEqual(core.data[253:], [sent, received, 3])
                self.assertEqual(core.data[128:130], [0xa5, 0x5a][:received] + [0xdead] * (2 - received))
                self.assertEqual(core.snapshot.cause, 'WAIT_TIMEOUT')
                self.assertFalse(core.snapshot.pins & 1)
                self.assertFalse(bus.stops)
                self.assertLess(tick - core.snapshot.timestamp, 125)

    def test_stuck_bus_before_start(self):
        for held, status in [(1, 3), (2, 4), (3, 3)]:
            core, _, tick = self.transfer([0x50, 0, 1], held=held)
            self.assertLess(tick, 256)
            self.assertEqual(core.data[253:], [0, 0, status])
            self.assertEqual(core.snapshot.cause, 'WAIT_TIMEOUT')
            self.assertFalse(core.snapshot.pins & held)

    def test_host_stop_preserves_last_complete_read_and_pending_result(self):
        core, bus, _ = self.transfer([0x50, 0, 2], I2CTarget(0x50, b'\x5a\xa5'), cancel_on_rx=True)
        self.assertEqual(core.data[128:130], [0x5a, 0xdead])
        self.assertEqual(core.data[253:], [0, 1, 0xffff])
        self.assertFalse(bus.stops)
        self.assertIsNone(core.snapshot)
