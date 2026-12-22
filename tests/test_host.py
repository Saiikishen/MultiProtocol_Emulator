"""Host contract checks against wire literals and observable machine behavior.

These byte-transaction tests do not validate SPI edges, partial final bits, CDC,
or physical timing. The CRC reference deliberately uses the opposite bit order
and polynomial representation from the production reflected implementation.
"""
from copy import deepcopy
import unittest

from emulator.assembler import assemble
from emulator.host import (
    Command, HostClient, HostEndpoint, HostError, Request, Response, Status,
    crc16, decode_request, decode_response, encode_request, encode_response,
)
from emulator.model import Machine


def reference_crc(data):
    def reflect(value, width):
        return int(f'{value:0{width}b}'[::-1], 2)
    value = 0xffff
    for byte in data:
        value ^= reflect(byte, 8) << 8
        for _ in range(8):
            value = ((value << 1) ^ (0x8005 if value & 0x8000 else 0)) & 0xffff
    return reflect(value, 16)


def raw_request(command, core=0xff, address=0, count=0, payload=b'', seq=0):
    body = bytes([0xa5, 1, seq, command, core])
    body += address.to_bytes(2, 'little') + bytes([count, len(payload)]) + payload
    return body + reference_crc(body).to_bytes(2, 'little')


def image_bytes(words):
    return b''.join(word.to_bytes(4, 'little') for word in words)


