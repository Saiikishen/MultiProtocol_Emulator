"""Bounded GPIO 7 HIGH benchmark. All times are core ticks after the first sample."""
from dataclasses import dataclass
from hashlib import sha256

DEADLINE = 64
WIDTHS = (1, 2, 4, 8)
# One complete set of sampling phases per width. Keep boundary probes separate.
CASES = tuple((offset, width) for width in WIDTHS for offset in range(DEADLINE)) + (
    (DEADLINE, 1), (DEADLINE + 1, 8), (None, 0))
PERIOD = {"wait": 1, "counted": 8, "unrolled": 4}
PEER = """pulse: PIN 2, HIGH
PIN 2, LOW
JMP pulse
"""


def source(method, *, batch=False):
    """Emit a standalone program, or the same decision code in a pin-test loop."""
    # IN zero-extends the byte. 127 < byte tests GPIO 7 without a separate AND.
    pair = "IN R0\nBLTU R1, R0, hit\n"
    if method == "wait":
        setup = ""
        decision = f"WAIT 7, HIGH, {DEADLINE}\nJEV hit\n"
    elif method == "counted":
        setup = f"LDI R1, 127\nLDI R2, {DEADLINE // 8 + 1}\n"
        decision = "poll: " + pair + "ADDI R2, -1\nJNZ R2, poll\n"
    elif method == "unrolled":
        setup = "LDI R1, 127\n"
        decision = pair * (DEADLINE // 4 + 1)
    else:
        raise ValueError(method)
    if not batch:
        return setup + decision + "PIN 0, LOW\nHALT\nhit: PIN 0, HIGH\nHALT\n"
    # Initialize on every START, including when the peer is started alongside us.
    # Each marker leads the first sample by four clocks, allowing the external
    # stimulus to pass through the synchronizer even for the offset-zero trial.
    return (f"LDI R5, 0\nLDI R6, {len(CASES)}\ntrial:\n" + setup
            + "PIN 1, HIGH\nNOP\n" + decision
            + "PIN 0, LOW\nJMP release\nhit: PIN 0, HIGH\n"
            + "release: DIR R5\nADDI R6, -1\nJNZ R6, trial\nHALT\n")


def detect(method, offset, width):
    """First sample in the high interval, or None. Independent of instruction execution."""
    if offset is None:
        return None
    period = PERIOD[method]
    sample = ((offset + period - 1) // period) * period
    return sample if sample <= DEADLINE and sample < offset + width else None


@dataclass(frozen=True)
class Trace:
    inputs: bytes
    enables: bytes
    outputs: bytes


def expected(method, busy):
    """Predict every pin tick from the first marker through HALT, including gaps."""
    setup_ticks = {"wait": 0, "counted": 4, "unrolled": 2}[method]
    inputs, enables, outputs = bytearray(), bytearray(), bytearray()
    for i, (offset, width) in enumerate(CASES):
        sample = detect(method, offset, width)
        hit = sample is not None
        # Counted failure executes the decrement and loop branch after BLTU.
        response = sample + 4 if hit else DEADLINE + (8 if method == "counted" else 4)
        release = response + (2 if hit else 4)
        gap = 7 if i == len(CASES) - 1 else 6 + setup_ticks
        for tick in range(-4, release + gap):
            high = offset is not None and offset <= tick < offset + width
            # Exercise unrelated inputs even when the event never arrives.
            noise = 0x78 if tick >= 0 and tick % 2 == 0 else 0
            inputs.append(noise | (0x80 if high else 0))
            marker = 2 if tick < release else 0
            valid = int(response <= tick < release)
            # Peer starts two setup instructions before the first marker.
            peer_high = (len(enables) + 4 + setup_ticks) % 6 < 2
            enables.append(marker | valid | (4 if busy else 0))
            outputs.append(marker | (valid if hit else 0) | (4 if busy and peer_high else 0))
    return Trace(bytes(inputs), bytes(enables), bytes(outputs))


def check_trace(method, busy, trace):
    """Reject any mismatch, then extract measured response times from output edges."""
    reference = expected(method, busy)
    for field in ("inputs", "enables", "outputs"):
        actual, wanted = getattr(trace, field), getattr(reference, field)
        if len(actual) != len(wanted):
            raise AssertionError(f"{method} {field}: {len(actual)} ticks, expected {len(wanted)}")
        if actual != wanted:
            t = next(i for i, (a, b) in enumerate(zip(actual, wanted)) if a != b)
            raise AssertionError(f"{method} busy={busy} {field} tick {t}: {actual[t]} != {wanted[t]}")
    results = []
    previous = 0
    for t, enable in enumerate(trace.enables):
        if enable & 2 and not previous & 2:
            first_sample = t + 4
        if enable & 1 and not previous & 1:
            results.append((bool(trace.outputs[t] & 1), t - first_sample))
        previous = enable
    return results


def trace_digest(trace):
    """Hash synchronized stimuli, enables and output values in that order."""
    return sha256(trace.inputs + trace.enables + trace.outputs).hexdigest()
