"""Pin and packet expectations for the two recovery programs, independent of the CPU model."""

# A rising GPIO 7 starts a 14-tick deadline for a rising GPIO 6.
CONFIG = bytes.fromhex("f7 04 00 00 00 00 00 00 00 00 0e 00")
INSPECT = 16384
TRIGGER = 24576
RETRY_DELAY = 65536
RELEASE = TRIGGER + 3  # sampling flops followed by the WAIT decision
COLLISION = RELEASE + 14
LAST = RELEASE + 28
WORDS = bytes.fromhex("34 12 35 12")


def _u32(value):
    return (value & 0xffffffff).to_bytes(4, "little")


def original(first):
    # RECV on core 0 sees no input. WAIT at PC 2 must not overwrite it.
    return bytes([1, 9, 0, 0x10]) + _u32(1) + _u32(first + 2) + bytes(2)


def peer(first):
    return bytes([1, 1, 1, 0x10]) + _u32(1) + _u32(first + 4) + bytes(2)


def replacement(first):
    # The send sees two occupied slots even though the peer pops on this edge.
    return bytes([1, 8, 0, 0x90]) + _u32(10) + _u32(first + COLLISION) + bytes([2, 0])


def violation(first):
    # MISSING, no other hits. Both cores executing, both running and FIFO 0 full.
    return (bytes([1, 3, 4, 0x90]) + _u32(14) + _u32(first + COLLISION)
            + _u32(10) + _u32(5) + bytes([2 | (2 << 3), 3, 2, 3]))


def expected_pins(tick):
    """Post-edge GPIO output and enable, relative to simultaneous PIN HIGH."""
    delta = tick - COLLISION
    out = int(delta < 2) | (int(delta < 12) << 1)
    oe = int(delta < 4) | (int(delta < 14) << 1)
    return out, oe
