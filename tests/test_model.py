"""Behavioral checks with explicit cycle expectations, not encoder round trips."""
from copy import deepcopy
from dataclasses import FrozenInstanceError
import unittest

from emulator.assembler import assemble
from emulator.isa import Opcode, encode
from emulator.model import Machine, ModelError


def run(machine, limit=1000, inputs=0xff):
    frames = []
    for _ in range(limit):
        if not any(core.running for core in machine.cores):
            return frames
        frames.append(machine.tick(inputs(machine.cycle) if callable(inputs) else inputs))
    raise AssertionError('model did not terminate within the test budget')


class ModelTests(unittest.TestCase):
    def machine(self, source, **kwargs):
        machine = Machine(**kwargs)
        machine.load(0, assemble(source, capacity=machine.program_words))
        return machine

    def test_literal_word_and_fetch_execute_edges(self):
        machine = Machine()
        machine.load(0, [0x02101234, 0x01000000])
        machine.start(0)
        self.assertEqual(machine.tick().cycle, 0)
        self.assertEqual(machine.cores[0].regs[1], 0)
        self.assertEqual(machine.tick().cycle, 1)
        self.assertEqual(machine.cores[0].regs[1], 0x1234)
        self.assertEqual(machine.cores[0].pc, 1)
        run(machine)
        self.assertEqual(machine.cycle, 4)
        self.assertIsNone(machine.cores[0].snapshot)

    def test_arithmetic_logical_and_shift_results(self):
        cases = [('ADD R0,R1', 0xffff, 2, 1), ('SUB R0,R1', 0, 1, 0xffff),
                 ('AND R0,R1', 0xa55a, 0x0ff0, 0x0550),
                 ('OR R0,R1', 0xa500, 0x005a, 0xa55a),
                 ('XOR R0,R1', 0xa55a, 0xffff, 0x5aa5),
                 ('MOV R0,R1', 0xffff, 0x1234, 0x1234),
                 ('ADDI R0,-1', 0, 0, 0xffff), ('ANDI R0,255', 0x1234, 0, 0x34),
                 ('XORI R0,0xffff', 0x1234, 0, 0xedcb),
                 ('SHL R0,1', 0x8001, 0, 2), ('SHR R0,15', 0x8000, 0, 1),
                 ('SHR R0,0', 0xabcd, 0, 0xabcd)]
        for op, left, right, expected in cases:
            with self.subTest(op=op):
                machine = self.machine(f'LDI R0,{left}\nLDI R1,{right}\n{op}\nHALT')
                machine.start(0)
                run(machine)
                self.assertEqual(machine.cores[0].regs[0], expected)
                self.assertIsNone(machine.cores[0].snapshot)
                self.assertEqual(machine.cycle, 8)

    def test_load_latency_and_store_readback(self):
        machine = self.machine('LDI R1,7\nLD R0,R1\nHALT', data_words=8)
        machine.write_data(0, 7, 0xbeef)
        machine.start(0)
        for _ in range(4):
            machine.tick()
        self.assertEqual(machine.cores[0].regs[0], 0)
        machine.tick()
        self.assertEqual(machine.cores[0].regs[0], 0xbeef)
        run(machine)
        self.assertEqual(machine.cycle, 7)
        stored = self.machine('LDI R0,0x4321\nLDI R1,0\nST R0,R1\nLD R2,R1\nHALT')
        stored.start(0)
        run(stored)
        self.assertEqual(stored.cores[0].regs[2], 0x4321)

    def test_uninitialized_read_is_atomic_model_error(self):
        machine = self.machine('LD R0,R1\nHALT')
        machine.load(1, assemble('LDI R0,99\nHALT'))
        machine.start(0)
        machine.start(1)
        machine.tick()
        before = deepcopy(machine.__dict__)
        with self.assertRaises(ModelError):
            machine.tick()
        self.assertEqual(machine.__dict__, before)
        self.assertIsNone(machine.cores[0].snapshot)

    def test_taken_and_untaken_branches_have_equal_cost(self):
        for source, expected in [
            ('LDI R0,0\nJZ R0,done\nLDI R1,99\ndone: HALT', 0),
            ('LDI R0,1\nJZ R0,done\nLDI R1,99\ndone: HALT', 99),
            ('LDI R0,1\nJNZ R0,done\nLDI R1,99\ndone: HALT', 0),
            ('LDI R0,0\nJNZ R0,done\nLDI R1,99\ndone: HALT', 99),
        ]:
            machine = self.machine(source)
            machine.start(0)
            for _ in range(4):
                machine.tick()
            self.assertEqual(machine.cores[0].phase, 'FETCH')
            run(machine)
            self.assertEqual(machine.cores[0].regs[1], expected)
        unsigned = self.machine('LDI R0,0xffff\nLDI R1,1\nBLTU R0,R1,done\nLDI R2,7\ndone: HALT')
        unsigned.start(0)
        run(unsigned)
        self.assertEqual(unsigned.cores[0].regs[2], 7)

    def test_wait_before_on_and_after_deadline(self):
        for event_cycle, result, resolution in [(4, 'EVENT', 4), (5, 'EVENT', 5), (6, 'TIMEOUT', 5)]:
            with self.subTest(event_cycle=event_cycle):
                machine = self.machine('WAIT 0,HIGH,4\nJEV event\nLDI R0,9\nHALT\nevent: LDI R0,7\nHALT')
                machine.start(0)
                while machine.cycle <= resolution:
                    machine.tick(1 if machine.cycle >= event_cycle else 0)
                self.assertEqual(machine.cores[0].wait_result, result)
                self.assertEqual(machine.cores[0].pc, 1)
                machine.tick(1)
                machine.tick(1)
                self.assertEqual(machine.cores[0].pc, 4 if result == 'EVENT' else 2)
                run(machine)
                self.assertEqual(machine.cores[0].regs[0], 7 if result == 'EVENT' else 9)
                if result == 'TIMEOUT':
                    self.assertEqual(machine.cores[0].snapshot.timestamp, 5)
                    self.assertEqual(machine.cores[0].snapshot.pc, 0)
                else:
                    self.assertIsNone(machine.cores[0].snapshot)

    def test_wait_zero_already_satisfied_and_result_is_separate(self):
        for pins, result in [(0, 'TIMEOUT'), (1, 'EVENT')]:
            machine = self.machine('WAIT 0,HIGH,0\nLDI R0,123\nJTO timeout\nLDI R1,1\nHALT\ntimeout: HALT')
            machine.start(0)
            run(machine, inputs=pins)
            self.assertEqual(machine.cores[0].wait_result, result)
            self.assertEqual(machine.cores[0].regs[0], 123)
            self.assertEqual(machine.cores[0].regs[1], int(pins == 1))
        no_wait = self.machine('JEV fail\nJTO fail\nLDI R0,1\nHALT\nfail: HALT')
        no_wait.start(0)
        run(no_wait)
        self.assertEqual(no_wait.cores[0].regs[0], 1)

    def test_maximum_wait_and_timestamp_wrap(self):
        machine = self.machine('WAIT 0,HIGH,65535\nHALT')
        machine.cycle = (1 << 32) - 3
        start = machine.cycle
        machine.start(0)
        run(machine, limit=65540, inputs=0)
        self.assertEqual(machine.cores[0].snapshot.timestamp, (start + 1 + 65535) & 0xffffffff)
        self.assertEqual(machine.cycle - start, 65539)

    def test_sleep_exact_raw_tick_cost(self):
        for delay in (0, 1, 14):
            machine = self.machine(f'PIN 0,HIGH\nSLEEP {delay}\nPIN 0,LOW\nHALT')
            machine.configure_pins(0, 1)
            machine.start(0)
            frames = run(machine)
            high = next(f.cycle for f in frames if f.oe & f.output & 1)
            low = next(f.cycle for f in frames if f.oe & 1 and not f.output & 1)
            self.assertEqual(low - high, delay + 4)

    def test_first_record_retention_acknowledgment_and_sources(self):
        machine = self.machine('WAIT 0,HIGH,0\nWAIT 1,HIGH,0\nHALT')
        machine.load(1, assemble('WAIT 2,HIGH,0\nHALT'))
        machine.start(0)
        machine.start(1)
        machine.tick(0)
        machine.tick(0)
        first = machine.cores[0].snapshot
        with self.assertRaises(FrozenInstanceError):
            first.pc = 3
        machine.acknowledge(1)
        run(machine, inputs=0)
        self.assertEqual(machine.cores[0].snapshot, first)
        self.assertIsNone(machine.cores[1].snapshot)
        acknowledged = self.machine('WAIT 0,HIGH,0\nACK\nWAIT 1,HIGH,0\nHALT')
        acknowledged.start(0)
        run(acknowledged, inputs=0)
        self.assertEqual(acknowledged.cores[0].snapshot.pc, 2)
        self.assertEqual(acknowledged.cores[0].snapshot.timestamp, 5)

    def test_host_ack_before_capture_and_reload_retains_record(self):
        machine = self.machine('WAIT 0,HIGH,0\nWAIT 1,HIGH,0\nHALT')
        machine.start(0)
        for _ in range(3):
            machine.tick(0)
        machine.acknowledge(0)
        machine.tick(0)
        self.assertEqual(machine.cores[0].snapshot.pc, 1)
        record = machine.cores[0].snapshot
        machine.stop(0)
        machine.load(0, assemble('HALT'))
        self.assertEqual(machine.cores[0].snapshot, record)

    def test_fault_pc_release_and_peer_continues(self):
        machine = Machine()
        machine.load(0, [encode(Opcode.PIN, 0, 1), 0xff000000])
        machine.load(1, assemble('PIN 1,HIGH\nSLEEP 20\nHALT'))
        machine.configure_pins(0, 1)
        machine.configure_pins(1, 2)
        machine.start(0)
        machine.start(1)
        for _ in range(4):
            frame = machine.tick()
        record = machine.cores[0].snapshot
        self.assertEqual((record.source, record.cause, record.pc, record.timestamp), (0, 'ILLEGAL_ENCODING', 1, 3))
        self.assertEqual(frame.oe, 2)
        self.assertTrue(machine.cores[1].running)

    def test_address_faults_are_bounded(self):
        machine = Machine()
        machine.load(0, [encode(Opcode.JMP, imm=2), encode(Opcode.HALT)])
        machine.start(0)
        run(machine)
        self.assertEqual(machine.cores[0].snapshot.cause, 'PC_RANGE')
        self.assertEqual(machine.cores[0].snapshot.pc, 0)
        falloff = self.machine('NOP', program_words=1)
        falloff.start(0)
        run(falloff)
        self.assertEqual((falloff.cores[0].snapshot.cause, falloff.cores[0].snapshot.timestamp), ('PC_RANGE', 2))
        bad_data = self.machine('LDI R1,8\nLD R0,R1\nHALT', data_words=8)
        bad_data.start(0)
        run(bad_data)
        self.assertEqual(bad_data.cores[0].snapshot.cause, 'DATA_RANGE')

    def test_raw_reserved_fields_fault_at_execute(self):
        malformed = [0x00000001, 0x02800000, 0x03080000, 0x0c000010,
                     0x16020000, 0x1b030000, 0x1c800000, 0x13100000, 0x10010000]
        for word in malformed:
            with self.subTest(word=hex(word)):
                machine = Machine()
                machine.load(0, [encode(Opcode.PIN, 0, 1), word])
                machine.configure_pins(0, 1)
                machine.start(0)
                run(machine)
                record = machine.cores[0].snapshot
                self.assertEqual((record.cause, record.pc, record.timestamp), ('ILLEGAL_ENCODING', 1, 3))
                self.assertEqual(machine.cores[0].oe, 0)

    def test_second_core_model_error_rolls_back_first_core_store_and_pin(self):
        for third in ('ST R0,R1', 'PIN 0,HIGH'):
            machine = self.machine(f'LDI R0,0xbeef\nLDI R1,0\n{third}\nHALT')
            machine.configure_pins(0, 1)
            machine.load(1, assemble('NOP\nNOP\nLD R0,R1\nHALT'))
            machine.start(0)
            machine.start(1)
            for _ in range(5):
                machine.tick()
            before = deepcopy(machine.__dict__)
            with self.assertRaises(ModelError):
                machine.tick()
            self.assertEqual(machine.__dict__, before)

    def test_encoder_rejects_noninteger_opcodes(self):
        for value in (True, 1.0, '1'):
            with self.assertRaises(ValueError):
                encode(value)

    def test_open_drain_atomic_release_and_illegal_drive(self):
        machine = self.machine('PIN 0,LOW\nPIN 0,Z\nPIN 0,HIGH\nHALT')
        machine.configure_pins(0, 1, 1)
        machine.start(0)
        frames = run(machine)
        self.assertEqual((frames[1].output, frames[1].oe), (0, 1))
        self.assertEqual(frames[3].oe, 0)
        self.assertTrue(all(f.output & f.oe & 1 == 0 for f in frames))
        self.assertEqual(machine.cores[0].snapshot.cause, 'OPEN_DRAIN_HIGH')
        for source, cause in [('PIN 1,HIGH\nHALT', 'PIN_OWNERSHIP'),
                              ('LDI R0,2\nDIR R0\nHALT', 'PIN_OWNERSHIP'),
                              ('LDI R0,1\nOUT R0\nDIR R0\nHALT', 'OPEN_DRAIN_HIGH'),
                              ('PIN 0,LOW\nLDI R0,1\nOUT R0\nHALT', 'OPEN_DRAIN_HIGH')]:
            candidate = self.machine(source)
            candidate.configure_pins(0, 1, 1)
            candidate.start(0)
            run(candidate)
            self.assertEqual(candidate.cores[0].snapshot.cause, cause)

    def test_input_zero_extension_and_direction_low_byte(self):
        machine = self.machine('IN R0\nLDI R1,0xff01\nDIR R1\nOUT R0\nSLEEP 0\nHALT')
        machine.configure_pins(0, 1)
        machine.start(0)
        frames = run(machine, inputs=0x81)
        self.assertEqual(machine.cores[0].regs[0], 0x81)
        self.assertEqual(frames[7].oe, 1)
        self.assertEqual(frames[7].output, 1)

    def test_invalid_host_operations_do_not_mutate_state(self):
        machine = self.machine('WAIT 0,HIGH,20\nHALT')
        machine.configure_pins(0, 1)
        with self.assertRaises(ValueError):
            machine.configure_pins(1, 1)
        machine.start(0)
        machine.tick(0)
        machine.tick(0)
        for action in [lambda: machine.load(0, [0]), lambda: machine.start(0),
                       lambda: machine.configure_pins(0, 2), lambda: machine.write_data(0, 0, 1),
                       lambda: machine.tick(256), lambda: machine.acknowledge(-1)]:
            before = deepcopy(machine.__dict__)
            with self.assertRaises(ValueError):
                action()
            self.assertEqual(machine.__dict__, before)

    def test_stop_restart_and_reset_invalidate_programs(self):
        machine = self.machine('LDI R0,7\nPIN 0,HIGH\nSLEEP 20\nHALT')
        machine.configure_pins(0, 1)
        machine.write_data(0, 2, 99)
        machine.start(0)
        for _ in range(6):
            machine.tick()
        machine.stop(0)
        self.assertEqual(machine.cores[0].oe, 0)
        self.assertEqual(machine.cores[0].regs[0], 7)
        machine.start(0, entry=3)
        run(machine)
        self.assertEqual(machine.cores[0].data[2], 99)
        machine.reset()
        self.assertEqual(machine.cycle, 0)
        self.assertTrue(all(v is None for v in machine.cores[0].data))
        self.assertEqual(machine.cores[0].owner_mask, 0)
        with self.assertRaises(ValueError):
            machine.start(0)
        machine.load(0, assemble('HALT'))
        machine.start(0)
        run(machine)

    def test_shared_frozen_input_and_same_edge_outputs(self):
        machine = Machine()
        machine.load(0, assemble('PIN 0,HIGH\nSLEEP 2\nHALT'))
        machine.load(1, assemble('IN R0\nSLEEP 2\nHALT'))
        machine.configure_pins(0, 1)
        machine.start(0)
        machine.start(1)
        machine.tick(0)
        frame = machine.tick(0)
        self.assertEqual(frame.output, 1)
        self.assertEqual(machine.cores[1].regs[0], 0)


if __name__ == '__main__':
    unittest.main()
