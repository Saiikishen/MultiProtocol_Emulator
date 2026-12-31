"""Run the Linux host driver's reload sequence against the wrapper pins."""
import json
from pathlib import Path
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import Timer
from cocotb.utils import get_sim_time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator.assembler import assemble
from emulator.host import Command
from emulator.recovery import CONFIG
from tools.mpe_host import read_config
from tools.spi_host import Program, SpiHost

CLOCK_NS = 50


class WrapperGPIO:
    """Replace only GPIO access and host delays. The driver generates every SPI edge."""

    def __init__(self, dut):
        self.dut = dut
        self.lines = (1, 0, 0)
        self.last_edge = 0
        self.windows = []
        self.bits = 0
        self.interrupt_fetch = False

    async def drive(self, cs, sck, mosi):
        # Check timing independently of the link, which may also tolerate
        # narrower pulses than the specified eight-clock minimum.
        prev_cs, prev_sck, prev_mosi = self.lines
        assert not (cs and sck)
        if prev_cs != cs or prev_sck != sck:
            now = get_sim_time(unit="ns")
            assert now - self.last_edge >= 8 * CLOCK_NS
            self.last_edge = now
        if prev_cs != cs:
            assert not (prev_sck or sck)
            if cs:
                self.windows.append(self.bits)
                self.bits = 0
        if sck:
            assert mosi == prev_mosi
            self.bits += int(not prev_sck)
        self.lines = cs, sck, mosi
        self.dut.ui_in.value = cs | (sck << 1) | (mosi << 2)

    async def sample(self):
        value = int(self.dut.uo_out.value)
        assert value & 0xfc == 0
        if self.interrupt_fetch and value & 2 and self.bits == 39 * 8:
            self.interrupt_fetch = False
            raise OSError("Injected interruption at byte 39")
        return value & 1, (value >> 1) & 1

    async def delay(self):
        await Timer(8 * CLOCK_NS, unit="ns")

    async def reset(self):
        await self.drive(1, 0, 0)
        self.dut.rst_n.value = 0
        await Timer(12 * CLOCK_NS + 7, unit="ns")
        assert await self.sample() == (0, 0)
        assert int(self.dut.uio_oe.value) == 0
        self.dut.rst_n.value = 1
        await Timer(12 * CLOCK_NS, unit="ns")


@cocotb.test()
async def reload_pins(dut):
    dut.ena.value = 1
    dut.ui_in.value = 1
    dut.uio_in.value = 0x10
    dut.rst_n.value = 0
    cocotb.start_soon(Clock(dut.clk, CLOCK_NS, unit="ns").start())
    gpio = WrapperGPIO(dut)
    host = SpiHost(gpio)
    await host.reset()
    gpio.interrupt_fetch = True
    try:
        await host.request(Command.INFO)
    except OSError as exc:
        assert str(exc) == "Injected interruption at byte 39"
    else:
        raise AssertionError("Expected interrupted fetch")
    assert await gpio.sample() == (0, 1)
    info = await host.fetch_pending()
    assert gpio.windows == [11 * 8, 39 * 8, 40 * 8]
    assert info == bytes.fromhex("01 02 20 04 02 02 08 10 00 01 00 00 00 01 00 00")

    # Core 1 fills its outgoing FIFO, times out at PC 3 and keeps driving
    # GPIO 0 while awaiting STOP. Poison data beyond the next image's input.
    old = assemble("PIN 0, HIGH\nSEND R0, 0\nSEND R0, 0\nSEND R0, 0\nidle: JMP idle")
    await host.reload({1: Program(words=old, owner=1, data=[0xbeef] * 20)})
    assert (int(dut.uio_out.value), int(dut.uio_oe.value)) == (1, 1)
    await host.request(Command.CONFIG_MONITOR, payload=CONFIG)
    await host.request(Command.ARM_MONITOR, payload=b"\x01")
    dut.uio_in.value = 0x90  # GPIO 7 rises. GPIO 6 never responds.
    await Timer(24 * CLOCK_NS, unit="ns")

    # Transfer ownership to core 0, which now drives the same lane open drain.
    # The other core runs a program long enough to require three upload chunks.
    counter = read_config(ROOT / "firmware/host/bit_count.json")[1]
    message = [0x01, 0xff, 0xaa, 0x55]
    saved = await host.reload({
        0: Program(words=assemble("PIN 0, LOW\nidle: JMP idle"), owner=1, open_drain=1),
        1: counter,
    })
    assert saved["mailboxes"] == [0, 2]
    assert saved["snapshots"][0] == bytes(14).hex()
    record = bytes.fromhex(saved["snapshots"][1])
    assert record[:8] == bytes.fromhex("01 08 01 10 03 00 00 00")
    assert record[12:] == bytes([0, 2])
    monitor = bytes.fromhex(saved["monitor"])
    assert monitor[:8] == bytes.fromhex("01 03 04 90 0e 00 00 00")
    assert (int(dut.uio_out.value), int(dut.uio_oe.value)) == (0, 1)
    status = await host.request(Command.STATUS, 0)
    assert status[:2] == bytes([1, 1]) and status[16:18] == bytes([1, 1])
    await host.request(Command.STOP, 0)
    assert (int(dut.uio_out.value), int(dut.uio_oe.value)) == (0, 0)
    assert await host.request(Command.MAILBOX_STATUS) == bytes(2)
    assert await host.request(Command.READ_MONITOR) == bytes(23) + b"\x01"
    assert await host.request(Command.READ_SNAPSHOT_EXT, 1) == bytes(14)
    assert await host.read_data(1, 0, 20) == [len(message), *message] + [0] * 15
    result = await host.read_data(1, 255, 1)
    assert result == [17]
    assert await gpio.sample() == (0, 0)
    assert gpio.lines[:2] == (1, 0)
    windows = gpio.windows[3:]
    assert windows and len(windows) % 2 == 0
    assert all(n % 8 == 0 and 11 * 8 <= n <= 43 * 8 for n in windows[::2])
    assert all(n == 40 * 8 for n in windows[1::2])
    summary = dict(retried_fetch_bytes=39, requests=1 + len(windows) // 2,
                   saved_mailboxes=saved["mailboxes"], fault=record[1], monitor_rule=monitor[1],
                   owner_change=[1, 0], padding_checked=15, bit_count=result[0])
    dut._log.info("HOST_DRIVER %s", json.dumps(summary, sort_keys=True))
