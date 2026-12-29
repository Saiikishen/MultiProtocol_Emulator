"""Generate clock-by-clock CPU expectations from the existing Python oracle.

The small controller below models only direct bring-up transactions. Instruction
execution is delegated to emulator.model.Machine, independently of the RTL.
"""
import argparse
import hashlib
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator.assembler import assemble
from emulator.host import CAUSE_CODES, PHASE_CODES, WAIT_CODES
from emulator.i2c import controller_source as i2c_source
from emulator.i2c_target import I2CTarget
from emulator.isa import Opcode, decode, encode
from emulator.model import Machine
from emulator.spi import controller_source
from emulator.spi_target import SpiTarget
from emulator.uart import rx_source, tx_source
from tools.bit_count_fixture import PEER_BYTES


def pack(fields):
    value = 0
    shift = 0
    for item, width in fields:
        if not 0 <= int(item) < 1 << width:
            raise ValueError(f'{item} does not fit {width} bits')
        value |= int(item) << shift
        shift += width
    return value


class Vectors:
    def __init__(self, output):
        self.output = Path(output)
        self.output.mkdir(parents=True, exist_ok=True)
        self.file = (self.output / 'vectors.hex').open('w', encoding='ascii', newline='\n')
        self.cases = []
        self.total = 0
        self.opcodes = set()
        self.faults = set()
        self.previous_line = None
        self.machine = None

    def begin_case(self, name):
        if self.previous_line is not None:
            self.end_case()
        self.name = name
        self.case_ticks = 0
        self.machine = Machine()
        self.time = 0
        self.upload = [False, False]
        self.program_memory = [[None] * 256 for _ in range(2)]
        self.row(reset=True)

    def state(self, index):
        core = self.machine.cores[index]
        snapshot = core.snapshot
        if snapshot:
            self.faults.add(snapshot.cause)
        return pack([(pack([(r, 16) for r in core.regs]), 128),
                     (core.pc, 17), (PHASE_CODES[core.phase], 3),
                     (core.running, 1), (core.program_valid, 1), (self.upload[index], 1),
                     (len(core.program), 9), (core.out, 8), (core.oe, 8),
                     (core.owner_mask, 8), (core.open_drain_mask, 8),
                     (WAIT_CODES[core.wait_result], 2), (snapshot is not None, 1),
                     (CAUSE_CODES[snapshot.cause] if snapshot else 0, 4),
                     (snapshot.pc if snapshot else 0, 17),
                     (snapshot.timestamp if snapshot else 0, 32),
                     (snapshot.pins if snapshot else 0, 8)])

    def row(self, *, reset=False, control=None, host=None, pins=255, expected_retained_read=None):
        """One real clock edge, including setup/control cycles and peer execution."""
        machine = self.machine
        machine.cycle = self.time
        ca = ce = ha = he = hr = 0
        deferred = None
        if reset:
            machine.reset()
            self.upload = [False, False]
        elif control is not None and host is not None:
            ce = he = 1
        else:
            if control is not None:
                op, target, value = control
                legal_target = target in (0, 1)
                core = machine.cores[target] if legal_target else None
                valid = False
                if op == 6:
                    entries = [value & 65535, value >> 16]
                    valid = target == 3 and all(not c.running and c.program_valid and entries[i] < len(c.program)
                                                 for i, c in enumerate(machine.cores))
                    if valid:
                        deferred = lambda: [machine.start(i, entry) for i, entry in enumerate(entries)]
                elif op == 7:
                    valid = target == 3 and value == 0 and not any(c.running for c in machine.cores)
                    if valid:
                        deferred = machine.clear_mailboxes
                elif legal_target:
                    if op == 0:
                        valid = not core.running and value == 0
                        if valid:
                            def begin():
                                machine.stop(target)
                                machine.cores[target].program = ()
                                machine.cores[target].program_valid = False
                                self.upload[target] = True
                            deferred = begin
                    elif op == 1:
                        valid = not core.running and self.upload[target] and 1 <= value <= 256
                        if valid:
                            image = self.program_memory[target][:value]
                            if any(word is None for word in image):
                                raise ValueError('test tried to execute an incomplete trusted COMMIT')
                            def commit():
                                machine.load(target, image)
                                self.upload[target] = False
                            deferred = commit
                    elif op == 2:
                        owner, od = value & 255, (value >> 8) & 255
                        valid = (not core.running and value >> 16 == 0 and not od & ~owner
                                 and not owner & machine.cores[1 - target].owner_mask)
                        if valid:
                            deferred = lambda: machine.configure_pins(target, owner, od)
                    elif op == 3:
                        valid = not core.running and core.program_valid and value < len(core.program)
                        if valid:
                            deferred = lambda: machine.start(target, value)
                    elif op == 4:
                        valid = value == 0
                        if valid:
                            machine.stop(target)  # Suppress a store or LOAD commit on this edge.
                    elif op == 5:
                        valid = value == 0
                        if valid:
                            machine.acknowledge(target)  # A new capture on this edge wins.
                ca, ce = int(valid), int(not valid)
            if host is not None:
                target, write, space, address, value = host
                valid = (target in (0, 1) and address < 256 and not machine.cores[target].running
                         and (not write or space or self.upload[target]))
                ha, he = int(valid), int(not valid)
                if valid:
                    if write:
                        if space:
                            machine.write_data(target, address, value & 65535)
                        else:
                            self.program_memory[target][address] = value
                    elif space:
                        hr = machine.cores[target].data[address]
                    else:
                        hr = self.program_memory[target][address]
                    if hr is None and expected_retained_read is not None and not write and space:
                        # Reset forgets data in the software oracle but does not
                        # erase physical SRAM. A directed reset/STOP fixture may
                        # explicitly check a previously initialized physical word.
                        hr = expected_retained_read
                    if hr is None:
                        raise ValueError('Day 5 trace read uninitialized memory; covered separately by Day 4')
        if not reset:
            for core in machine.cores:
                if core.running and core.phase == 'EXEC':
                    try:
                        self.opcodes.add(int(decode(core._word).op))
                    except ValueError:
                        pass
            machine.tick(pins)
            if deferred:
                deferred()
        output = 0
        enables = 0
        for core in machine.cores:
            output |= core.out & core.oe
            enables |= core.oe
        op, target, value = control if control is not None else (0, 0, 0)
        htarget, write, space, address, hvalue = host if host is not None else (0, 0, 0, 0, 0)
        stimulus = pack([(not reset, 1), (control is not None, 1), (op, 3), (target, 2), (value, 32),
                         (host is not None, 1), (htarget, 2), (write, 1), (space, 1), (address, 16),
                         (hvalue, 32), (pins, 8), (self.time & 0xffffffff, 32)])
        # The high byte holds both historical count pairs. Each nibble uses
        # sender order regardless of which core captured the failure.
        counts = [core.snapshot.mailbox_counts if core.snapshot else (0, 0)
                  for core in machine.cores]
        other = pack([(ca, 1), (ce, 1), (ha, 1), (he, 1), (hr, 32), (output, 8), (enables, 8),
                      (len(machine.mailboxes[0]), 2), (len(machine.mailboxes[1]), 2),
                      (counts[0][0], 2), (counts[0][1], 2), (counts[1][0], 2), (counts[1][1], 2)])
        record = stimulus | (self.state(0) << 160) | (self.state(1) << 416) | (other << 672)
        record |= len(self.cases) << 736
        if self.previous_line is not None:
            self.file.write(f'{self.previous_line:0192x}\n')
        self.previous_line = record
        self.time += 1
        self.case_ticks += 1
        self.total += 1

    def command(self, op, target=0, value=0, **kwargs):
        self.row(control=(op, target, value), **kwargs)

    def memory(self, target, write, space, address, value=0, **kwargs):
        self.row(host=(target, write, space, address, value), **kwargs)

    def load(self, target, words, owner=0, od=0, data=None):
        if isinstance(words, str):
            words = assemble(words)
        self.command(0, target)
        for address, word in enumerate(words):
            self.memory(target, 1, 0, address, word)
        self.command(1, target, len(words))
        self.command(2, target, owner | od << 8)
        for address, value in (data or {}).items():
            self.memory(target, 1, 1, address, value)

    def until_halt(self, pins=255, limit=2000):
        for _ in range(limit):
            if not any(core.running for core in self.machine.cores):
                return
            self.row(pins=pins(self) if callable(pins) else pins)
        raise RuntimeError(f'{self.name} exceeded {limit} model ticks')

    def end_case(self):
        if self.previous_line is None:
            return
        self.file.write(f'{self.previous_line | (1 << 752):0192x}\n')
        self.previous_line = None
        self.cases.append({'name': self.name, 'ticks': self.case_ticks})

    def finish(self):
        self.end_case()
        self.file.close()
        lines = ['function [8*100-1:0] case_name;', 'input integer id;', 'begin', 'case (id)']
        lines += [f'{i}: case_name = "{case["name"]}";' for i, case in enumerate(self.cases)]
        lines += ['default: case_name = "unknown_case";', 'endcase', 'end', 'endfunction']
        (self.output / 'case_names.vh').write_text('\n'.join(lines) + '\n', encoding='ascii', newline='\n')
        paths = [ROOT / 'tools/generate_core_vectors.py', ROOT / 'emulator/model.py', ROOT / 'emulator/isa.py',
                 ROOT / 'emulator/assembler.py', ROOT / 'emulator/host.py', ROOT / 'emulator/uart.py',
                 ROOT / 'emulator/spi.py', ROOT / 'emulator/spi_target.py',
                 ROOT / 'emulator/i2c.py', ROOT / 'emulator/i2c_target.py',
                 *sorted(ROOT.glob('firmware/examples/*.asm')), *sorted(ROOT.glob('firmware/uart/*.asm.in')),
                 *sorted(ROOT.glob('firmware/spi/*.asm.in')), *sorted(ROOT.glob('firmware/i2c/*.asm.in'))]
        return {'scope': 'Direct synchronous control and SRAM-backed CPU differential test; no host SPI/CDC or physical timing',
                'cases': self.cases, 'total_ticks': self.total, 'executed_opcodes': sorted(self.opcodes),
                'observed_faults': sorted(self.faults), 'seed': '0x5a17',
                'source_files_sha256': {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
                'vector_files_sha256': {name: hashlib.sha256((self.output / name).read_bytes()).hexdigest()
                                        for name in ('vectors.hex', 'case_names.vh')},
                'limits': ['Trusted COMMIT assumes complete image validation by the caller; no CRC loader is claimed.',
                           'Inputs are synchronized samples; timestamps are provided externally by the harness.',
                           'Uninitialized-memory values are excluded from this oracle and tested in the Day 4 four-state suite.']}


def mailbox_cases(v):
    """Exercise both directions with independent checks of the boundary cycles."""
    def expect(condition, message):
        if not condition:
            raise RuntimeError(f'{v.name}: {message}')

    def fill(sender, count):
        v.load(sender, 'LDI R0,0x1234\nSEND R0,0\n' +
               ('LDI R0,0x5678\nSEND R0,0\n' if count == 2 else '') + 'HALT')
        v.command(3, sender)
        v.until_halt()

    for tx in (0, 1):
        rx = 1 - tx
        for count in (0, 1, 2):
            for timeout in (0, 1):
                v.begin_case(f'mailbox_pair_tx{tx}_count{count}_timeout{timeout}')
                if count:
                    fill(tx, count)
                v.load(tx, f'LDI R7,0xaaaa\nSEND R7,{timeout}\nHALT')
                v.load(rx, f'LDI R6,0xbbbb\nRECV R6,{timeout}\nHALT')
                v.command(6, 3)
                v.until_halt()
                # Empty cannot bypass a push. Full cannot reuse a popped slot
                # until the next edge. At one item the old head is returned.
                word, expected = {
                    (0, 0): (0xbbbb, [0xaaaa]),
                    (0, 1): (0xaaaa, []),
                    (1, 0): (0x1234, [0xaaaa]),
                    (1, 1): (0x1234, [0xaaaa]),
                    (2, 0): (0x1234, [0x5678]),
                    (2, 1): (0x1234, [0x5678, 0xaaaa]),
                }[count, timeout]
                expect(v.machine.cores[rx].regs[6] == word, 'wrong received word')
                expect(list(v.machine.mailboxes[tx]) == expected, 'wrong queue order')
                if timeout == 0 and count in (0, 2):
                    # At empty the receiver fails alongside a push. At full
                    # the sender fails alongside a pop. Both see the old count.
                    record = v.machine.cores[rx if count == 0 else tx].snapshot
                    before = (count, 0) if tx == 0 else (0, count)
                    expect(record is not None and record.mailbox_counts == before,
                           'same-edge transfer leaked into the failure record')
                if expected:
                    v.load(rx, 'RECV R0,0\n' * len(expected) + 'HALT')
                    v.command(3, rx)
                    v.until_halt()

        # A write at C+2 is visible at C+3. Vary the deadline on either side
        # and check that an immediately following taken branch retires at R+2.
        for timeout in (0, 2, 3, 4, 65535):
            v.begin_case(f'mailbox_deadline_rx{rx}_{timeout}')
            if timeout != 65535:
                v.load(tx, 'LDI R7,0x2468\nSEND R7,0\nHALT')
            success = timeout in (3, 4)
            branch = 'JEV' if success else 'JTO'
            v.load(rx, f'RECV R5,{timeout}\n{branch} done\nLDI R5,0xbad\ndone: HALT')
            v.time = 0xfffffffd
            if timeout == 65535:
                v.command(3, rx)
            else:
                v.command(6, 3)
            start = v.time + 1
            resolution = start + (3 if success else timeout)
            core = v.machine.cores[rx]
            while v.time < resolution:
                v.row()
                expect(core.wait_result is None, 'wait resolved too early')
            v.row()
            expect(core.wait_result == ('EVENT' if success else 'TIMEOUT'), 'wrong result or tick')
            if success:
                expect(core.regs[5] == 0x2468 and core.snapshot is None, 'failed transfer')
            else:
                expect(core.snapshot.cause == 'MAILBOX_EMPTY' and
                       core.snapshot.timestamp == resolution & 0xffffffff, 'bad timeout record')
            v.row()
            v.row()
            expect(core.pc == 3 and core.phase == 'FETCH', 'recovery branch latency')
            v.until_halt()

    for action in ('stop_send', 'stop_recv', 'reset', 'reject_clear', 'collision'):
        v.begin_case('mailbox_edge_' + action)
        v.load(0, 'SEND R1,0\nHALT')
        v.load(1, 'RECV R7,5\nHALT')
        v.command(6, 3)
        v.row()
        if action == 'stop_send':
            v.command(4, 0)  # Cancel the write at EXEC.
        elif action == 'stop_recv':
            v.row()          # Word is now available to the waiting peer.
            v.command(4, 1)  # Cancel the pop at its first possible edge.
        elif action == 'reset':
            v.row()
            v.row(reset=True)
        elif action == 'reject_clear':
            v.command(7, 3)
        else:
            v.row(control=(7, 3, 0), host=(0, 0, 1, 0, 0))
        v.until_halt()

    v.begin_case('mailbox_clear_and_independent_records')
    for tx in (0, 1):
        fill(tx, 2)
    for target, value in [(0, 0), (2, 0), (3, 1)]:
        v.command(7, target, value)
    for tx in (0, 1):
        v.load(tx, 'SEND R0,0\nSEND R1,1\nHALT')
    v.command(6, 3)
    for _ in range(4):
        v.row()
    v.command(5, 1)  # ACK collides with the second full timeout.
    v.until_halt()
    v.command(7, 3)
    expect(not any(v.machine.mailboxes), 'global clear failed')
    expect(all(c.snapshot.cause == 'MAILBOX_FULL' for c in v.machine.cores),
           'clear changed the fault records')

    v.begin_case('mailbox_snapshot_ack_wrap')
    fill(0, 2)
    fill(1, 1)
    v.load(0, 'SEND R0,0\nWAIT 1,HIGH,0\nWAIT 2,HIGH,0\nACK\nPIN 3,HIGH')
    v.load(1, 'WAIT 0,HIGH,0\nRECV R0,0\nSEND R1,0\nHALT')
    first, peer = v.machine.cores
    v.time = 0xfffffffa
    v.command(6, 3)
    v.row()
    v.row(pins=0x80)
    original = (first.snapshot, peer.snapshot)
    expect(all(original) and tuple(s.cause for s in original) == ('MAILBOX_FULL', 'WAIT_TIMEOUT') and
           all(s.timestamp == 0xfffffffc and s.mailbox_counts == (2, 1) for s in original),
           'simultaneous failures did not capture the same queue state')
    v.row()
    v.row(pins=0x90)  # Another timeout while the peer drains one word.
    expect((first.snapshot, peer.snapshot) == original and v.machine.mailbox_counts == (1, 1),
           'first record overwritten')
    v.row()
    v.command(5, 0, pins=0xa0)  # ACK and timeout at tick zero, alongside a peer push.
    expect(first.snapshot is not None and first.snapshot.timestamp == 0 and first.snapshot.pc == 2 and
           first.snapshot.mailbox_counts == (1, 1) and peer.snapshot == original[1] and
           v.machine.mailbox_counts == (1, 2), 'capture lost to ACK or peer push')
    v.row()
    v.row()  # Firmware ACK on core 0 and HALT on core 1.
    expect(first.snapshot is None and peer.snapshot == original[1], 'firmware ACK crossed cores')
    v.until_halt()
    fatal = first.snapshot
    expect(fatal is not None and fatal.cause == 'PIN_OWNERSHIP' and fatal.mailbox_counts == (1, 2),
           'fatal fault missed the changed counts')
    v.command(7, 3)
    expect(not any(v.machine.mailboxes) and (first.snapshot, peer.snapshot) == (fatal, original[1]),
           'clearing live queues changed a saved record')
    v.command(5, 1)
    expect(first.snapshot == fatal and peer.snapshot is None, 'host ACK crossed cores')
    v.row(reset=True)

    v.begin_case('mailbox_sensor_request_reply')
    for lane, role in enumerate(('worker', 'client')):
        source = (ROOT / 'firmware/examples' / f'mailbox_{role}.asm').read_text(encoding='utf-8')
        v.load(lane, source, owner=(1, 128)[lane], od=(0, 128)[lane])
    v.command(6, 3)
    for _ in range(32):
        v.row(pins=0x5a)
    v.command(4, 1)
    v.memory(1, 0, 1, 0)
    v.memory(1, 0, 1, 1)
    expect(v.machine.cores[1].data[:2] == [0x5a, 0xbeb5], 'wrong SRAM round trip')
    expect(list(v.machine.mailboxes[0]) == [0xd00e], 'missing completion token')
    v.command(4, 0)
    v.command(7, 3)

    rng = random.Random(0x5a17)
    for index in range(12):
        v.begin_case(f'mailbox_seeded_duplex_{index:02d}')
        for lane in (0, 1):
            words = [encode(Opcode.LDI, a=i, imm=rng.randrange(65536)) for i in range(8)]
            for _ in range(96):
                op = rng.choice([Opcode.SEND, Opcode.RECV, Opcode.SEND, Opcode.RECV,
                                 Opcode.SLEEP, Opcode.ACK, Opcode.ADDI])
                a = rng.randrange(8) if op not in (Opcode.ACK, Opcode.SLEEP) else 0
                words.append(encode(op, a=a, imm=rng.randrange(6) if op != Opcode.ACK else 0))
            v.load(lane, words + [encode(Opcode.HALT)])
        v.command(6, 3)
        v.until_halt()


def uart_duplex_cases(v):
    """Check the firmware against independent bit cells, then compare RTL on every edge."""
    ticks = 174  # 20 MHz / 115200, rounded to the nearest tick independently of the firmware.
    outgoing = (0x55, 0x80, 0x00, 0xff)
    incoming = (0xc3, 0x29, 0x40, 0xaa)

    def cells(value, mode):
        bits = [(value >> n) & 1 for n in range(8)]
        if mode == '8E1':
            bits.append(sum(bits) % 2)
        return [0, *bits, 1] + ([1] if mode == '8N2' else [])

    for mode in ('8N1', '8E1', '8N2'):
        v.begin_case(f'uart_duplex_{mode}_115200_fault_recovery')
        v.load(0, tx_source(mode, 115200), owner=1,
               data={0: len(outgoing), **dict(enumerate(outgoing, 1))})
        expected = dict(enumerate(incoming, 1))
        expected[2] |= 0x100 if mode == '8E1' else 0x200
        expected.update({254: 1, 255: len(incoming)})
        v.load(1, rx_source(mode, 115200),
               data={0: len(incoming), **dict.fromkeys(expected, 0xdead)})

        # Input samples are synchronized here. A quarter-bit false start offsets
        # RX from TX. Corrupt only parity or the last stop in the second frame.
        rx = [1] * ticks + [0] * (ticks // 4) + [1] * ticks
        for index, value in enumerate(incoming):
            frame = cells(value, mode)
            if index == 1:
                frame[-2 if mode == '8E1' else -1] ^= 1
                frame.append(1)  # One recovery bit before the next clean start.
            for level in frame:
                rx.extend([level] * ticks)

        tx = [1]  # The first PIN instruction holds mark for exactly one bit.
        for value in outgoing:
            tx.extend(cells(value, mode))
        v.command(6, 3)
        sender, receiver = v.machine.cores
        for tick, level in enumerate(rx):
            v.row(pins=0xfd | (level << 1))
            # Tick zero is FETCH. HALT releases the driver after the last stop.
            active = 1 <= tick <= len(tx) * ticks
            if (sender.oe != int(active) or receiver.oe or
                    (active and (sender.out & 1) != tx[(tick - 1) // ticks])):
                raise RuntimeError(f'{v.name}: wrong TX waveform or ownership at tick {tick}')
        v.until_halt(limit=ticks)
        if sender.snapshot or receiver.snapshot:
            raise RuntimeError(f'{v.name}: unexpected core fault during UART traffic')
        for address, value in expected.items():
            if receiver.data[address] != value:
                raise RuntimeError(f'{v.name}: expected data[{address}] = {value:#06x}, '
                                   f'got {receiver.data[address]!r}')
            v.memory(1, 0, 1, address)


def load_bit_counter(v, program, message=PEER_BYTES):
    # Initialize the result to an impossible count so a missing store is visible.
    v.load(1, program, data={0: len(message), 255: 0xdead, **dict(enumerate(message, 1))})


def check_bit_counter(v, message=PEER_BYTES):
    peer = v.machine.cores[1]
    expected = sum(byte.bit_count() for byte in message)
    if peer.running or peer.snapshot or peer.regs[0] != expected or peer.data[255] != expected:
        raise RuntimeError(f'{v.name}: expected {expected} set bits, '
                           f'got R0={peer.regs[0]}, data[255]={peer.data[255]}, fault={peer.snapshot}')
    v.memory(1, 0, 1, 255)


def spi_controller_cases(v, bit_counter):
    """Exercise GPIO SPI in each mode while the peer counts set bits."""
    half, setup, hold = 50, 63, 57
    for mode in range(4):
        v.begin_case(f'spi_mode_{mode}_duplex_with_bit_count_peer')
        outgoing = bytes([0x80, 0x01, 0x00, 0xff, 0x96 ^ mode])
        reply = bytes([0x01, 0x80, 0xff, 0x00, 0x69 ^ mode])
        target = SpiTarget(mode, reply, half, setup, hold)
        v.load(0, controller_source(mode, half, setup, hold), owner=0x0b,
               data={0: len(outgoing), 255: 0xdead, **dict(enumerate(outgoing, 1))})
        load_bit_counter(v, bit_counter)
        v.command(6, 3)
        controller, peer = v.machine.cores
        for tick in range(16 * len(outgoing) * half + setup + hold + 2 * half + 128):
            # The target responds only to observed edges. Vary unrelated lanes
            # so a receiver that forgets to isolate MISO cannot pass by accident.
            driven = (controller.out & controller.oe) | (0x08 & ~controller.oe)
            v.row(pins=((tick & 15) << 4) | driven | (target.miso << 2))
            target.observe(tick, controller.out & controller.oe, controller.oe)
            if not controller.running and not peer.running:
                break
        else:
            raise RuntimeError(f'{v.name}: transfer did not terminate')
        if target.finish() != outgoing:
            raise RuntimeError(f'{v.name}: unexpected MOSI bytes')
        if controller.snapshot:
            raise RuntimeError(f'{v.name}: unexpected SPI controller fault')
        for address, value in {255: len(reply), **dict(enumerate(reply, 1))}.items():
            if controller.data[address] != value:
                raise RuntimeError(f'{v.name}: expected data[{address}] = {value:#06x}, '
                                   f'got {controller.data[address]!r}')
            v.memory(0, 0, 1, address)
        check_bit_counter(v)


def i2c_controller_cases(v):
    """Resolve SCL/SDA against an independent target and replay the synchronized inputs."""
    timeout = 256
    image = assemble(i2c_source(timeout=timeout))

    def transfer(name, tx, reply, addresses, *, target_address=0x50, status=0, acked=None,
                 nack_data=None, stretch_at=None, stretch_ticks=0):
        v.begin_case(f'i2c_{name}')
        target = I2CTarget(target_address, reply, nack_data=nack_data,
                           stretch_at=stretch_at, stretch_ticks=stretch_ticks)
        if acked is None:
            acked = len(tx)
        expected = {253: acked, 254: len(reply), 255: status, **dict(enumerate(reply, 128))}
        v.load(0, image, owner=3, od=3,
               data={0: 0x50, 1: len(tx), 2: len(reply), **dict(enumerate(tx, 3)),
                     **dict.fromkeys(expected, 0xdead)})
        v.command(3)
        controller = v.machine.cores[0]
        lines = meta = sync = 3
        release = None
        for tick in range(12000):
            # Sample the previous bus value through two flops, as in the wrapper.
            was_low = controller.oe & 1
            v.row(pins=0xfc | sync)
            sync, meta = meta, lines
            lines = target.step(tick, controller.out, controller.oe)
            if was_low and not (controller.oe & 1):
                release = v.time - 1
            if not controller.running:
                break
        else:
            raise RuntimeError(f'{v.name}: controller did not halt')
        if controller.oe or target.addresses != addresses or len(target.starts) != len(addresses):
            raise RuntimeError(f'{v.name}: wrong address sequence, START count or driver release')
        # The rejected byte went over the wire but must not increment the ACK count.
        attempted = acked + 1 if status == 2 else acked
        if target.writes != tx[:attempted]:
            raise RuntimeError(f'{v.name}: unexpected write payload {target.writes.hex()}')
        if target.read_acks != [i + 1 < len(reply) for i in range(len(reply))]:
            raise RuntimeError(f'{v.name}: incorrect controller read ACK/NACK sequence')
        record = controller.snapshot
        if status == 3:
            if (target.stops or release is None or not record or record.cause != 'WAIT_TIMEOUT'
                    or record.pins & 1 or record.timestamp != release + 2 + timeout
                    or controller.program[record.pc] != encode(Opcode.WAIT, a=0, b=1, imm=timeout)):
                raise RuntimeError(f'{v.name}: expected bounded SCL timeout with diagnostic and no STOP')
        elif record or len(target.stops) != 1 or lines != 3:
            raise RuntimeError(f'{v.name}: expected one STOP, released bus and no core fault')
        elif stretch_at is not None:
            low = target.rising_ticks[stretch_at] - target.falling_ticks[stretch_at]
            if low != 100 + stretch_ticks:
                raise RuntimeError(f'{v.name}: unexpected stretched low interval {low}')
        for address, value in expected.items():
            if controller.data[address] != value:
                raise RuntimeError(f'{v.name}: expected data[{address}] = {value:#06x}, '
                                   f'got {controller.data[address]!r}')
            v.memory(0, 0, 1, address)

    transfer('write', b'\x00\xff', b'', [0xa0])
    transfer('read', b'', b'\x80\x01', [0xa1])
    transfer('repeated_start', b'\x23', b'\xa5\x5a', [0xa0, 0xa1])
    transfer('address_nack', b'\x23', b'', [0xa0], target_address=0x51, status=1, acked=0)
    transfer('data_nack', b'\x12\x34\x56', b'', [0xa0], nack_data=1, status=2, acked=1)
    # WAIT arms two ticks after SCL release. With two synchronizer stages the
    # first high sample arrives three ticks after release plus the stretch.
    for name, extra in [('before', -1), ('at', 0), ('after', 1)]:
        late = extra > 0
        transfer(f'stretch_{name}_deadline', b'\x27', b'', [0xa0], stretch_at=11,
                 stretch_ticks=timeout - 1 + extra, status=3 if late else 0, acked=0 if late else 1)
    transfer('scl_held_low', b'\x55\x00', b'', [0xa0], stretch_at=18,
             stretch_ticks=100000, status=3, acked=1)


def generate(output_dir):
    v = Vectors(output_dir)
    # Arithmetic, logical operations, all register fields, memory read/write,
    # input extension, output masking and conditional branches in one fixture.
    v.begin_case('arithmetic_memory_gpio_branches')
    v.load(0, '''LDI R0,0xffff
LDI R1,2
ADD R0,R1
MOV R2,R0
SUB R2,R1
ADDI R2,2
LDI R3,0x1234
AND R3,R2
OR R3,R1
XOR R3,R2
ANDI R3,0xff
XORI R3,0x8000
SHL R3,1
SHR R3,1
LDI R4,255
ST R3,R4
LD R5,R4
IN R6
LDI R7,0xff
OUT R6
DIR R7
PIN 7,Z
JZ R0,bad
JNZ R0,nonzero
bad: LDI R0,0xbad
nonzero: BLTU R5,R1,bad
BLTU R0,R1,less
JMP bad
less: NOP
HALT''', owner=255)
    v.command(3)
    v.until_halt(pins=0xa5)
    v.memory(0, 0, 1, 255)
    untaken = [[encode(Opcode.JEV, imm=99), encode(Opcode.JTO, imm=99), encode(Opcode.HALT)],
               [encode(Opcode.LDI, imm=1), encode(Opcode.JZ, imm=99), encode(Opcode.HALT)],
               [encode(Opcode.LDI, imm=0), encode(Opcode.JNZ, imm=99), encode(Opcode.HALT)],
               [encode(Opcode.LDI, imm=1), encode(Opcode.BLTU, imm=99), encode(Opcode.HALT)]]
    for i, source in enumerate(untaken):
        v.begin_case(f'untaken_invalid_target_{i}')
        v.load(0, source)
        v.command(3)
        v.until_halt()
    for op in (Opcode.JMP, Opcode.JZ, Opcode.JNZ, Opcode.BLTU):
        words = [encode(Opcode.LDI, a=1, imm=1), encode(op, a=0 if op != Opcode.JNZ else 1,
                  b=1 if op == Opcode.BLTU else 0, imm=65535)]
        v.begin_case(f'taken_invalid_target_{op.name.lower()}')
        v.load(0, words)
        v.command(3)
        v.until_halt()
    v.begin_case('fallthrough_pc_256_does_not_wrap')
    v.load(0, [encode(Opcode.NOP)] * 256)
    v.command(3, value=255)
    v.until_halt()
    # Every illegal field class plus an unknown opcode; none may mutate pins/RAM.
    malformed = [0xff000000, 0x00000001, 0x01100000, 0x02010000, 0x02800000,
                 0x03800000, 0x03080000, 0x03000001, 0x0c000010, 0x10000001,
                 0x10010000, 0x13800000, 0x14010000, 0x16800000, 0x16020000,
                 0x19010000, 0x1a000001, 0x1b030000, 0x1b000001, 0x1c080000,
                 0x0f000001, 0x1b800000, 0x1d800000, 0x1d010000, 0x1e800000, 0x1e010000]
    for i, word in enumerate(malformed):
        v.begin_case(f'illegal_encoding_{i:02d}')
        v.load(0, [word], owner=255, data={0: 0x4321})
        v.command(3)
        v.until_halt()
        v.memory(0, 0, 1, 0)
    for instruction in ('LD R0,R1', 'ST R0,R1'):
        for address in (256, 65535):
            v.begin_case(f'data_range_{instruction[:2].lower()}_{address}')
            v.load(0, f'LDI R1,{address}\n{instruction}', data={0: 0x2468, 255: 0x1357})
            v.command(3)
            v.until_halt()
            v.memory(0, 0, 1, 0)
            v.memory(0, 0, 1, 255)
    for name, source, owner, od in [
            ('unowned_pin', 'PIN 1,HIGH', 1, 0),
            ('unowned_dir', 'LDI R0,2\nDIR R0', 1, 0),
            ('open_drain_pin', 'PIN 0,HIGH', 1, 1),
            ('open_drain_out', 'PIN 0,LOW\nLDI R0,1\nOUT R0', 1, 1),
            ('open_drain_dir', 'LDI R0,1\nOUT R0\nDIR R0', 1, 1),
            ('open_drain_release', 'PIN 0,LOW\nPIN 0,Z\nHALT', 1, 1)]:
        v.begin_case(name)
        v.load(0, source, owner=owner, od=od)
        v.command(3)
        v.until_halt()
    wait_source = 'WAIT 0,HIGH,3\nJEV event\nJTO timeout\nevent: LDI R0,1\nHALT\ntimeout: LDI R0,2\nHALT'
    for event_delta in (-1, 0, 1, 2, 3, 4, None):
        v.begin_case(f'wait_deadline_event_{event_delta}')
        v.load(0, wait_source)
        v.command(3)
        armed = v.time + 1
        event = None if event_delta is None else armed + event_delta
        v.until_halt(pins=lambda s: int(event is not None and s.time >= event))
    for level in (0, 1):
        v.begin_case(f'wait_zero_level_{level}')
        v.load(0, 'WAIT 0,HIGH,0\nHALT')
        v.command(3)
        v.until_halt(pins=level)
    v.begin_case('maximum_wait_timestamp_wrap')
    v.load(0, 'WAIT 0,HIGH,65535\nHALT')
    v.time = 0xfffffff0
    v.command(3)
    v.until_halt(pins=0, limit=65540)
    for sleep in (0, 1, 14, 65535):
        v.begin_case(f'sleep_exact_{sleep}')
        v.load(0, f'PIN 0,HIGH\nSLEEP {sleep}\nPIN 0,LOW\nHALT', owner=1)
        v.command(3)
        v.until_halt(limit=sleep + 20)
    v.begin_case('first_failure_retained_then_instruction_ack')
    v.load(0, 'WAIT 0,HIGH,0\nWAIT 1,HIGH,0\nACK\nWAIT 2,HIGH,0\nHALT')
    v.command(3)
    v.until_halt(pins=0)
    # ACK and rejected control must leave an executing ST active; accepted STOP
    # must cancel it. Each check reads through the real stopped-core memory port.
    for action in ('stop', 'reset', 'ack', 'rejected', 'collision'):
        v.begin_case(f'control_on_store_{action}')
        v.load(0, 'LDI R0,0xbeef\nLDI R1,7\nST R0,R1\nHALT', data={7: 0x1234})
        v.command(3)
        while not (v.machine.cores[0].phase == 'EXEC' and v.machine.cores[0].pc == 2):
            v.row()
        if action == 'stop':
            v.command(4)
        elif action == 'reset':
            v.row(reset=True)
        elif action == 'ack':
            v.command(5)
        elif action == 'rejected':
            v.command(3)
        else:
            v.row(control=(4, 0, 0), host=(0, 1, 1, 7, 0xdead))
        v.until_halt()
        v.memory(0, 0, 1, 7, expected_retained_read=0x1234 if action == 'reset' else None)
    for phase, source, data in [('FETCH', 'LDI R0,5\nHALT', {}),
                                ('LOAD', 'LDI R1,7\nLD R0,R1\nHALT', {7: 0xabcd}),
                                ('WAIT', 'WAIT 0,HIGH,30\nHALT', {}),
                                ('SLEEP', 'SLEEP 30\nHALT', {})]:
        for action in ('stop', 'reset'):
            v.begin_case(f'{action}_during_{phase.lower()}')
            v.load(0, source, data=data)
            v.command(3)
            while v.machine.cores[0].phase != phase:
                v.row(pins=0)
            if action == 'stop':
                v.command(4, pins=0)
            else:
                v.row(reset=True, pins=0)
            v.row(pins=0)
    v.begin_case('ack_same_edge_capture_wins')
    v.load(0, 'WAIT 0,HIGH,0\nWAIT 1,HIGH,0\nHALT')
    v.command(3)
    while not (v.machine.cores[0].phase == 'EXEC' and v.machine.cores[0].pc == 1):
        v.row(pins=0)
    v.command(5, pins=0)
    v.until_halt(pins=0)
    v.begin_case('dual_first_records_and_independent_host_ack')
    v.load(0, 'WAIT 0,HIGH,0\nHALT')
    v.load(1, 'WAIT 1,HIGH,0\nHALT')
    v.command(6, 3)
    v.row(pins=0)
    v.row(pins=0)
    v.command(5, 0, pins=0)
    v.until_halt(pins=0)
    v.begin_case('stop_start_without_reload_retains_state_clears_wait')
    v.load(0, 'LDI R0,0x1234\nPIN 0,HIGH\nWAIT 1,HIGH,0\nSLEEP 10\nHALT',
           owner=1, data={9: 0x9876})
    v.command(3)
    while v.machine.cores[0].wait_result is None:
        v.row(pins=0)
    v.command(4, pins=0)
    v.memory(0, 0, 1, 9)
    v.command(3, value=3)
    v.until_halt(pins=0)
    v.begin_case('control_validation_and_atomic_dual_start')
    for control in [(3, 0, 0), (1, 0, 1), (6, 3, 0), (0, 2, 0), (7, 0, 0), (5, 0, 1)]:
        v.row(control=control)
    v.memory(0, 1, 0, 0, 0x01000000)  # Requires BEGIN.
    v.command(0)
    for length in (0, 257, 65536):
        v.command(1, value=length)
    v.load(0, 'PIN 0,HIGH\nHALT', owner=1)
    v.command(6, 3)
    v.load(1, 'PIN 1,HIGH\nHALT', owner=2)
    v.command(2, 1, 1)  # Overlap core 0.
    v.command(2, 1, 0x0804)  # OD is not a subset.
    v.command(2, 1, 0x10002)  # Reserved high bits.
    v.command(6, 3, 2 << 16)  # Second entry invalid, neither starts.
    v.command(6, 3)
    v.command(0, 0)  # Running target rejects; both still execute.
    v.memory(1, 1, 1, 0, 0x55)  # Running target rejects.
    v.until_halt()
    v.begin_case('reload_retains_data_latch_ownership_and_record')
    v.load(0, 'PIN 0,HIGH\nWAIT 1,HIGH,0\nHALT', owner=1, data={9: 0x9876})
    v.command(3)
    v.until_halt(pins=0)
    v.load(0, 'LDI R1,9\nLD R0,R1\nHALT', owner=1)
    v.command(3)
    v.until_halt()
    v.memory(0, 0, 1, 9)
    # Real firmware kernel fixtures, independently previously checked at model
    # level, now subjected to every-edge RTL/oracle comparison.
    uart = (ROOT / 'firmware/examples/uart_tx.asm').read_text(encoding='utf-8')
    for value in range(256):
        v.begin_case(f'uart_tx_byte_{value:02x}')
        v.load(0, uart.replace('LDI R0, 0x00A5', f'LDI R0, {value}'), owner=1)
        v.command(3)
        v.until_halt()
    i2c = (ROOT / 'firmware/examples/i2c_wait.asm').read_text(encoding='utf-8')
    for when in (18, 19, 20, None):
        v.begin_case(f'i2c_wait_event_{when}')
        v.load(0, i2c, owner=1, od=1)
        v.command(3)
        start = v.time
        v.until_halt(pins=lambda s: int(when is not None and s.time - start >= when))
    bit_counter = assemble((ROOT / 'firmware/examples/bit_count.asm').read_text(encoding='utf-8'))
    rng = random.Random(0x5a17)
    messages = [b'', b'\x00', bytes.fromhex('01 7f 80 fe'), b'\xff' * 254]
    messages += [bytes(rng.randrange(256) for _ in range(n)) for n in (1, 3, 8, 15)]
    for index, message in enumerate(messages):
        v.begin_case(f'bit_count_fixture_{index}')
        load_bit_counter(v, bit_counter, message)
        v.command(3, 1)
        v.until_halt(limit=30000)
        check_bit_counter(v, message)
    v.begin_case('uart_with_peer_wait_stop_reload_and_restart')
    v.load(0, uart, owner=1)
    v.load(1, 'WAIT 1,LOW,100\nHALT')
    v.command(6, 3)
    for _ in range(25):
        v.row()
    v.command(4, 1)
    v.load(1, 'LDI R0,0x99\nHALT')
    v.command(3, 1)
    v.until_halt()
    v.begin_case('dual_uart_bit_count_concurrent')
    v.load(0, uart, owner=1)
    load_bit_counter(v, bit_counter)
    v.command(6, 3)
    v.until_halt()
    if v.machine.cores[0].snapshot:
        raise RuntimeError(f'{v.name}: unexpected UART transmitter fault')
    check_bit_counter(v)
    # Seeded arithmetic schedules vary all register indices and dependencies.
    for fixture in range(24):
        v.begin_case(f'seeded_arithmetic_{fixture:02d}')
        words = [encode(Opcode.LDI, a=i, imm=rng.randrange(65536)) for i in range(8)]
        for _ in range(40):
            op = rng.choice([Opcode.MOV, Opcode.ADD, Opcode.SUB, Opcode.AND, Opcode.OR,
                             Opcode.XOR, Opcode.ADDI, Opcode.ANDI, Opcode.XORI, Opcode.SHL, Opcode.SHR])
            a = rng.randrange(8)
            if op in (Opcode.ADDI, Opcode.ANDI, Opcode.XORI):
                words.append(encode(op, a=a, imm=rng.randrange(65536)))
            elif op in (Opcode.SHL, Opcode.SHR):
                words.append(encode(op, a=a, imm=rng.randrange(16)))
            else:
                words.append(encode(op, a=a, b=rng.randrange(8)))
        words.append(encode(Opcode.HALT))
        v.load(0, words)
        v.command(3)
        v.until_halt()
    mailbox_cases(v)
    uart_duplex_cases(v)
    spi_controller_cases(v, bit_counter)
    i2c_controller_cases(v)
    manifest = v.finish()
    if manifest['executed_opcodes'] != [int(op) for op in Opcode]:
        raise RuntimeError(f'incomplete valid opcode coverage: {manifest["executed_opcodes"]}')
    (Path(output_dir) / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8', newline='\n')
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'reports/local/core-vectors')
    args = parser.parse_args()
    result = generate(args.output_dir)
    print(f"Generated {len(result['cases'])} cases and {result['total_ticks']} clock rows; all {len(Opcode)} opcodes covered")
