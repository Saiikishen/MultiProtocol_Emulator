"""Cycle-explicit software oracle for the provisional v0.1 engine contract.

This module models already-synchronized inputs and logical host operations.
It is not RTL, a pad/synchronizer model, or an implementation of the SPI loader.
"""
from dataclasses import dataclass, field, replace

from .isa import Instruction, Opcode, decode
from .timing_monitor import MonitorRecord, RuleConfig, TimingMonitor


MAILBOX_DEPTH = 2
PHASE_CODES = {'STOPPED': 0, 'FETCH': 1, 'EXEC': 2, 'LOAD': 3,
               'WAIT': 4, 'SLEEP': 5}


class ModelError(RuntimeError):
    """An invalid modeling assumption, rather than an architectural fault."""


@dataclass(frozen=True)
class Snapshot:
    source: int
    cause: str
    pc: int
    timestamp: int
    pins: int
    mailbox_counts: tuple[int, int]


@dataclass(frozen=True)
class Frame:
    cycle: int
    timestamp: int
    inputs: int
    output: int
    oe: int


@dataclass
class CoreState:
    regs: list = field(default_factory=lambda: [0] * 8)
    data: list = field(default_factory=list)
    program: tuple = ()
    program_valid: bool = False
    running: bool = False
    pc: int = 0
    phase: str = 'STOPPED'
    out: int = 0
    oe: int = 0
    owner_mask: int = 0
    open_drain_mask: int = 0
    wait_result: str | None = None
    snapshot: Snapshot | None = None
    _word: int | None = None
    _load_reg: int | None = None
    _load_value: int | None = None
    _waiting: Instruction | None = None
    _deadline: int | None = None


def _integer(name, value, low, high):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f'{name} must be an integer in {low}..{high}')
    return value


def _clear_pending(core):
    core._word = None
    core._load_reg = None
    core._load_value = None
    core._waiting = None
    core._deadline = None


def _finish(core, next_pc=None):
    core.pc = core.pc + 1 if next_pc is None else next_pc
    core.phase = 'FETCH'
    _clear_pending(core)


