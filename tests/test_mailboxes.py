"""Independent expected values and edge times for the two mailbox FIFOs."""
from copy import deepcopy
import unittest

from emulator.assembler import assemble
from emulator.model import Machine, ModelError, Snapshot


def start(machine, index, source):
    machine.load(index, assemble(source))
    machine.start(index)


def ticks(machine, count):
    for _ in range(count):
        machine.tick()


class MailboxTests(unittest.TestCase):
    def test_simultaneous_transfers_use_pre_edge_state_in_both_directions(self):
        # Prefill the outgoing queue before the sender and receiver both EXEC
        # at cycle 3. A poll must not bypass an empty or replace a full FIFO.
        for sender in (0, 1):
            for before, after, send, recv, received in (
                ([], [99], 'EVENT', 'TIMEOUT', 0xbeef),
                ([11], [99], 'EVENT', 'EVENT', 11),
                ([11, 22], [22], 'TIMEOUT', 'EVENT', 11),
            ):
                with self.subTest(sender=sender, before=before):
                    m = Machine()
                    m.mailboxes[sender].extend(before)
                    start(m, sender, 'LDI R7,99\nSEND R7,0\nHALT')
                    start(m, 1 - sender, 'LDI R0,0xbeef\nRECV R0,0\nHALT')
                    ticks(m, 4)
                    tx, rx = m.cores[sender], m.cores[1 - sender]
                    self.assertEqual((tx.wait_result, rx.wait_result), (send, recv))
                    self.assertEqual(m.mailboxes[sender], after)
                    self.assertEqual(m.mailboxes[1 - sender], [])
                    self.assertEqual((tx.regs[7], rx.regs[0]), (99, received))
                    full_counts = (2, 0) if sender == 0 else (0, 2)
                    self.assertEqual(tx.snapshot, None if send == 'EVENT' else
                                     Snapshot(sender, 'MAILBOX_FULL', 1, 3, 0xff, full_counts))
                    self.assertEqual(rx.snapshot, None if recv == 'EVENT' else
                                     Snapshot(1 - sender, 'MAILBOX_EMPTY', 1, 3, 0xff, (0, 0)))

    def test_simultaneous_failures_retain_independent_counts_across_wrap_and_ack(self):
        m = Machine()
        m.cycle = 0xfffffffe
        m.mailboxes[0].extend([11, 12])
        m.mailboxes[1].append(21)
        start(m, 0, 'SEND R0,0\nRECV R1,0\nRECV R1,0\nACK\nHALT')
        start(m, 1, 'WAIT 0,HIGH,0\nRECV R1,0\nWAIT 0,HIGH,0\nHALT')
        first, second = m.cores
        m.tick()
        m.tick(0xa4)
        peer_record = Snapshot(1, 'WAIT_TIMEOUT', 0, 0xffffffff, 0xa4, (2, 1))
        self.assertEqual(first.snapshot, Snapshot(0, 'MAILBOX_FULL', 0, 0xffffffff, 0xa4, (2, 1)))
        self.assertEqual(second.snapshot, peer_record)

        ticks(m, 3)  # Both receivers pop at timestamp 1. Next failures occur at 3.
        self.assertEqual(m.mailboxes, [[12], []])
        m.acknowledge(0)
        m.tick(0x80)
        self.assertEqual(first.snapshot, Snapshot(0, 'MAILBOX_EMPTY', 2, 3, 0x80, (1, 0)))
        self.assertEqual(second.snapshot, peer_record)
        ticks(m, 2)  # Firmware ACK clears core 0 alone.
        self.assertIsNone(first.snapshot)
        self.assertEqual(second.snapshot, peer_record)
        m.reset()
        self.assertIsNone(second.snapshot)

    def test_full_duplex_fifo_order_and_reuse(self):
        m = Machine()
        for i, value in enumerate((0xffff, 0x1234)):
            start(m, i, f"""LDI R0,{value}
                SEND R0,0
                ADDI R0,1
                SEND R0,0
                RECV R1,0
                ADDI R0,1
                SEND R0,0
                RECV R2,0
                RECV R3,0
                HALT""")
        ticks(m, 8)
        self.assertEqual(m.mailboxes, [[0xffff, 0], [0x1234, 0x1235]])
        ticks(m, 12)
        self.assertEqual(m.mailboxes, [[], []])
        self.assertEqual(m.cores[0].regs[1:4], [0x1234, 0x1235, 0x1236])
        self.assertEqual(m.cores[1].regs[1:4], [0xffff, 0, 1])
        for core in m.cores:
            self.assertFalse(core.running)
            self.assertIsNone(core.snapshot)

    def test_receive_deadline_and_branches_across_timestamp_wrap(self):
        # RECV at C=0xfffffffe. SEND executes at C+2 and becomes visible at C+3.
        for timeout, result, offset in ((2, 'TIMEOUT', 2), (3, 'EVENT', 3), (4, 'EVENT', 3)):
            with self.subTest(timeout=timeout):
                m = Machine()
                m.cycle = 0xfffffffd
                branch = 'JEV' if result == 'EVENT' else 'JTO'
                start(m, 0, f'RECV R5,{timeout}\n{branch} ok\nNOP\nok: HALT')
                start(m, 1, 'LDI R1,0xcafe\nSEND R1,0\nHALT')
                rx = m.cores[0]
                ticks(m, 1 + offset)
                self.assertEqual((rx.phase, rx.pc, rx.wait_result), ('WAIT', 0, None))
                m.tick(0xa5)
                self.assertEqual((rx.phase, rx.pc, rx.wait_result), ('FETCH', 1, result))
                if result == 'TIMEOUT':
                    self.assertEqual(rx.snapshot, Snapshot(0, 'MAILBOX_EMPTY', 0, 0, 0xa5, (0, 0)))
                    self.assertEqual((rx.regs[5], m.mailboxes[1]), (0, [0xcafe]))
                else:
                    self.assertIsNone(rx.snapshot)
                    self.assertEqual((rx.regs[5], m.mailboxes[1]), (0xcafe, []))
                m.tick()
                self.assertEqual(rx.pc, 1)
                m.tick()
                self.assertEqual(rx.pc, 3)

    def test_full_sender_completes_once_at_first_available_edge(self):
        m = Machine()
        start(m, 0, 'LDI R2,10\nSEND R2,0\nADDI R2,1\nSEND R2,0\nADDI R2,1\nSEND R2,2\nHALT')
        ticks(m, 11)
        start(m, 1, 'RECV R1,0\nHALT')
        ticks(m, 2)  # Sender waits at cycle 11. The peer pops at cycle 12.
        self.assertEqual((m.cores[0].phase, m.cores[0].wait_result), ('WAIT', None))
        self.assertEqual((m.mailboxes[0], m.cores[1].regs[1]), ([11], 10))
        m.tick()  # Deadline at cycle 13.
        self.assertEqual((m.cores[0].wait_result, m.mailboxes[0]), ('EVENT', [11, 12]))
        ticks(m, 2)
        self.assertEqual(m.mailboxes[0], [11, 12])
        self.assertIsNone(m.cores[0].snapshot)

    def test_max_wait_and_first_failure_retention(self):
        m = Machine()
        m.mailboxes[0].extend([41, 42])
        start(m, 0, 'SEND R0,65535\nRECV R2,0\nHALT')
        ticks(m, 65536)
        self.assertEqual((m.cores[0].phase, m.cores[0].snapshot), ('WAIT', None))
        m.tick(0x55)
        ticks(m, 4)
        self.assertFalse(m.cores[0].running)
        self.assertEqual(m.cores[0].snapshot, Snapshot(0, 'MAILBOX_FULL', 0, 65536, 0x55, (2, 0)))
        self.assertEqual(m.mailboxes, [[41, 42], []])

    def test_stop_cancels_pending_transfer_and_reload_retains_messages(self):
        m = Machine()
        start(m, 1, 'RECV R3,20\nHALT')
        ticks(m, 2)
        m.stop(1)
        start(m, 0, 'LDI R0,42\nSEND R0,0\nHALT')
        ticks(m, 6)
        self.assertEqual(m.mailboxes, [[42], []])
        self.assertEqual(m.cores[1].regs[3], 0)
        m.load(0, [0xff000000])
        m.start(0)
        ticks(m, 2)
        self.assertEqual(m.cores[0].snapshot.cause, 'ILLEGAL_ENCODING')
        m.start(1)
        ticks(m, 2)
        self.assertEqual(m.cores[1].regs[3], 42)
        self.assertEqual(m.mailboxes, [[], []])
        self.assertEqual(m.cores[0].snapshot.mailbox_counts, (1, 0))

    def test_clear_requires_both_stopped_and_reset_always_discards(self):
        for active in (0, 1):
            m = Machine()
            m.mailboxes[0].append(1)
            m.mailboxes[1].append(2)
            start(m, active, 'SEND R0,0')
            m.tick()
            with self.assertRaises(ValueError):
                m.clear_mailboxes()
            self.assertEqual(m.mailboxes, [[1], [2]])
            m.stop(active)
            m.tick()
            self.assertEqual(m.mailboxes, [[1], [2]])
            m.clear_mailboxes()
            self.assertEqual(m.mailboxes, [[], []])
            m.start(active)
            ticks(m, 2)
            self.assertEqual(m.mailboxes[active], [0])
            m.reset()
            self.assertEqual(m.mailboxes, [[], []])

    def test_reserved_fields_fault_without_transfer(self):
        for raw in (0x1d800000, 0x1d010000, 0x1e800000, 0x1e010000):
            with self.subTest(word=hex(raw)):
                m = Machine()
                m.mailboxes[1].append(3)
                m.load(0, [raw])
                m.start(0)
                ticks(m, 2)
                self.assertEqual(m.cores[0].snapshot.cause, 'ILLEGAL_ENCODING')
                self.assertEqual(m.mailboxes, [[], [3]])

    def test_peer_model_error_rolls_back_push_and_pop(self):
        for op in ('SEND', 'RECV'):
            m = Machine()
            m.mailboxes[1].append(21)
            start(m, 0, f'{op} R0,0')
            start(m, 1, 'LD R0,R1')
            m.tick()
            before = deepcopy(m.__dict__)
            with self.assertRaises(ModelError):
                m.tick()
            self.assertEqual(m.__dict__, before)
