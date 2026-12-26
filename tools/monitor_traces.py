"""Raw GPIO stimuli and independently scored Day 18 monitor decisions.

Each trace is a short edge schedule with explicit answers derived from the
stimulus lengths. No detector, counter model or host codec supplies an answer.
Ticks are zero-based indices into pins. The runner adds synchronization delay.
"""
from dataclasses import dataclass
from struct import pack


@dataclass(frozen=True)
class Event:
    tick: int
    mask: int
    width: int
    window: int
    interval: int
    rule: int


@dataclass(frozen=True)
class Trace:
    name: str
    config: bytes
    pins: bytes
    events: tuple[Event, ...]


# The first transition is at raw sample T. Lane 7 is never selected.
T = 3


def _trace(name, config, idle, body, *events):
    # Toggle an unrelated input on consecutive samples to make a one-tick
    # error observable even at an expiry with both monitored inputs steady.
    tagged = bytes(value | ((index & 1) << 7) for index, value in enumerate(body))
    pins = bytes([idle]) * T + tagged + tagged[-1:] * 3
    return Trace(name, config, pins, events)


def traces():
    """Yield one independent arm-to-read experiment per trace."""
    # A falls on GPIO 0. Exactly 3 through 6 ticks inclusive are legal.
    width = pack('<BB5H', 0x88, 1, 3, 6, 0, 0, 0)
    for n in range(2, 8):
        bad = (Event(T + n, 1, n, 0, n, 1),) if n in (2, 7) else ()
        yield _trace(f'width_{n}', width, 1, bytes(n) + b'\x01', *bad)

    # Change both lanes and polarities. A rises on 6, B falls on 3.
    window = pack('<BB5H', 0x5e, 2, 0, 0, 4, 7, 0)
    for n in range(3, 9):
        bad = (Event(T + n, 2, 0, n, n, 2),) if n in (3, 8) else ()
        yield _trace(f'window_{n}', window, 8, b'\x48' * n + b'\x40', *bad)

    # GPIO 0 falls at T. GPIO 1 rises before, on or after T+4. A late
    # response still completes WINDOW after MISSING owns the first record.
    deadline = pack('<BB5H', 0x88, 6, 0, 0, 0, 4, 4)
    yield _trace('deadline_before', deadline, 1, [0, 0, 0, 2])
    yield _trace('deadline_tie', deadline, 1, [0, 0, 0, 0, 2])
    yield _trace('deadline_late', deadline, 1, [0, 0, 0, 0, 0, 2],
                 Event(T + 4, 4, 0, 0, 4, 3), Event(T + 5, 2, 0, 5, 5, 2))
    yield _trace('deadline_absent', deadline, 1, [0] * 9, Event(T + 4, 4, 0, 0, 4, 3))
    immediate = pack('<BB5H', 0x88, 6, 0, 0, 0, 1, 0)
    yield _trace('zero_tie', immediate, 1, [2])
    yield _trace('zero_absent', immediate, 1, [0], Event(T, 4, 0, 0, 0, 3))
    early = pack('<BB5H', 0x88, 6, 0, 0, 1, 1, 0)
    yield _trace('zero_window', early, 1, [2], Event(T, 2, 0, 0, 0, 2))

    # First pulse [T,T+1), second [T+3,T+6). The older opening owns
    # WINDOW or MISSING. Only the second pulse violates WIDTH.
    pair = [0, 1, 1, 0, 0, 0]
    yield _trace('width_window', pack('<BB5H', 0x88, 3, 1, 1, 0, 5, 0), 1, pair + [3],
                 Event(T + 6, 3, 3, 6, 3, 1))
    yield _trace('width_missing', pack('<BB5H', 0x88, 5, 1, 1, 0, 0, 6), 1, pair + [1],
                 Event(T + 6, 5, 3, 0, 3, 1))
    yield _trace('repeated_width', width, 1, [0, 1, 0, 0, 1],
                 Event(T + 1, 1, 1, 0, 1, 1), Event(T + 4, 1, 2, 0, 2, 1))

    # Low two bits are {SDA,SCL}. The bus starts high. SCL must rise in
    # three ticks and a selected data edge during low must occur at age 1.
    falling = pack('<BB5H', 0x08, 15, 3, 3, 1, 1, 3)
    rising = pack('<BB5H', 0x88, 15, 3, 3, 1, 1, 3)
    framing = [1, 0, 2, 2, 3, 1, 0, 0, 0, 1, 3]
    yield _trace('i2c_starts', falling, 3, framing)
    yield _trace('i2c_stop', rising, 3, framing)
    yield _trace('i2c_rise_tie', rising, 3, [1, 0, 0, 0, 3])
    yield _trace('i2c_early', rising, 3, [1, 2, 2, 2, 3], Event(T + 1, 2, 0, 0, 0, 2))
    yield _trace('i2c_late', rising, 3, [1, 0, 0, 2, 3], Event(T + 3, 2, 0, 2, 2, 2))
    yield _trace('i2c_stuck', rising, 3, [1, 0, 2, 2, 2], Event(T + 4, 4, 0, 0, 3, 3))

    # A closes on the B response. The largest legal delay satisfies all
    # three rules. Disable MISSING in the overrun to read back saturation.
    maximum = pack('<BB5H', 0x88, 7, 0, 65535, 0, 65535, 65535)
    overflow = pack('<BB5H', 0x88, 3, 0, 65535, 0, 65535, 0)
    yield _trace('max_tie', maximum, 1, bytes(65535) + b'\x03')
    yield _trace('saturation', overflow, 1, bytes(65539) + b'\x03',
                 Event(T + 65539, 3, 65536, 65536, 65536, 1))
