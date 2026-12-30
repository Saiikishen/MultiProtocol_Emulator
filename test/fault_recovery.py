"""Recover while an incomplete SPI snapshot response is waiting for a retry."""
from hashlib import sha256
import json

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge
from cocotb.utils import get_sim_time

from test import CLOCK_NS, Command, EXAMPLES, Status, first_active_edge, reset_chip
from emulator.host import Request, decode_response, encode_request
from emulator.recovery import (
    COLLISION, CONFIG, INSPECT, LAST, RETRY_DELAY, TRIGGER, WORDS, expected_pins,
    original, peer, replacement, violation,
)


async def observe(dut, origin, started):
    # No hierarchical signals. The first simultaneous GPIO enables mark tick 0.
    for _ in range(4096):
        await FallingEdge(dut.clk)
        if int(dut.uio_oe.value):
            break
    else:
        raise AssertionError("No simultaneous start marker")
    first = int((get_sim_time(unit="ns") - origin) // CLOCK_NS)
    started.append(first)
    pins = bytearray()
    for tick in range(LAST + 1):
        actual = int(dut.uio_out.value), int(dut.uio_oe.value)
        assert actual == expected_pins(tick), (tick, actual, expected_pins(tick))
        pins.extend(actual)
        if tick == TRIGGER:
            dut.uio_in.value = 0x90
        await FallingEdge(dut.clk)
    return sha256(pins).hexdigest()


async def pause_read(host, first):
    # 22 bytes include the dummy, response header, all 14 data bytes and CRC.
    # Only a complete 40-byte fetch can consume READY.
    request = encode_request(Request(host.seq, Command.READ_SNAPSHOT_EXT, 0))
    assert host.outputs() == 0
    assert await host.window(request) == bytes(len(request))
    for _ in range(512):
        if host.outputs() == 2:
            break
        await FallingEdge(host.dut.clk)
    else:
        raise AssertionError("No response to READ_SNAPSHOT_EXT")
    prefix = await host.window(bytes(22))
    assert prefix[0] == 0 and host.outputs() == 2
    reply = decode_response(prefix[1:])
    assert reply.seq == host.seq and reply.status == Status.OK
    assert reply.payload == original(first), (reply.payload.hex(), original(first).hex())
    return prefix


@cocotb.test()
async def fault_recovery_pins(dut):
    zero = cocotb.start_soon(first_active_edge(dut))
    host = await reset_chip(dut, 0x10)
    origin = await zero
    for core, name in enumerate(("fault_recovery", "fault_peer")):
        await host.command(Command.CONFIG_PINS, core, payload=bytes([1 << core, 0]))
        await host.upload(core, (EXAMPLES / f"{name}.asm").read_text(encoding="utf-8"))
    await host.command(Command.CONFIG_MONITOR, payload=CONFIG)
    await host.command(Command.ARM_MONITOR, payload=b"\x01")
    started = []
    observer = cocotb.start_soon(observe(dut, origin, started))
    await host.command(Command.START_BOTH, payload=bytes(4))
    first, = started

    def elapsed():
        return int((get_sim_time(unit="ns") - origin) // CLOCK_NS) - first

    async def at(tick):
        await FallingEdge(dut.clk)
        assert elapsed() < tick, (elapsed(), tick)
        await ClockCycles(dut.clk, tick - elapsed())
        await FallingEdge(dut.clk)
        assert elapsed() == tick

    await at(INSPECT)
    prefix = await pause_read(host, first)
    paused = elapsed()
    assert paused < TRIGGER
    pins = await observer
    assert host.outputs() == 2

    # Cause another MISSING after both HALTs. The earlier live context must survive.
    dut.uio_in.value = 0x10
    await ClockCycles(dut.clk, 8)
    await FallingEdge(dut.clk)
    dut.uio_in.value = 0x90
    await at(COLLISION + RETRY_DELAY)
    assert host.outputs() == 2
    full = await host.window(bytes(40))
    assert full == prefix + bytes(18), (prefix.hex(), full.hex())
    assert host.outputs() == 0
    host.seq = (host.seq + 1) & 0xff

    # Inspect the replacement before a host ACK, which always clears the live slot.
    saved = await host.command(Command.READ_SNAPSHOT_EXT, 0)
    assert saved == replacement(first), (saved.hex(), replacement(first).hex())
    assert await host.command(Command.READ_SNAPSHOT, 0) == saved[:12]
    assert await host.command(Command.MAILBOX_STATUS) == bytes(2)
    words = await host.command(Command.READ_DATA, 1, count=2)
    assert words == WORDS, words.hex()
    other = await host.command(Command.READ_SNAPSHOT_EXT, 1)
    assert other == peer(first), (other.hex(), peer(first).hex())
    monitor = await host.command(Command.READ_MONITOR)
    assert monitor == violation(first), (monitor.hex(), violation(first).hex())
    assert await host.command(Command.ACK_SNAPSHOT, 0) == b""
    assert await host.command(Command.READ_SNAPSHOT_EXT, 0) == bytes(14)
    assert await host.command(Command.READ_SNAPSHOT_EXT, 1) == other
    assert await host.command(Command.READ_MONITOR) == monitor
    assert await host.command(Command.ACK_MONITOR) == b""
    assert await host.command(Command.READ_MONITOR) == bytes(23) + b"\x03"
    assert await host.command(Command.READ_SNAPSHOT_EXT, 1) == other
    assert await host.command(Command.ACK_SNAPSHOT, 1) == b""
    assert await host.command(Command.READ_SNAPSHOT_EXT, 1) == bytes(14)
    assert (int(dut.uio_out.value), int(dut.uio_oe.value)) == (0, 0)
    result = dict(first=first, short_end=paused, prefix=prefix.hex(), retry=full.hex(),
                  replacement=saved.hex(), peer=other.hex(), monitor=monitor.hex(),
                  received=words.hex(), host_commands=host.seq, pin_sha256=pins)
    dut._log.info("RECOVERY %s", json.dumps(result, sort_keys=True))
