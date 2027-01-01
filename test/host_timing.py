"""Back-to-back Linux driver calls on the external wrapper pins."""
import json
from struct import pack

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ValueChange
from cocotb.utils import get_sim_time

from host_driver import CLOCK_NS, WrapperGPIO
from emulator.assembler import assemble
from emulator.host import Command, HostError, Status, crc16
from tools.spi_host import SpiHost


class TimedGPIO(WrapperGPIO):
    def __init__(self, dut):
        super().__init__(dut)
        self.edges = []

    async def drive(self, cs, sck, mosi):
        if cs != self.lines[0]:
            self.edges.append(int(get_sim_time(unit="ns")))
        await super().drive(cs, sck, mosi)


async def load(host, core, code):
    words = assemble(code)
    assert 1 <= len(words) <= 8
    image = pack(f"<{len(words)}I", *words)
    await host.request(Command.BEGIN_PROGRAM, core, payload=pack("<I", len(words)))
    await host.request(Command.WRITE_PROGRAM, core, count=len(words), payload=image)
    await host.request(Command.COMMIT_PROGRAM, core, payload=pack("<H", crc16(image)))
    await host.request(Command.CONFIG_PINS, core, payload=bytes([1 << core, 0]))


async def launch(host, case):
    await host.reset()
    if case == "idle":
        return
    if case == "peer_only":
        await load(host, 1, "loop: PIN 1, HIGH\nPIN 1, LOW\nSLEEP 8\nJMP loop")
        await host.request(Command.START, 1)
        return
    for core in (0, 1):
        delay = 16 if core == 1 and case == "uneven" else 0
        await load(host, core, f"loop: PIN {core}, HIGH\nSEND R0, 128\nRECV R1, 128\n"
                               f"PIN {core}, LOW\nSLEEP {delay}\nJMP loop")
    await host.request(Command.START_BOTH, payload=bytes(4))


async def heartbeat(dut, rises):
    # Monitor GPIO 1 during every measured burst, independently of SPI.
    previous = int(dut.uio_out.value)
    while True:
        await ValueChange(dut.uio_out)
        current = int(dut.uio_out.value)
        if current & ~previous & 2:
            assert int(dut.uio_oe.value) & 2
            rises.append(int(get_sim_time(unit="ns")))
        previous = current


def ticks(delta):
    assert delta % CLOCK_NS == 0
    return delta // CLOCK_NS


async def measure(host, rows, command, busy, **fields):
    gpio = host.gpio
    begin = int(get_sim_time(unit="ns"))
    windows = len(gpio.windows)
    edges = len(gpio.edges)
    status = Status.OK
    try:
        data = await host.request(command, 0, **fields)
    except HostError as exc:
        status, data = exc.status, exc.response.payload
    end = int(get_sim_time(unit="ns"))
    rejected = busy and command != Command.STATUS
    assert status == (Status.CORE_RUNNING if rejected else Status.OK)
    req_bits, fetch_bits = gpio.windows[windows:]
    start, submit, fetch, finish = gpio.edges[edges:]
    assert ticks(start - begin) == ticks(end - finish) == 8
    assert ticks(submit - start) == req_bits * 16 + 8
    assert ticks(finish - fetch) == fetch_bits * 16 + 8
    rows.append([command.name, status.name, req_bits, fetch_bits,
                 ticks(fetch - submit), ticks(end - begin)])
    return data


@cocotb.test()
async def measure_spi_host(dut):
    assert CLOCK_NS == 50, "The report uses the 20 MHz system clock"
    dut.ena.value = 1
    dut.ui_in.value = 1
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    cocotb.start_soon(Clock(dut.clk, CLOCK_NS, unit="ns").start())
    capture = {}
    for case in ("idle", "peer_only", "balanced", "uneven"):
        host = SpiHost(TimedGPIO(dut))
        await launch(host, case)
        busy = case in ("balanced", "uneven")
        rows, stamps, rises = [], [], []
        observer = cocotb.start_soon(heartbeat(dut, rises))
        try:
            for _ in range(6):
                status = await measure(host, rows, Command.STATUS, busy)
                assert status[0] == int(busy) and not status[21]
                stamps.append(int.from_bytes(status[12:16], "little"))
            blocks = [bytes((i * 53 + b * 7) & 255 for i in range(32)) for b in range(3)]
            for i, block in enumerate(blocks):
                await measure(host, rows, Command.WRITE_DATA, busy,
                              address=i * 16, count=16, payload=block)
            for i, block in enumerate(blocks):
                read = await measure(host, rows, Command.READ_DATA, busy, address=i * 16, count=16)
                assert read == (b"" if busy else block)
        finally:
            observer.cancel()
        for core in (0, 1):
            state = await host.request(Command.STATUS, core)
            assert state[0] == int(busy or (core == 1 and case == "peer_only"))
            assert not state[21], "Unexpected core fault during measurements"
        periods = sorted({ticks(b - a) for a, b in zip(rises, rises[1:])})
        capture[case] = dict(rows=rows, timestamps=stamps, rises=len(rises), periods=periods)
    dut._log.info("HOST_TIMING %s", json.dumps(capture, sort_keys=True))