class HostTests(unittest.TestCase):
    def setUp(self):
        self.machine = Machine()
        self.endpoint = HostEndpoint(self.machine)
        self.client = HostClient(self.endpoint)

    def fetch(self):
        wire = self.endpoint.exchange(bytes(40))
        self.assertEqual(len(wire), 40)
        self.assertEqual(wire[0], 0)
        length = wire[5]
        response = wire[1:8 + length]
        self.assertEqual(reference_crc(response[:-2]), int.from_bytes(response[-2:], 'little'))
        self.assertEqual(wire[8 + length:], bytes(32 - length))
        return decode_response(response)

    def send(self, command, core=0xff, address=0, count=0, payload=b'', seq=0):
        request = raw_request(command, core, address, count, payload, seq)
        self.assertFalse(self.endpoint.ready)
        self.assertEqual(self.endpoint.exchange(request), bytes(len(request)))
        self.assertTrue(self.endpoint.ready)
        response = self.fetch()
        self.assertFalse(self.endpoint.ready)
        self.assertEqual(response.seq, seq)
        return response

    def ok(self, command, **kwargs):
        response = self.send(command, **kwargs)
        self.assertEqual(response.status, Status.OK)
        return response.payload

    def begin(self, length, core=0):
        return self.ok(Command.BEGIN_PROGRAM, core=core, payload=length.to_bytes(4, 'little'))

    def chunk(self, words, core=0, address=0):
        return self.ok(Command.WRITE_PROGRAM, core=core, address=address,
                       count=len(words), payload=image_bytes(words))

    def commit(self, words, core=0):
        return self.ok(Command.COMMIT_PROGRAM, core=core,
                       payload=reference_crc(image_bytes(words)).to_bytes(2, 'little'))

    def assert_rejected_without_mutation(self, command, expected, **kwargs):
        before = deepcopy(self.machine.__dict__)
        response = self.send(command, **kwargs)
        self.assertEqual(response.status, expected)
        self.assertEqual(self.machine.__dict__, before)

    def test_literal_frames_byte_order_and_known_crc(self):
        self.assertEqual(crc16(b'123456789'), 0x4b37)
        request = Request(0x2a, Command.WRITE_DATA, core=0, address=0x1234,
                          count=2, payload=bytes.fromhex('efbe3412'))
        golden = bytes.fromhex('a5012a200034120204efbe3412fb07')
        self.assertEqual(encode_request(request), golden)
        self.assertEqual(decode_request(golden), request)
        self.assertEqual(encode_response(Response(0x2a, Status.OK)),
                         bytes.fromhex('5a012a00005c39'))
        self.assertEqual(decode_response(bytes.fromhex('5a012a00005c39')),
                         Response(0x2a, Status.OK))

    def test_crc_single_bit_errors_do_not_write_data(self):
        valid = raw_request(Command.WRITE_DATA, core=0, address=2,
                            count=2, payload=bytes.fromhex('efbe3412'))
        # Corrupt every payload and CRC bit; neither data word may be written.
        for bit in range(9 * 8, len(valid) * 8):
            with self.subTest(bit=bit):
                bad = bytearray(valid)
                bad[bit // 8] ^= 1 << (bit % 8)
                before = deepcopy(self.machine.__dict__)
                self.endpoint.exchange(bytes(bad))
                self.assertEqual(self.fetch().status, Status.BAD_CRC)
                self.assertEqual(self.machine.__dict__, before)

    def test_truncated_overlong_and_bad_length_frames_do_not_commit(self):
        valid = raw_request(Command.WRITE_DATA, core=0, count=2,
                            payload=bytes.fromhex('efbe3412'))
        bad_length = bytearray(valid[:-2])
        bad_length[8] = 3
        bad_length = bytes(bad_length) + reference_crc(bad_length).to_bytes(2, 'little')
        frames = [valid[:size] for size in range(1, len(valid))]
        frames += [valid + b'\0', bad_length,
                   raw_request(Command.WRITE_DATA, core=0, count=17, payload=bytes(34))]
        for frame in frames:
            with self.subTest(frame=frame.hex()):
                before = deepcopy(self.machine.__dict__)
                self.endpoint.exchange(frame)
                self.assertNotEqual(self.fetch().status, Status.OK)
                self.assertEqual(self.machine.__dict__, before)

    def test_bad_magic_version_and_unknown_command_are_rejected(self):
        for index, value in [(0, 0xa4), (1, 2)]:
            body = bytearray(raw_request(Command.INFO)[:-2])
            body[index] = value
            frame = bytes(body) + reference_crc(body).to_bytes(2, 'little')
            before = deepcopy(self.machine.__dict__)
            self.endpoint.exchange(frame)
            self.assertNotEqual(self.fetch().status, Status.OK)
            self.assertEqual(self.machine.__dict__, before)
        self.assert_rejected_without_mutation(0xfe, Status.BAD_COMMAND)

    def test_pending_response_replays_and_blocks_new_commands(self):
        self.endpoint.exchange(raw_request(Command.WRITE_DATA, core=0, count=1,
                                            payload=b'\x34\x12', seq=77))
        first = self.endpoint.exchange(bytes(41))
        self.assertTrue(self.endpoint.ready)
        self.assertEqual(self.endpoint.exchange(bytes(9)), first[:9])
        ignored = raw_request(Command.WRITE_DATA, core=0, count=1, payload=b'\x78\x56')
        self.assertEqual(self.endpoint.exchange(ignored), bytes(len(ignored)))
        self.assertTrue(self.endpoint.ready)
        self.assertEqual(self.machine.cores[0].data[0], 0x1234)
        self.assertEqual(self.endpoint.exchange(bytes(40)), first[:40])
        self.assertFalse(self.endpoint.ready)
        self.assertEqual(self.endpoint.exchange(bytes(40)), bytes(40))

    def test_information_reports_32_bit_capacity(self):
        info = self.ok(Command.INFO)
        self.assertEqual(info, bytes([1, 2, 32, 4, 2, 2, 8, 16])
                         + (256).to_bytes(4, 'little') * 2)
        large = HostEndpoint(Machine(program_words=65536, data_words=65536))
        client = HostClient(large)
        info = client.transact(Command.INFO).payload
        self.assertEqual(info[8:], (65536).to_bytes(4, 'little') * 2)
        client.transact(Command.BEGIN_PROGRAM, core=0, payload=(65536).to_bytes(4, 'little'))
        progress = client.transact(Command.PROGRAM_STATUS, core=0).payload
        self.assertEqual(progress[:8], (65536).to_bytes(4, 'little') + bytes(4))

    def test_loading_is_invalid_until_complete_crc_commit(self):
        words = assemble('LDI R0,0x1234\nHALT')
        self.begin(len(words))
        self.chunk(words[:1])
        self.assert_rejected_without_mutation(Command.START, Status.NO_PROGRAM, core=0)
        self.assert_rejected_without_mutation(Command.COMMIT_PROGRAM, Status.UPLOAD_INCOMPLETE,
                                              core=0, payload=b'\0\0')
        self.chunk(words[1:], address=1)
        self.assert_rejected_without_mutation(Command.COMMIT_PROGRAM, Status.IMAGE_CRC,
                                              core=0, payload=b'\0\0')
        self.assertFalse(self.machine.cores[0].program_valid)
        self.commit(words)
        self.assertEqual(self.machine.cores[0].program, tuple(words))
        self.assertTrue(self.machine.cores[0].program_valid)
        self.ok(Command.START, core=0)
        for _ in range(4):
            self.machine.tick()
        self.assertEqual(self.machine.cores[0].regs[0], 0x1234)
        self.assertFalse(self.machine.cores[0].running)

    def test_begin_replaces_old_image_without_touching_peer_or_data(self):
        self.client.load_program(0, assemble('HALT'))
        self.client.load_program(1, assemble('JMP 0'))
        self.ok(Command.WRITE_DATA, core=0, address=3, count=1, payload=b'\xef\xbe')
        self.ok(Command.START, core=1)
        peer = deepcopy(self.machine.cores[1])
        self.begin(2)
        self.assertFalse(self.machine.cores[0].program_valid)
        self.assertEqual(self.machine.cores[0].program, ())
        self.assertEqual(self.machine.cores[0].data[3], 0xbeef)
        self.assertEqual(self.machine.cores[0].oe, 0)
        self.assertEqual(self.machine.cores[1], peer)
        self.assert_rejected_without_mutation(Command.START, Status.NO_PROGRAM, core=0)

    def test_program_order_bounds_and_alignment_preserve_upload_cursor(self):
        self.begin(3)
        self.chunk([0x01000000])
        progress = self.ok(Command.PROGRAM_STATUS, core=0)
        cases = [dict(address=0, count=1, payload=bytes(4)),
                 dict(address=2, count=1, payload=bytes(4)),
                 dict(address=1, count=3, payload=bytes(12)),
                 dict(address=1, count=1, payload=bytes(3)),
                 dict(address=1, count=0),
                 dict(address=1, count=9, payload=bytes(32))]
        for args in cases:
            with self.subTest(args=args):
                before = deepcopy(self.machine.__dict__)
                response = self.send(Command.WRITE_PROGRAM, core=0, **args)
                self.assertNotEqual(response.status, Status.OK)
                self.assertEqual(self.machine.__dict__, before)
                self.assertEqual(self.ok(Command.PROGRAM_STATUS, core=0), progress)
        self.assertEqual(int.from_bytes(progress[:4], 'little'), 3)
        self.assertEqual(int.from_bytes(progress[4:8], 'little'), 1)
        self.assertEqual(int.from_bytes(progress[8:], 'little'), reference_crc(bytes.fromhex('00000001')))

    def test_loader_client_handles_multiple_chunks_and_raw_illegal_instruction(self):
        words = [0] * 16 + [0xff000000]
        self.client.load_program(1, words)
        self.assertEqual(self.machine.cores[1].program, tuple(words))
        self.ok(Command.START, core=1, address=16)
        self.machine.tick()
        self.machine.tick()
        self.assertEqual(self.machine.cores[1].snapshot.cause, 'ILLEGAL_ENCODING')

    def test_running_core_rejects_memory_access_and_pin_changes(self):
        self.client.load_program(0, assemble('PIN 0,HIGH\nJMP 1'))
        self.ok(Command.CONFIG_PINS, core=0, payload=b'\x01\0')
        self.ok(Command.START, core=0)
        self.machine.tick()
        self.machine.tick()
        cases = [(Command.BEGIN_PROGRAM, dict(payload=(1).to_bytes(4, 'little'))),
                 (Command.WRITE_DATA, dict(count=1, payload=b'\x01\0')),
                 (Command.READ_DATA, dict(count=1)),
                 (Command.CONFIG_PINS, dict(payload=b'\x02\0')),
                 (Command.START, {})]
        for command, args in cases:
            with self.subTest(command=command):
                self.assert_rejected_without_mutation(command, Status.CORE_RUNNING, core=0, **args)
        self.ok(Command.STOP, core=0)
        self.assertEqual(self.machine.cores[0].oe, 0)
        self.assertFalse(self.machine.cores[0].running)

    def test_data_write_bounds_and_uninitialized_read(self):
        self.assert_rejected_without_mutation(Command.WRITE_DATA, Status.ADDRESS_RANGE,
                                              core=0, address=255, count=2, payload=bytes(4))
        self.assert_rejected_without_mutation(Command.READ_DATA, Status.UNINITIALIZED_DATA,
                                              core=0, count=1)
        payload = bytes.fromhex('0100efbeffff')
        self.ok(Command.WRITE_DATA, core=0, address=253, count=3, payload=payload)
        self.assertEqual(self.ok(Command.READ_DATA, core=0, address=253, count=3), payload)
        self.assert_rejected_without_mutation(Command.READ_DATA, Status.UNINITIALIZED_DATA,
                                              core=0, address=252, count=4)
        self.assert_rejected_without_mutation(Command.WRITE_DATA, Status.BAD_FIELDS,
                                              core=0, address=253, count=2, payload=b'\0\0')

    def test_maximum_response_and_last_16_bit_address(self):
        payload = bytes(range(32))
        self.ok(Command.WRITE_DATA, core=0, address=240, count=16, payload=payload)
        self.assertEqual(self.ok(Command.READ_DATA, core=0, address=240, count=16), payload)
        large = HostClient(HostEndpoint(Machine(data_words=65536)))
        large.transact(Command.WRITE_DATA, core=1, address=65535, count=1, payload=b'\x34\x12')
        self.assertEqual(large.transact(Command.READ_DATA, core=1, address=65535, count=1).payload,
                         b'\x34\x12')
        with self.assertRaises(HostError) as caught:
            large.transact(Command.WRITE_DATA, core=1, address=65535, count=2, payload=bytes(4))
        self.assertEqual(caught.exception.status, Status.ADDRESS_RANGE)
        self.assertEqual(large.transact(Command.READ_DATA, core=1, address=65535, count=1).payload,
                         b'\x34\x12')

    def test_pin_conflicts_and_open_drain_subset_are_atomic(self):
        self.ok(Command.CONFIG_PINS, core=0, payload=b'\x03\x03')
        self.assert_rejected_without_mutation(Command.CONFIG_PINS, Status.PIN_CONFLICT,
                                              core=1, payload=b'\x02\0')
        self.assert_rejected_without_mutation(Command.CONFIG_PINS, Status.BAD_FIELDS,
                                              core=1, payload=b'\x04\x08')
        self.ok(Command.CONFIG_PINS, core=1, payload=b'\x04\0')
        self.assertEqual(self.machine.cores[0].open_drain_mask, 3)
        self.assertEqual(self.machine.cores[1].owner_mask, 4)

    def test_invalid_targets_and_unused_fields_have_no_effect(self):
        cases = [(Command.STATUS, dict(core=2), Status.BAD_CORE),
                 (Command.INFO, dict(core=0), Status.BAD_CORE),
                 (Command.STATUS, dict(core=0, address=1), Status.BAD_FIELDS),
                 (Command.STOP, dict(core=0, count=1), Status.BAD_FIELDS),
                 (Command.ACK_SNAPSHOT, dict(core=0, payload=b'\0'), Status.BAD_FIELDS),
                 (Command.READ_SNAPSHOT_EXT, dict(core=0xff), Status.BAD_CORE),
                 (Command.READ_SNAPSHOT_EXT, dict(core=2), Status.BAD_CORE),
                 (Command.READ_SNAPSHOT_EXT, dict(core=0, address=1), Status.BAD_FIELDS),
                 (Command.READ_SNAPSHOT_EXT, dict(core=1, count=1), Status.BAD_FIELDS),
                 (Command.READ_SNAPSHOT_EXT, dict(core=1, payload=b'\0'), Status.BAD_FIELDS),
                 (Command.BEGIN_PROGRAM, dict(core=0, payload=bytes(4)), Status.BAD_COUNT),
                 (Command.BEGIN_PROGRAM, dict(core=0, payload=(257).to_bytes(4, 'little')), Status.BAD_COUNT),
                 (Command.WRITE_PROGRAM, dict(core=0, count=1, payload=bytes(4)), Status.NO_UPLOAD)]
        for command, args, status in cases:
            with self.subTest(command=command, args=args):
                self.assert_rejected_without_mutation(command, status, **args)

    def test_dual_start_validates_both_before_starting_either(self):
        self.client.load_program(0, assemble('PIN 0,HIGH\nHALT'))
        self.ok(Command.CONFIG_PINS, core=0, payload=b'\x01\0')
        self.assert_rejected_without_mutation(Command.START_BOTH, Status.NO_PROGRAM,
                                              payload=bytes(4))
        self.client.load_program(1, assemble('PIN 1,HIGH\nHALT'))
        self.ok(Command.CONFIG_PINS, core=1, payload=b'\x02\0')
        self.assert_rejected_without_mutation(Command.START_BOTH, Status.ADDRESS_RANGE,
                                              payload=bytes.fromhex('00000200'))
        self.ok(Command.START_BOTH, payload=bytes(4))
        self.assertEqual(self.machine.cycle, 0)
        self.assertTrue(all(core.running for core in self.machine.cores))
        self.assertEqual(self.machine.tick().oe, 0)
        frame = self.machine.tick()
        self.assertEqual((frame.cycle, frame.output, frame.oe), (1, 3, 3))

    def test_peer_loading_does_not_change_running_pin_trace(self):
        self.client.load_program(0, assemble('PIN 0,HIGH\nSLEEP 1\nPIN 0,LOW\nJMP 0'))
        self.ok(Command.CONFIG_PINS, core=0, payload=b'\x01\0')
        self.ok(Command.START, core=0)
        reference = deepcopy(self.machine)
        words = [0] * 9 + [0x01000000]
        actions = [lambda: self.begin(len(words), core=1),
                   lambda: self.chunk(words[:8], core=1),
                   lambda: self.chunk(words[8:], core=1, address=8),
                   lambda: self.commit(words, core=1)]
        for action in actions:
            action()
            self.assertEqual(self.machine.cycle, reference.cycle)
            for _ in range(7):
                self.assertEqual(self.machine.tick(), reference.tick())
                self.assertEqual(self.machine.cores[0], reference.cores[0])
        self.assertTrue(self.machine.cores[1].program_valid)
        self.assertFalse(self.machine.cores[1].running)

    def test_live_status_is_captured_once_and_response_replay_is_coherent(self):
        self.client.load_program(0, assemble('WAIT 0,HIGH,3\nHALT'))
        self.ok(Command.START, core=0)
        self.machine.tick(0)
        self.endpoint.exchange(raw_request(Command.STATUS, core=0, seq=9))
        captured = self.endpoint.exchange(bytes(41))[:40]
        for _ in range(8):
            self.machine.tick(0)
        self.assertEqual(self.endpoint.exchange(bytes(40)), captured)
        response = decode_response(captured[1:8 + captured[5]])
        payload = response.payload
        self.assertEqual(payload[:4], bytes([1, 1, 2, 0]))
        self.assertEqual(int.from_bytes(payload[12:16], 'little'), 1)
        self.assertFalse(self.machine.cores[0].running)

    def test_snapshot_serialization_is_frozen_until_explicit_ack(self):
        self.client.load_program(1, assemble('WAIT 2,HIGH,0\nHALT'))
        self.ok(Command.START, core=1)
        self.machine.tick(0xa0)
        self.machine.tick(0xa0)
        snapshot = self.ok(Command.READ_SNAPSHOT, core=1)
        self.assertEqual(snapshot, bytes([1, 1, 1, 0xa0]) + bytes(4) + (1).to_bytes(4, 'little'))
        self.assertEqual(self.ok(Command.READ_SNAPSHOT, core=0), bytes(12))
        self.endpoint.exchange(raw_request(Command.READ_SNAPSHOT, core=1))
        self.machine.acknowledge(1)
        self.assertEqual(self.fetch().payload, snapshot)
        self.assertEqual(self.ok(Command.READ_SNAPSHOT, core=1), bytes(12))
        self.ok(Command.ACK_SNAPSHOT, core=1)

    def test_extended_snapshot_fetch_survives_firmware_ack_and_replacement(self):
        self.client.load_program(0, assemble(
            'SEND R0,0\nWAIT 1,HIGH,0\nACK\nSEND R0,0\nSEND R0,0\nHALT'))
        self.ok(Command.START, core=0)
        for _ in range(4):
            self.machine.tick(0xa1)
        original = bytes.fromhex('01 01 00 a1 01000000 03000000 01 00')
        self.assertEqual(self.ok(0x40, core=0), original[:12])
        self.assertEqual(self.ok(0x42, core=1), bytes(14))
        self.endpoint.exchange(raw_request(0x42, core=0, seq=11))
        prefix = self.endpoint.exchange(bytes(19))  # Stop between the two counts.
        self.assertEqual(prefix[6:], original[:13])
        for _ in range(6):
            self.machine.tick(0x22)
        self.assertEqual(self.fetch(), Response(11, Status.OK, original))
        replacement = bytes.fromhex('01 08 00 22 04000000 09000000 02 00')
        self.assertEqual(self.ok(Command.READ_SNAPSHOT_EXT, core=0), replacement)
        self.assertEqual(self.ok(Command.READ_SNAPSHOT, core=0), replacement[:12])
        self.ok(Command.ACK_SNAPSHOT, core=0)
        self.assertEqual(self.ok(Command.READ_SNAPSHOT_EXT, core=0), bytes(14))
        self.assertEqual(self.ok(Command.MAILBOX_STATUS), b'\x02\x00')

    def test_global_mailbox_status_is_directional_and_replayed_without_resampling(self):
        self.assertEqual(self.ok(0x50), b'\x00\x00')
        self.client.load_program(0, assemble('SEND R0,0\nSEND R0,0\nHALT'))
        self.client.load_program(1, assemble('SEND R0,0\nHALT'))
        self.ok(Command.START_BOTH, payload=bytes(4))
        for _ in range(2):
            self.machine.tick()
        self.endpoint.exchange(raw_request(Command.MAILBOX_STATUS, seq=7))
        prefix = self.endpoint.exchange(bytes(8))
        self.assertEqual(prefix[6:8], b'\x01\x01')
        for _ in range(4):
            self.machine.tick()
        self.assertEqual(self.fetch(), Response(7, Status.OK, b'\x01\x01'))
        self.assertEqual(self.ok(Command.MAILBOX_STATUS), b'\x02\x01')
        self.assertEqual(self.ok(0x51), b'')
        self.assertEqual(self.ok(Command.MAILBOX_STATUS), bytes(2))

    def test_invalid_mailbox_commands_or_running_peer_cannot_flush(self):
        self.client.load_program(0, assemble('SEND R0,0\nHALT'))
        self.client.load_program(1, assemble('HALT'))
        self.ok(Command.START, core=0)
        for _ in range(2):
            self.machine.tick()
        self.assert_rejected_without_mutation(Command.CLEAR_MAILBOXES, Status.CORE_RUNNING)
        self.ok(Command.STOP, core=0)
        self.ok(Command.START, core=1)
        self.assert_rejected_without_mutation(Command.CLEAR_MAILBOXES, Status.CORE_RUNNING)
        self.ok(Command.STOP, core=1)
        for op in (Command.MAILBOX_STATUS, Command.CLEAR_MAILBOXES):
            self.assert_rejected_without_mutation(op, Status.BAD_CORE, core=0)
            for args in ({'address': 1}, {'count': 1}, {'payload': b'\x00'}):
                self.assert_rejected_without_mutation(op, Status.BAD_FIELDS, **args)
        self.assertEqual(self.ok(Command.MAILBOX_STATUS), b'\x01\x00')
        self.endpoint.reset()
        self.assertEqual(self.ok(Command.MAILBOX_STATUS), bytes(2))

    def test_mailbox_timeouts_visible_to_host_and_clear_preserves_records(self):
        # Core 0 polls an empty inbox on the same edge as the first push by core 1.
        self.client.load_program(0, assemble('RECV R0,0\nHALT'))
        self.client.load_program(1, assemble('SEND R0,0\nSEND R0,0\nSEND R0,1\nHALT'))
        self.ok(Command.START_BOTH, payload=bytes(4))
        for _ in range(9):
            self.machine.tick(0xa5)
        self.assertEqual(self.ok(Command.MAILBOX_STATUS), b'\x00\x02')
        self.ok(Command.CLEAR_MAILBOXES)
        self.assertEqual(self.ok(Command.MAILBOX_STATUS), bytes(2))
        for core, cause, pc, timestamp, counts in ((0, 9, 0, 1, (0, 0)), (1, 8, 2, 6, (0, 2))):
            record = self.ok(Command.READ_SNAPSHOT, core=core)
            self.assertEqual(record, bytes([1, cause, core, 0xa5]) +
                             pc.to_bytes(4, 'little') + timestamp.to_bytes(4, 'little'))
            self.assertEqual(self.ok(Command.READ_SNAPSHOT_EXT, core=core), record + bytes(counts))

    def test_reset_discards_pending_response_and_invalidates_partial_upload(self):
        self.client.load_program(0, assemble('PIN 0,HIGH\nJMP 1'))
        self.ok(Command.CONFIG_PINS, core=0, payload=b'\x01\0')
        self.ok(Command.START, core=0)
        self.machine.tick()
        self.machine.tick()
        self.begin(2, core=1)
        self.chunk([0], core=1)
        self.endpoint.exchange(raw_request(Command.STATUS, core=0))
        self.assertTrue(self.endpoint.ready)
        self.endpoint.reset()
        self.assertFalse(self.endpoint.ready)
        self.assertEqual(self.endpoint.exchange(bytes(40)), bytes(40))
        self.assertEqual(self.machine.cycle, 0)
        self.assertTrue(all(not c.running and not c.program_valid and c.oe == 0 for c in self.machine.cores))
        self.assertEqual(self.ok(Command.PROGRAM_STATUS, core=1), bytes(8) + b'\xff\xff')
        self.assert_rejected_without_mutation(Command.COMMIT_PROGRAM, Status.NO_UPLOAD,
                                              core=1, payload=b'\0\0')

    def test_client_reports_error_and_sequence_wraps(self):
        sequences = [self.client.transact(Command.INFO).seq for _ in range(258)]
        self.assertEqual(sequences, [index & 0xff for index in range(258)])
        with self.assertRaises(HostError) as caught:
            self.client.transact(Command.START, core=0)
        self.assertEqual(caught.exception.status, Status.NO_PROGRAM)
        self.assertFalse(self.endpoint.ready)
        self.assertEqual(self.client.transact(Command.INFO).status, Status.OK)

    def test_client_validates_entire_image_before_invalidating_existing_one(self):
        self.client.load_program(0, assemble('HALT'))
        before = deepcopy(self.machine.__dict__)
        for words in ([], [0] * 257, [0] * 8 + [-1], [0, True], [0, 1.0]):
            with self.subTest(words=words):
                with self.assertRaises(ValueError):
                    self.client.load_program(0, words)
                self.assertEqual(self.machine.__dict__, before)
                self.assertFalse(self.endpoint.ready)

    def test_empty_request_window_and_sequence_correlation_only(self):
        before = deepcopy(self.machine.__dict__)
        self.assertEqual(self.endpoint.exchange(b''), b'')
        self.assertTrue(self.endpoint.ready)
        self.assertEqual(self.endpoint.exchange(b''), b'')
        response = self.fetch()
        self.assertEqual((response.seq, response.status), (255, Status.BAD_FRAME))
        self.assertEqual(self.machine.__dict__, before)
        # Reusing a sequence number does not suppress a later valid command.
        self.ok(Command.WRITE_DATA, core=0, count=1, payload=b'\x01\0', seq=7)
        self.ok(Command.WRITE_DATA, core=0, count=1, payload=b'\x02\0', seq=7)
        self.assertEqual(self.machine.cores[0].data[0], 2)


if __name__ == '__main__':
    unittest.main()