class Machine:
    """Two independent engines advancing on one common system tick.

    ``cycle`` is an unbounded trace index. Frames and snapshots expose its low
    32 bits as the hardware-like timestamp. Both cores see exactly the same
    input sample. State is committed only after both proposed steps succeed,
    so a ModelError cannot leave a partially advanced simulated clock edge.
    """

    def __init__(self, program_words=256, data_words=256):
        self.program_words = _integer('program_words', program_words, 1, 65536)
        self.data_words = _integer('data_words', data_words, 1, 65536)
        self.cores = [CoreState(data=[None] * data_words) for _ in range(2)]
        # Indexed by sender. The other core is the sole reader of each FIFO.
        self.mailboxes = [[], []]
        self.monitor_config: RuleConfig | None = None
        self._monitor: TimingMonitor | None = None
        self.monitor_record = MonitorRecord()
        self.cycle = 0

    def _core(self, index):
        return self.cores[_integer('core', index, 0, 1)]

    def _stopped(self, index):
        core = self._core(index)
        if core.running:
            raise ValueError(f'core {index} must be stopped')
        return core

    def reset(self):
        """Clear the monitor, invalidate both programs, empty the FIFOs and forget RAM contents."""
        for core in self.cores:
            core.__dict__.update(CoreState(data=[None] * self.data_words).__dict__)
        self.clear_mailboxes()
        self.monitor_config = None
        self._monitor = None
        self.monitor_record.reset()
        self.cycle = 0

    @property
    def monitor_armed(self):
        return self._monitor is not None

    def arm_monitor(self, armed):
        """Disarming discards edge history and timers but leaves the saved record intact."""
        if not armed:
            self._monitor = None
        elif self._monitor is None:
            if self.monitor_config is None:
                raise ValueError('configure the monitor before arming')
            self._monitor = TimingMonitor(self.monitor_config)

    def _observe(self, inputs):
        # The shared cycle can be nonzero when armed and continues through wrap.
        self._monitor.cycle = self.cycle
        events = self._monitor.tick(inputs)
        if events:
            a, b = self.cores
            sent0, sent1 = self.mailbox_counts
            self.monitor_record.tick(events, pc=a.pc | (b.pc << 17),
                                     phase=PHASE_CODES[a.phase] | (PHASE_CODES[b.phase] << 3),
                                     running=int(a.running) | (b.running << 1),
                                     mailbox_counts=sent0 | (sent1 << 2))

    @property
    def mailbox_counts(self):
        """Committed FIFO occupancies in sender order (0 to 1, 1 to 0)."""
        return len(self.mailboxes[0]), len(self.mailboxes[1])

    def clear_mailboxes(self):
        """Discard queued messages only when neither engine is running."""
        if any(core.running for core in self.cores):
            raise ValueError('both cores must be stopped to clear mailboxes')
        for queue in self.mailboxes:
            queue.clear()

    def load(self, index, words):
        """Load a stopped core; malformed encodings remain available for tests."""
        core = self._stopped(index)
        try:
            image = tuple(words)
        except TypeError as exc:
            raise ValueError('words must be an iterable of 32-bit integers') from exc
        if not 1 <= len(image) <= self.program_words:
            raise ValueError(f'program must contain 1..{self.program_words} words')
        for word in image:
            _integer('program word', word, 0, 0xffffffff)
        # Validate the entire image before changing any state.
        core.program = image
        core.program_valid = True
        core.regs = [0] * 8
        core.pc = 0
        core.phase = 'STOPPED'
        core.oe = 0
        core.wait_result = None
        _clear_pending(core)

    def start(self, index, entry=0):
        core = self._stopped(index)
        if not core.program_valid:
            raise ValueError(f'core {index} has no loaded program')
        _integer('entry', entry, 0, len(core.program) - 1)
        core.pc = entry
        core.running = True
        core.phase = 'FETCH'
        core.wait_result = None
        _clear_pending(core)

    def stop(self, index):
        core = self._core(index)
        core.running = False
        core.phase = 'STOPPED'
        core.oe = 0
        _clear_pending(core)

    def configure_pins(self, index, owner_mask, open_drain_mask=0):
        core = self._stopped(index)
        _integer('owner_mask', owner_mask, 0, 255)
        _integer('open_drain_mask', open_drain_mask, 0, 255)
        if open_drain_mask & ~owner_mask:
            raise ValueError('open-drain mask must be a subset of ownership')
        if owner_mask & self.cores[1 - index].owner_mask:
            raise ValueError('pin ownership overlaps the other core')
        core.owner_mask = owner_mask
        core.open_drain_mask = open_drain_mask
        core.oe = 0

    def write_data(self, index, address, value):
        core = self._stopped(index)
        _integer('data address', address, 0, self.data_words - 1)
        _integer('data value', value, 0, 65535)
        core.data[address] = value

    def acknowledge(self, index):
        """Clear one source between ticks; a capture on the next tick wins."""
        self._core(index).snapshot = None

    def _capture(self, core, index, cause, inputs):
        if core.snapshot is None:
            # Both cores observe the same counts before this edge's staged transfers.
            core.snapshot = Snapshot(index, cause, core.pc, self.cycle & 0xffffffff,
                                     inputs, self.mailbox_counts)

    def _fault(self, core, index, cause, inputs):
        self._capture(core, index, cause, inputs)
        core.running = False
        core.phase = 'STOPPED'
        core.oe = 0
        _clear_pending(core)

    def _wait(self, core, index, inputs, next_mailboxes):
        insn = core._waiting
        # Both readiness tests use the queues at the start of this edge. A
        # simultaneous push and pop are allowed only on a partially full FIFO.
        if insn.op == Opcode.SEND:
            ready = len(self.mailboxes[index]) < MAILBOX_DEPTH
            cause = 'MAILBOX_FULL'
            if ready:
                next_mailboxes[index].append(core.regs[insn.a])
        elif insn.op == Opcode.RECV:
            peer = 1 - index
            ready = bool(self.mailboxes[peer])
            cause = 'MAILBOX_EMPTY'
            if ready:
                core.regs[insn.a] = next_mailboxes[peer].pop(0)
        else:
            ready = ((inputs >> insn.a) & 1) == insn.b
            cause = 'WAIT_TIMEOUT'
        # Check the event before the deadline, including an exact-deadline tie.
        if ready:
            core.wait_result = 'EVENT'
            _finish(core)
        elif self.cycle >= core._deadline:
            core.wait_result = 'TIMEOUT'
            self._capture(core, index, cause, inputs)
            _finish(core)

    def _advance(self, original, index, inputs, next_mailboxes):
        # RAM is shared with the old state until an ST copies it. Registers are
        # small and copied each step; program tuples and snapshots are immutable.
        core = replace(original, regs=list(original.regs))
        if not core.running:
            return core
        if core.phase == 'FETCH':
            if not 0 <= core.pc < len(core.program):
                self._fault(core, index, 'PC_RANGE', inputs)
            else:
                core._word = core.program[core.pc]
                core.phase = 'EXEC'
            return core
        if core.phase == 'LOAD':
            core.regs[core._load_reg] = core._load_value
            _finish(core)
            return core
        if core.phase == 'WAIT':
            self._wait(core, index, inputs, next_mailboxes)
            return core
        if core.phase == 'SLEEP':
            if self.cycle >= core._deadline:
                _finish(core)
            return core
        if core.phase != 'EXEC':
            raise ModelError(f'core {index}: invalid model phase {core.phase!r}')
        try:
            insn = decode(core._word)
        except (ValueError, TypeError):
            self._fault(core, index, 'ILLEGAL_ENCODING', inputs)
            return core
        op, a, b, imm = insn.op, insn.a, insn.b, insn.imm
        regs = core.regs
        next_pc = core.pc + 1

        if op == Opcode.NOP:
            pass
        elif op == Opcode.HALT:
            core.running = False
            core.phase = 'STOPPED'
            core.oe = 0
            _clear_pending(core)
            return core
        elif op == Opcode.LDI:
            regs[a] = imm
        elif op == Opcode.MOV:
            regs[a] = regs[b]
        elif op == Opcode.ADD:
            regs[a] = (regs[a] + regs[b]) & 65535
        elif op == Opcode.ADDI:
            regs[a] = (regs[a] + imm) & 65535
        elif op == Opcode.SUB:
            regs[a] = (regs[a] - regs[b]) & 65535
        elif op == Opcode.AND:
            regs[a] &= regs[b]
        elif op == Opcode.ANDI:
            regs[a] &= imm
        elif op == Opcode.OR:
            regs[a] |= regs[b]
        elif op == Opcode.XOR:
            regs[a] ^= regs[b]
        elif op == Opcode.XORI:
            regs[a] ^= imm
        elif op == Opcode.SHL:
            regs[a] = (regs[a] << imm) & 65535
        elif op == Opcode.SHR:
            regs[a] >>= imm
        elif op in (Opcode.LD, Opcode.ST):
            address = regs[b]
            if not 0 <= address < self.data_words:
                self._fault(core, index, 'DATA_RANGE', inputs)
                return core
            if op == Opcode.LD:
                value = core.data[address]
                if value is None:
                    raise ModelError(f'core {index} PC {core.pc}: uninitialized data read at {address}')
                core._load_reg = a
                core._load_value = value
                core.phase = 'LOAD'
                return core
            core.data = list(core.data)
            core.data[address] = regs[a]
        elif op == Opcode.IN:
            regs[a] = inputs
        elif op == Opcode.OUT:
            value = regs[a] & 255
            if value & core.oe & core.open_drain_mask:
                self._fault(core, index, 'OPEN_DRAIN_HIGH', inputs)
                return core
            core.out = value
        elif op == Opcode.DIR:
            enable = regs[a] & 255
            if enable & ~core.owner_mask:
                self._fault(core, index, 'PIN_OWNERSHIP', inputs)
                return core
            if enable & core.out & core.open_drain_mask:
                self._fault(core, index, 'OPEN_DRAIN_HIGH', inputs)
                return core
            core.oe = enable
        elif op in (Opcode.JMP, Opcode.JZ, Opcode.JNZ, Opcode.JEV, Opcode.JTO, Opcode.BLTU):
            taken = (op == Opcode.JMP
                     or (op == Opcode.JZ and regs[a] == 0)
                     or (op == Opcode.JNZ and regs[a] != 0)
                     or (op == Opcode.JEV and core.wait_result == 'EVENT')
                     or (op == Opcode.JTO and core.wait_result == 'TIMEOUT')
                     or (op == Opcode.BLTU and regs[a] < regs[b]))
            if taken:
                if imm >= len(core.program):
                    self._fault(core, index, 'PC_RANGE', inputs)
                    return core
                next_pc = imm
        elif op in (Opcode.WAIT, Opcode.SEND, Opcode.RECV):
            core.wait_result = None
            core._waiting = insn
            core._deadline = self.cycle + imm
            core.phase = 'WAIT'
            self._wait(core, index, inputs, next_mailboxes)
            return core
        elif op == Opcode.SLEEP:
            if imm:
                core._deadline = self.cycle + imm
                core.phase = 'SLEEP'
                return core
        elif op == Opcode.ACK:
            core.snapshot = None
        elif op == Opcode.PIN:
            bit = 1 << a
            if not core.owner_mask & bit:
                self._fault(core, index, 'PIN_OWNERSHIP', inputs)
                return core
            if b == 1 and core.open_drain_mask & bit:
                self._fault(core, index, 'OPEN_DRAIN_HIGH', inputs)
                return core
            if b == 2:
                core.oe &= ~bit
            else:
                core.out = (core.out | bit) if b == 1 else (core.out & ~bit)
                core.oe |= bit
        else:
            raise ModelError(f'unimplemented decoded instruction: {op}')
        _finish(core, next_pc)
        return core

    def tick(self, inputs=0xff):
        _integer('inputs', inputs, 0, 255)
        if isinstance(self.cycle, bool) or not isinstance(self.cycle, int) or self.cycle < 0:
            raise ValueError('cycle must be a nonnegative integer')
        # Stage FIFO edits so a ModelError in either core rolls back the edge.
        next_mailboxes = [queue.copy() for queue in self.mailboxes]
        proposals = [self._advance(core, index, inputs, next_mailboxes)
                     for index, core in enumerate(self.cores)]
        # Observe only after both proposals succeeded, before committing either.
        if self._monitor is not None:
            self._observe(inputs)
        self.mailboxes = next_mailboxes
        for core, proposal in zip(self.cores, proposals):
            core.__dict__.update(proposal.__dict__)
        output = 0
        oe = 0
        for core in self.cores:
            output |= core.out & core.oe
            oe |= core.oe
        frame = Frame(self.cycle, self.cycle & 0xffffffff, inputs, output, oe)
        self.cycle += 1
        return frame
