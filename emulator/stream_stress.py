"""External expectations for the two stream examples. No processor or host model."""
from hashlib import sha256


PAIRS = 1024
PERIOD = 40
STREAM = PAIRS * PERIOD
WORDS = PAIRS * 2
RESUME_PC = 28
# A = GPIO 0, B = GPIO 1, both rising. WIDTH, WINDOW and MISSING all at 8.
CONFIG = bytes.fromhex("c8 07 08 00 08 00 08 00 08 00 08 00")


def word(sender, index):
    return ((0xf831, 0x27ae)[sender] + 257 * index) & 0xffff


def last_words(sender):
    """Final regular pair and, from core 0, the two words queued during STOP."""
    end = WORDS if sender else WORDS + 2
    return b"".join(word(sender, i).to_bytes(2, "little") for i in range(WORDS - 2, end))


def missing_record(first):
    # The first unanswered request rises after the last complete pair.
    # Three clocks to observe the request, then eight to the deadline.
    stamp = (first + STREAM + 3 + 8) & 0xffffffff
    return (bytes([1, 3, 4, 0]) + (8).to_bytes(4, "little") + stamp.to_bytes(4, "little")
            + (31).to_bytes(4, "little") + (26).to_bytes(4, "little")
            + bytes([5 | (4 << 3), 3, 2, 3]))  # SLEEP / WAIT, both running, queues (2,0)


def check_status(core, reply, first):
    """STATUS describes the state just before the timestamped edge."""
    tick = (int.from_bytes(reply[12:16], "little") - first) & 0xffffffff
    if not PERIOD <= tick < STREAM - PERIOD:
        raise AssertionError(f"STATUS outside steady stream at {tick}")
    phase = 1 if tick % 2 else 2  # FETCH or EXEC
    pc = 6 + ((tick + 1) % PERIOD) // 2
    mask = 1 << core
    previous = (tick - 1) % PERIOD
    driven = previous < 8 if core == 0 else 8 <= previous < 18
    expected = (bytes([1, 1, phase, 1]) + pc.to_bytes(4, "little") + (38).to_bytes(4, "little")
                + reply[12:16] + bytes([mask, 0, mask if driven else 0, mask, 0, 0, 0, 0]))
    if reply != expected:
        raise AssertionError(f"Core {core} at {tick}: expected {expected.hex()}, got {reply.hex()}")
    return tick


def check_pins(outputs, enables, stop1, restart1, stop0):
    """Check every tick from the two initial low samples through STOP of core 0.

    The three ranges bound when an effect is allowed by its SPI command.
    Times are relative to the first rise, two ticks after enable.
    """
    if len(outputs) != len(enables) or len(outputs) < STREAM + 3:
        raise AssertionError("Incomplete stream capture")
    # Derive actual transition ticks from the pins, then check the complete
    # schedule independently, including release and the gap between commands.
    try:
        stopped = enables.index(1, STREAM + 2) - 2
        resumed = enables.index(3, stopped + 2) - 2
        end = enables.index(0) - 2
    except ValueError as error:
        raise AssertionError("Missing STOP, restart or final release") from error
    for tick, window in ((stopped, stop1), (resumed, restart1), (end, stop0)):
        if tick not in window:
            raise AssertionError(f"Unexpected control transition at {tick}, expected {window}")
    if not (STREAM + 11 < stopped < STREAM + 65535 and stopped < resumed < end - 16):
        raise AssertionError("Bad control order or expired WAIT")
    for i, (out, oe) in enumerate(zip(outputs, enables)):
        t = i - 2
        active = t < stopped or resumed <= t < resumed + 16
        expected_oe = int(t < end) | (2 if active else 0)
        request = 0 <= t < end and t % PERIOD < 8
        response = (0 <= t < STREAM and 8 <= t % PERIOD < 18) or resumed <= t < resumed + 14
        expected_out = int(request) | (2 if response else 0)
        if oe != expected_oe or out != expected_out:
            raise AssertionError(f"Tick {t}: output/oe {out}/{oe}, expected {expected_out}/{expected_oe}")
    return {"stop1": stopped, "restart1": resumed, "stop0": end, "ticks": len(outputs),
            "sha256": sha256(bytes(outputs) + bytes(enables)).hexdigest()}
