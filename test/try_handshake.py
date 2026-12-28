"""Load a four-instruction protocol over the simulated host SPI port.

From the repository root, run make -C test PWD=. COCOTB_TEST_MODULES=try_handshake
"""
import cocotb
from cocotb.triggers import FallingEdge

from test import Command, EXAMPLES, reset_chip


async def peer(dut, reply):
    # START and its SPI response take longer than the handshake itself.
    for _ in range(4096):
        await FallingEdge(dut.clk)
        if int(dut.uio_oe.value):
            break
    else:
        raise AssertionError("No request")
    assert int(dut.uio_out.value) & 1
    for ticks in range(64):
        assert int(dut.uio_oe.value) == 1, "Only REQ should be driven"
        if not (int(dut.uio_out.value) & 1):
            break
        if reply and ticks == 6:
            dut.uio_in.value = 2
        await FallingEdge(dut.clk)
    else:
        raise AssertionError("Request stuck high")
    dut.uio_in.value = 0
    await FallingEdge(dut.clk)
    assert int(dut.uio_oe.value) == 1 and not (int(dut.uio_out.value) & 1)
    await FallingEdge(dut.clk)
    assert int(dut.uio_oe.value) == 0, "HALT must release REQ"
    return ticks


@cocotb.test()
async def request_ack(dut):
    host = await reset_chip(dut, 0)
    await host.command(Command.CONFIG_PINS, 0, payload=b"\x01\x00")
    await host.upload(0, (EXAMPLES / "request_ack.asm").read_text(encoding="utf-8"))

    # Use one image twice. Measure from the first driven tick, independently
    # of the assembler, the cycle model and the SPI command latency.
    for reply, expected in [(True, 11), (False, 20)]:
        observer = cocotb.start_soon(peer(dut, reply))
        await host.command(Command.START, 0)
        width = await observer
        record = await host.command(Command.READ_SNAPSHOT_EXT, 0)
        dut._log.info("ACK=%s, REQ high for %d ticks, cause=%d", reply, width, record[1])
        assert width == expected, f"Expected {expected} ticks, measured {width}"
        if reply:
            assert record == bytes(14)
        else:
            assert record[:3] == bytes([1, 1, 0])  # Valid, WAIT_TIMEOUT, core 0.
            assert int.from_bytes(record[4:8], "little") == 1  # WAIT at PC 1.
