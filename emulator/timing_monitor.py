"""Cycle reference for the independent two-input timing rules.

Observe the same synchronized GPIO byte as the engines. Absolute cycle indices
are deliberately independent of the RTL's finite interval counters. TimingMonitor
reports every hit. MonitorRecord retains the first violation and its context.
"""
from dataclasses import dataclass
from enum import IntEnum


MAX_LIMIT = 0xffff
OVERFLOW = MAX_LIMIT + 1


class Rule(IntEnum):
    WIDTH = 1
    WINDOW = 2
    MISSING = 3


def _uint(name, value, maximum):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError(f'{name} must be an integer in 0..{maximum}')


@dataclass(frozen=True)
class RuleConfig:
    """None disables a rule. Bounds are inclusive in synchronized tick units."""

    pin_a: int = 0
    pin_b: int = 1
    start_level: int = 0
    response_level: int = 1
    width: tuple[int, int] | None = None
    window: tuple[int, int] | None = None
    deadline: int | None = None
    i2c: bool = False

    def __post_init__(self):
        _uint('pin_a', self.pin_a, 7)
        _uint('pin_b', self.pin_b, 7)
        if self.pin_a == self.pin_b:
            raise ValueError('choose two distinct pins')
        _uint('start_level', self.start_level, 1)
        _uint('response_level', self.response_level, 1)
        if type(self.i2c) is not bool or (self.i2c and self.start_level != 0):
            raise ValueError('i2c must be boolean and requires falling SCL as the start')
        for name, limits in (('width', self.width), ('window', self.window)):
            if limits is None:
                continue
            if type(limits) is not tuple or len(limits) != 2:
                raise ValueError(f'{name} requires a (minimum, maximum) pair')
            low, high = limits
            _uint(name, low, MAX_LIMIT)
            _uint(name, high, MAX_LIMIT)
            if low > high:
                raise ValueError(f'{name} minimum exceeds maximum')
        if self.deadline is not None:
            _uint('deadline', self.deadline, MAX_LIMIT)


@dataclass(frozen=True)
class Violation:
    rule: Rule
    interval: int
    timestamp: int
    pins: int


@dataclass(frozen=True)
class MonitorSnapshot:
    """The winning rule, full hit mask and pre-edge dual-core state."""

    rule: Rule
    hits: int
    interval: int
    timestamp: int
    pins: int
    pc: int
    phase: int
    running: int
    mailbox_counts: int


class MonitorRecord:
    """One record independent of arming, rule configuration and core snapshots."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.snapshot: MonitorSnapshot | None = None

    def tick(self, events: tuple[Violation, ...], *, pc: int, phase: int, running: int,
             mailbox_counts: int, ack: bool = False) -> MonitorSnapshot | None:
        """Supply one TimingMonitor.tick result and the context sampled on that edge.

        Core 0 occupies the low bits of each packed bus. FIFO counts are in
        sender order and precede any transfer on the deciding edge.
        """
        _uint('pc', pc, (1 << 34) - 1)
        _uint('phase', phase, 0x3f)
        _uint('running', running, 3)
        _uint('mailbox_counts', mailbox_counts, 0xf)
        if (mailbox_counts & 3) == 3 or (mailbox_counts >> 2) == 3:
            raise ValueError('each mailbox holds at most two words')
        if type(ack) is not bool:
            raise ValueError('ack must be boolean')

        if self.snapshot is not None and not ack:
            return self.snapshot
        if not events:
            self.snapshot = None
        else:
            # Lower rule ID wins, including when ACK frees the slot this tick.
            winner = min(events, key=lambda event: event.rule)
            hits = 0
            for event in events:
                if (event.timestamp, event.pins) != (winner.timestamp, winner.pins):
                    raise ValueError('all events must describe the same sample')
                hits |= 1 << (event.rule - 1)
            self.snapshot = MonitorSnapshot(winner.rule, hits, winner.interval,
                                            winner.timestamp, winner.pins,
                                            pc, phase, running, mailbox_counts)
        return self.snapshot


class TimingMonitor:
    """One tick per input sample. The first armed sample primes the edge history."""

    def __init__(self, config: RuleConfig):
        self.reset()
        self.configure(config)

    def _disarm(self):
        self._previous = None
        self._width_start = None
        self._window_start = None
        self._missing_start = None

    def reset(self):
        self.cycle = 0
        self._disarm()

    @property
    def config(self):
        return self._config

    def configure(self, config):
        if self._previous is not None:
            raise RuntimeError('disarm before changing timing rules')
        if not isinstance(config, RuleConfig):
            raise TypeError('expected RuleConfig')
        self._config = config

    def tick(self, pins: int, armed: bool = True) -> tuple[Violation, ...]:
        """Return all violations visible after this sampling edge in rule ID order."""
        _uint('pins', pins, 255)
        if type(armed) is not bool:
            raise ValueError('armed must be boolean')
        now = self.cycle
        self.cycle += 1
        if not armed:
            self._disarm()
            return ()

        cfg = self.config
        a, b = (pins >> cfg.pin_a) & 1, (pins >> cfg.pin_b) & 1
        previous = self._previous
        self._previous = a, b
        if previous is None:
            return ()

        start = previous[0] != a and a == cfg.start_level
        end = previous[0] != a and not start
        response = previous[1] != b and b == cfg.response_level
        hits = []

        def check(rule, opened, bounds):
            elapsed = now - opened
            if not bounds[0] <= elapsed <= bounds[1]:
                hits.append(Violation(rule, min(elapsed, OVERFLOW), now & 0xffffffff, pins))

        if cfg.width is not None:
            if start:
                self._width_start = now
            elif end and self._width_start is not None:
                check(Rule.WIDTH, self._width_start, cfg.width)
                self._width_start = None

        if cfg.window is not None:
            # A single outstanding request owns the next matching response.
            # In I2C mode SDA may also stay unchanged throughout a clock low.
            if cfg.i2c and a:
                self._window_start = None
            else:
                if start and self._window_start is None:
                    self._window_start = now
                if response and self._window_start is not None:
                    check(Rule.WINDOW, self._window_start, cfg.window)
                    self._window_start = None

        if cfg.deadline is not None:
            if start and self._missing_start is None:
                self._missing_start = now
            # I2C expects SCL to rise, never a mandatory SDA transition.
            arrived = end if cfg.i2c else response
            if arrived:
                self._missing_start = None
            elif self._missing_start is not None and now - self._missing_start == cfg.deadline:
                hits.append(Violation(Rule.MISSING, cfg.deadline, now & 0xffffffff, pins))
                self._missing_start = None
        return tuple(hits)
