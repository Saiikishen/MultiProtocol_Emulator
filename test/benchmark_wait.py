"""Run the bounded wait benchmark through only the Tiny Tapeout wrapper pins."""
import cocotb
from cocotb.triggers import FallingEdge

from test import Command, reset_chip
from emulator.wait_benchmark import CASES, PEER, PERIOD, Trace, check_trace, expected, source, trace_digest


async def capture(dut, method, busy):
    plan = expected(method, busy)
    for _ in range(4096):
        await FallingEdge(dut.clk)
        if int(dut.uio_oe.value) & 2:
            break
    else:
        raise AssertionError(f"{method}: no marker after start")

    # A change on the falling edge after T is consumed at rising edge T+3.
    enables, outputs = bytearray(), bytearray()
    for raw in plan.inputs[3:] + bytes(3):
        enables.append(int(dut.uio_oe.value))
        outputs.append(int(dut.uio_out.value))
        dut.uio_in.value = raw
        await FallingEdge(dut.clk)
    return Trace(plan.inputs, bytes(enables), bytes(outputs))


@cocotb.test()
async def compare_wait_pins(dut):
    host = await reset_chip(dut, 0)
    await host.command(Command.CONFIG_PINS, 0, payload=b"\x03\x00")
    await host.command(Command.CONFIG_PINS, 1, payload=b"\x04\x00")
    await host.upload(1, PEER)
    for method in PERIOD:
        await host.upload(0, source(method, batch=True))
        for busy in (False, True):
            await host.command(Command.ACK_SNAPSHOT, 0)
            observer = cocotb.start_soon(capture(dut, method, busy))
            if busy:
                await host.command(Command.START_BOTH, payload=bytes(4))
            else:
                await host.command(Command.START, 0)
            trace = await observer
            results = check_trace(method, busy, trace)
            assert len(results) == len(CASES)
            if busy:
                await host.command(Command.STOP, 1)
                assert results == isolated
            else:
                isolated = results
            assert int(dut.uio_oe.value) == 0
            record = await host.command(Command.READ_SNAPSHOT_EXT, 0)
            if method == "wait":
                # The first timeout is the late pulse. At +64 only noise is high.
                assert record[:8] == bytes.fromhex("01 01 00 78 04 00 00 00"), record.hex()
                assert record[12:] == bytes(2)
            else:
                assert record == bytes(14), record.hex()
            dut._log.info("BENCH %s busy=%d trials=%d ticks=%d sha256=%s", method,
                          busy, len(results), len(trace.inputs), trace_digest(trace))
