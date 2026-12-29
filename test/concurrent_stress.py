"""End-to-end concurrent mailbox traffic, timing checks and warm restart."""
import json

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge
from cocotb.utils import get_sim_time

from test import CLOCK_NS, HALF_SCK_NS, Command, EXAMPLES, Status, first_active_edge, reset_chip
from emulator.stream_stress import (
    CONFIG, RESUME_PC, STREAM, check_pins, check_status, last_words, missing_record,
)


class Capture:
    def __init__(self, dut, origin):
        self.dut = dut
        self.origin = origin
        self.first = None
        self.outputs = bytearray()
        self.enables = bytearray()

    def now(self):
        return int((get_sim_time(unit="ns") - self.origin) // CLOCK_NS)

    async def run(self):
        # GPIO loopback. A change after edge T reaches the monitor at T+3.
        for _ in range(4096):
            await FallingEdge(self.dut.clk)
            if int(self.dut.uio_oe.value):
                break
        else:
            raise AssertionError("No START_BOTH marker")
        self.first = self.now() + 2
        for _ in range(STREAM + 100000):
            oe, out = int(self.dut.uio_oe.value), int(self.dut.uio_out.value)
            self.enables.append(oe)
            self.outputs.append(out)
            self.dut.uio_in.value = out & oe
            if not oe:
                return
            await FallingEdge(self.dut.clk)
        raise AssertionError("Core 0 failed to release GPIO 0")

    async def command(self, host, op, core, address=0):
        # All three commands have an 11-byte request with no payload. Bound
        # dispatch to the interval from CS release to the response fetch.
        begin = self.now() - self.first
        reply = await host.command(op, core, address=address)
        finish = self.now() - self.first
        half = HALF_SCK_NS // CLOCK_NS
        release = begin + (11 * 16 + 1) * half
        fetch = finish - (40 * 16 + 2) * half
        window = range(release + 1, fetch + 1)
        if op == Command.STATUS:
            tick = check_status(core, reply, self.first)
            assert tick in window, (op, tick, window)
            return tick
        assert reply == b""
        return window


@cocotb.test()
async def concurrent_mailbox_pins(dut):
    origin = cocotb.start_soon(first_active_edge(dut))
    host = await reset_chip(dut, 0)
    capture = Capture(dut, await origin)
    for core, role in enumerate(("tx", "rx")):
        await host.command(Command.CONFIG_PINS, core, payload=bytes([1 << core, 0]))
        await host.upload(core, (EXAMPLES / f"stream_{role}.asm").read_text(encoding="utf-8"))
    await host.command(Command.CONFIG_MONITOR, payload=CONFIG)
    await host.command(Command.ARM_MONITOR, payload=b"\x01")
    observer = cocotb.start_soon(capture.run())
    await host.command(Command.START_BOTH, payload=bytes(4))
    assert capture.first is not None

    # Five complete transactions overlap the 40,960-tick full-duplex stream.
    stamps = []
    for core in (0, 1):
        stamps.append(await capture.command(host, Command.STATUS, core))
    assert await host.command(Command.READ_DATA, 0, count=1, status=Status.CORE_RUNNING) == b""
    assert await host.command(Command.CLEAR_MAILBOXES, status=Status.CORE_RUNNING) == b""
    assert await host.command(Command.READ_MONITOR) == bytes(23) + b"\x03"
    elapsed = capture.now() - capture.first
    assert 0 < elapsed < STREAM, elapsed
    await ClockCycles(dut.clk, STREAM - elapsed + 40)
    # Keep the next CS transition away from the input sampling edge.
    await FallingEdge(dut.clk)

    # Core 1 is now waiting on GPIO 7, leaving the last two words queued.
    saved = await host.command(Command.READ_MONITOR)
    assert saved == missing_record(capture.first), saved.hex()
    stop1 = await capture.command(host, Command.STOP, 1)
    assert await host.command(Command.CONFIG_PINS, 1, payload=b"\x01\x00",
                              status=Status.PIN_CONFLICT) == b""
    assert await host.command(Command.MAILBOX_STATUS) == bytes([2, 0])
    restart1 = await capture.command(host, Command.START, 1, RESUME_PC)
    assert await host.command(Command.MAILBOX_STATUS) == bytes(2)
    assert await host.command(Command.READ_DATA, 1, count=4) == last_words(0)
    assert await host.command(Command.READ_MONITOR) == saved
    stop0 = await capture.command(host, Command.STOP, 0)
    await observer
    result = check_pins(capture.outputs, capture.enables, stop1, restart1, stop0)
    assert int(dut.uio_oe.value) == 0 and int(dut.uio_out.value) == 0
    assert await host.command(Command.READ_DATA, 0, count=2) == last_words(1)
    for core in (0, 1):
        assert await host.command(Command.READ_SNAPSHOT_EXT, core) == bytes(14)
    result.update(first=capture.first, status=stamps, monitor=saved.hex(), host_commands=host.seq)
    dut._log.info("STREAM %s", json.dumps(result, sort_keys=True))
