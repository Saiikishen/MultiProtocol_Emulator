"""Monitor commands and saved fields checked against explicit byte layouts."""
from struct import pack
import unittest

from emulator.assembler import assemble
from emulator.host import (Command, HostClient, HostEndpoint, HostError, Request, Status,
                           decode_monitor_config, decode_response, encode_monitor_config, encode_request)
from emulator.model import Machine, ModelError
from emulator.timing_monitor import RuleConfig
from tools.monitor_traces import traces


class MonitorHostTests(unittest.TestCase):
    def setUp(self):
        self.machine = Machine()
        self.endpoint = HostEndpoint(self.machine)
        self.client = HostClient(self.endpoint)

    def configure(self, **rules):
        payload = encode_monitor_config(RuleConfig(**rules))
        self.assertEqual(self.client.transact(Command.CONFIG_MONITOR, payload=payload).payload, b'')

    def arm(self, armed=True):
        self.assertEqual(self.client.transact(Command.ARM_MONITOR, payload=bytes([armed])).payload, b'')

    def read(self):
        return self.client.transact(Command.READ_MONITOR).payload

    def reject(self, command, status=Status.BAD_FIELDS, **fields):
        with self.assertRaises(HostError) as error:
            self.client.transact(command, **fields)
        self.assertEqual(error.exception.status, status)
        self.assertEqual(error.exception.response.payload, b'')

    def test_literal_layout_and_disabled_limits(self):
        config = RuleConfig(5, 3, 1, 0, (0x1234, 65535), (0, 0x2211), 0xabcd)
        literal = bytes.fromhex('5d 07 3412 ffff 0000 1122 cdab')
        self.assertEqual(encode_monitor_config(config), literal)
        self.assertEqual(decode_monitor_config(literal), config)
        self.assertEqual(encode_monitor_config(RuleConfig(i2c=True, deadline=0)),
                         bytes.fromhex('88 0c') + bytes(10))
        self.assertEqual(decode_monitor_config(bytes.fromhex('88 0c 0100 0200 0300 0400 0000')),
                         RuleConfig(i2c=True, deadline=0))
        with self.assertRaises(ValueError):
            encode_monitor_config(RuleConfig())

    def test_rejected_targets_fields_and_config_leave_settings_intact(self):
        self.assertEqual(self.read(), bytes(24))
        self.reject(Command.ARM_MONITOR, payload=b'\x01')
        self.arm(False)
        self.assertEqual(self.read(), bytes(24))
        valid = bytes.fromhex('88 04') + bytes(10)
        for command, payload in ((0x60, valid), (0x61, b'\x00'), (0x62, b''), (0x63, b'')):
            with self.subTest(command=command):
                self.reject(command, Status.BAD_CORE, core=0, count=1)
                self.reject(command, address=1, payload=payload)
                self.reject(command, count=1, payload=payload)
                self.reject(command, payload=payload + b'\x00')
        self.reject(0x61)
        self.reject(0x61, payload=b'\x02')
        self.client.transact(0x60, payload=valid)
        self.assertEqual(self.read(), bytes(23) + b'\x01')
        for bad in (valid[:-1], bytes(12), b'\x80\x04' + bytes(10), b'\x88\x00' + bytes(10),
                    b'\x88\x84' + bytes(10), b'\xc8\x0c' + bytes(10),
                    bytes.fromhex('88 04 0100 0000 0000 0000 0000'),
                    bytes.fromhex('88 01 0000 0000 0200 0100 0000')):
            with self.subTest(bad=bad.hex()):
                self.reject(0x60, payload=bad)
        self.arm()
        self.machine.tick(1)
        self.machine.tick(0)
        self.assertEqual(self.read()[:12], bytes.fromhex('01 03 04 00 00000000 01000000'))

    def test_arming_and_reconfiguration_preserve_an_unacknowledged_event(self):
        self.configure(width=(2, 2))
        self.arm()
        self.machine.tick(1)
        self.machine.tick(0)
        self.arm()  # Repeated ARM must preserve the open width measurement.
        self.reject(Command.CONFIG_MONITOR, payload=bytes.fromhex('88 04') + bytes(10))
        self.machine.tick(0x85)
        saved = bytes.fromhex('01 01 01 85 01000000 02000000') + bytes(11)
        self.assertEqual(self.read(), saved + b'\x03')
        self.arm(False)
        self.configure(deadline=0)
        self.assertEqual(self.read(), saved + b'\x01')
        self.arm()
        self.machine.tick(1)
        self.machine.tick(0)
        self.assertEqual(self.read(), saved + b'\x03')
        self.endpoint.reset()
        self.assertEqual(self.read(), bytes(24))
        self.reject(0x61, payload=b'\x01')

    def test_disarm_cancels_pending_timer_and_rearms_from_new_baseline(self):
        self.configure(deadline=1)
        self.arm()
        self.machine.tick(1)
        self.machine.tick(0)
        self.arm(False)
        self.arm()  # Commands execute between ticks. No extra sample is required.
        self.machine.tick(0)
        self.machine.tick(0)
        self.assertEqual(self.read(), bytes(23) + b'\x03')
        self.machine.tick(1)
        self.machine.tick(0)
        self.client.transact(0x63)  # ACK does not cancel the measurement.
        self.machine.tick(0)
        self.assertEqual(self.read()[:12], bytes.fromhex('01 03 04 00 01000000 06000000'))

    def test_three_records_share_the_deciding_edge_across_wrap(self):
        self.client.load_program(0, assemble('SEND R0,0\nSEND R0,0\nSEND R0,0\nRECV R0,0\nHALT'))
        self.client.load_program(1, assemble('SEND R0,0\nWAIT 7,HIGH,2\nRECV R0,0\nHALT'))
        self.machine.cycle = 0xfffffffa
        self.client.transact(Command.START_BOTH, payload=bytes(4))
        self.configure(width=(3, 3), window=(1, 1), deadline=2)
        self.arm()
        for pins in (1, 1, 1, 0, 0, 0x55):
            self.machine.tick(pins)
        # At ffffffff core 0 executes SEND while core 1 remains in WAIT.
        self.assertEqual(self.read(), bytes.fromhex(
            '01 01 05 55 02000000 ffffffff 02000000 01000000 22 03 06 03'))
        self.client.transact(0x63)
        self.machine.tick(1)
        self.machine.tick(3)  # Late WINDOW while both cores pop at time 1.
        replacement = bytes.fromhex('01 02 02 03 04000000 01000000 03000000 02000000 12 03 06 03')
        self.assertEqual(self.read(), replacement)
        self.assertEqual(self.machine.mailbox_counts, (1, 0))
        for core, cause in ((0, 8), (1, 1)):
            saved = self.client.transact(Command.READ_SNAPSHOT_EXT, core).payload
            self.assertEqual(saved[:4], bytes([1, cause, core, 0x55]))
            self.assertEqual(saved[8:], bytes.fromhex('ffffffff 02 01'))
            self.client.transact(Command.ACK_SNAPSHOT, core)
            self.assertEqual(self.read(), replacement)

    def test_frozen_read_replay_and_bad_crc_ack(self):
        self.configure(deadline=0)
        self.arm()
        self.machine.tick(1)
        self.endpoint.exchange(encode_request(Request(33, 0x62)))
        partial = self.endpoint.exchange(bytes(11))
        self.machine.tick(0)
        retry = self.endpoint.exchange(bytes(40))
        self.assertEqual(partial, retry[:11])
        self.assertEqual(decode_response(retry[1:32]).payload, bytes(23) + b'\x03')
        saved = self.read()
        self.assertEqual(saved[:4], bytes.fromhex('01 03 04 00'))
        ack = bytearray(encode_request(Request(34, 0x63)))
        ack[-1] ^= 1
        self.endpoint.exchange(ack)
        self.assertEqual(decode_response(self.endpoint.exchange(bytes(40))[1:8]).status, Status.BAD_CRC)
        self.assertEqual(self.read(), saved)
        # A short ACK fetch can be retried without clearing the next event.
        self.endpoint.exchange(encode_request(Request(35, 0x63)))
        self.endpoint.exchange(bytes(11))
        self.machine.tick(1)
        self.machine.tick(0x44)
        self.assertEqual(decode_response(self.endpoint.exchange(bytes(40))[1:8]).status, Status.OK)
        self.assertEqual(self.read()[:12], bytes.fromhex('01 03 04 44 00000000 03000000'))

    def test_monitor_does_not_advance_on_a_rolled_back_model_tick(self):
        self.client.load_program(0, assemble('LD R0,R1\nHALT'))
        self.client.transact(Command.START, 0)
        self.configure(width=(0, 0), deadline=0)
        self.arm()
        self.machine.tick(1)
        with self.assertRaises(ModelError):
            self.machine.tick(0)
        self.client.transact(Command.STOP, 0)
        self.machine.tick(1)
        self.assertEqual(self.read(), bytes(23) + b'\x03')

    def test_saturated_width_is_not_truncated_in_readback(self):
        self.configure(width=(0, 65535))
        self.arm()
        self.machine.tick(1)
        for _ in range(65536):
            self.machine.tick(0)
        self.machine.tick(1)
        self.assertEqual(self.read()[:12], bytes.fromhex('01 01 01 01 00000100 01000100'))

    def test_python_host_matches_independently_scored_serial_traces(self):
        for case in traces():
            with self.subTest(name=case.name):
                self.endpoint.reset()
                self.client.transact(0x60, payload=case.config)
                self.arm()
                # The model consumes synchronized samples directly, starting at tick zero.
                for sample in case.pins:
                    self.machine.tick(sample)
                expected = bytes(12)
                if case.events:
                    first = case.events[0]
                    expected = pack('<4BII', 1, first.rule, first.mask, case.pins[first.tick],
                                    first.interval, first.tick)
                self.assertEqual(self.read(), expected + bytes(11) + b'\x03')
