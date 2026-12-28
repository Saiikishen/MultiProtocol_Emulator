# SPDX-FileCopyrightText: © 2024 Tiny Tapeout
# SPDX-License-Identifier: Apache-2.0
"""Program the emulator through its external pins in both RTL and gate simulation."""
from hashlib import sha256
from pathlib import Path
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer
from cocotb.utils import get_sim_time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from emulator.assembler import assemble
from emulator.host import Command, Request, Status, crc16, decode_response, encode_request
from emulator.i2c import controller_source as i2c_source
from emulator.i2c_target import I2CTarget
from emulator.spi import controller_source
from emulator.uart import bit_ticks, rx_source, tx_source


EXAMPLES = Path(__file__).resolve().parents[1] / "firmware/examples"
CLOCK_NS = 50
HALF_SCK_NS = 8 * CLOCK_NS


class PinHost:
    """One outstanding command, mode 0 and an exact 40-byte response fetch."""

    def __init__(self, dut):
        self.dut = dut
        self.seq = 0

    def outputs(self):
        value = int(self.dut.uo_out.value)
        assert value & 0xfc == 0, f"Reserved outputs driven: {value:#04x}"
        return value

    async def window(self, data):
        rx = bytearray()
        for byte in data:
            result = 0
            for bit in range(7, -1, -1):
                mosi = ((byte >> bit) & 1) << 2
                self.dut.ui_in.value = mosi  # CS low, SCK low, MOSI stable
                await Timer(HALF_SCK_NS, unit="ns")
                self.dut.ui_in.value = mosi | 2
                result = (result << 1) | (self.outputs() & 1)
                await Timer(HALF_SCK_NS, unit="ns")
            rx.append(result)
        self.dut.ui_in.value = 0
        await Timer(HALF_SCK_NS, unit="ns")
        self.dut.ui_in.value = 1
        await Timer(HALF_SCK_NS, unit="ns")
        assert self.outputs() & 1 == 0, "MISO must idle low"
        return bytes(rx)

    async def command(self, command, core=0xff, *, address=0, count=0, payload=b"",
                      status=Status.OK, observe_start=False):
        assert self.outputs() == 0, "An earlier reply is still pending"
        request = encode_request(Request(self.seq, command, core, address, count, payload))
        assert await self.window(request) == bytes(len(request))
        # Both first instructions enable their respective pins. Check every
        # system cycle after CS rises through the first visible transition.
        if observe_start:
            for _ in range(128):
                await FallingEdge(self.dut.clk)
                enables = int(self.dut.uio_oe.value)
                if enables:
                    assert enables == 0x81, "The two programs did not enable together"
                    assert int(self.dut.uio_out.value) == 0x01
                    break
            else:
                raise AssertionError("No output after START_BOTH")
        for _ in range(512):
            if self.outputs() & 2:
                break
            await FallingEdge(self.dut.clk)
        else:
            raise AssertionError(f"No READY for {command.name}")
        raw = await self.window(bytes(40))
        assert raw[0] == 0 and raw[5] <= 32
        end = 8 + raw[5]
        response = decode_response(raw[1:end])
        assert response.seq == self.seq
        assert response.status == status, (command.name, response)
        assert raw[end:] == bytes(40 - end)
        assert self.outputs() == 0, "Exact response fetch must consume READY"
        self.seq = (self.seq + 1) & 0xff
        return response.payload

    async def upload(self, core, source):
        words = assemble(source)
        assert 1 <= len(words) <= 256
        image = b"".join(word.to_bytes(4, "little") for word in words)
        await self.command(Command.BEGIN_PROGRAM, core, payload=len(words).to_bytes(4, "little"))
        for address in range(0, len(words), 8):
            chunk = image[4 * address:4 * (address + 8)]
            await self.command(Command.WRITE_PROGRAM, core, address=address,
                               count=len(chunk) // 4, payload=chunk)
        await self.command(Command.COMMIT_PROGRAM, core, payload=crc16(image).to_bytes(2, "little"))


async def reset_chip(dut, inputs):
    dut.ui_in.value = 1
    dut.uio_in.value = inputs
    dut.ena.value = 1
    dut.rst_n.value = 0
    cocotb.start_soon(Clock(dut.clk, CLOCK_NS, unit="ns").start())
    host = PinHost(dut)
    await Timer(12 * CLOCK_NS + 7, unit="ns")
    assert host.outputs() == 0 and int(dut.uio_oe.value) == 0
    dut.rst_n.value = 1
    await Timer(12 * CLOCK_NS, unit="ns")
    return host


@cocotb.test()
async def test_serial_dual_core_pins(dut):
    """Check both serially loaded programs, SRAM readback and destructive disable."""
    host = await reset_chip(dut, 0x5a)
    info = await host.command(Command.INFO)
    assert info == bytes.fromhex("01 02 20 04 02 02 08 10 00 01 00 00 00 01 00 00")
    await host.command(Command.CONFIG_PINS, 0, payload=b"\x01\x00")
    await host.command(Command.CONFIG_PINS, 1, payload=b"\x80\x80")
    for core, role in enumerate(("worker", "client")):
        await host.upload(core, (EXAMPLES / f"mailbox_{role}.asm").read_text(encoding="utf-8"))
    assert int(dut.uio_oe.value) == 0
    await host.command(Command.START_BOTH, payload=bytes(4), observe_start=True)
    assert int(dut.uio_oe.value) == 0x81 and int(dut.uio_out.value) == 0x01

    # Client requests a transform of the sampled byte. Worker replies and
    # leaves one completion token queued. Refused clear must retain that token.
    assert await host.command(Command.MAILBOX_STATUS) == bytes([1, 0])
    await host.command(Command.CLEAR_MAILBOXES, status=Status.CORE_RUNNING)
    for core in (0, 1):
        assert await host.command(Command.READ_SNAPSHOT, core) == bytes(12)
    await host.command(Command.STOP, 1)
    assert int(dut.uio_oe.value) == 0x01 and int(dut.uio_out.value) == 0x01
    assert await host.command(Command.READ_DATA, 1, count=2) == bytes.fromhex("5a 00 b5 be")
    assert await host.command(Command.MAILBOX_STATUS) == bytes([1, 0])

    # The failure must survive a later successful RECV and a slow SPI read.
    # Keep core 0 in its idle loop so the queued completion token is stable.
    assert await host.command(Command.READ_SNAPSHOT_EXT, 1) == bytes(14)
    await host.upload(1, (EXAMPLES / "mailbox_failure.asm").read_text(encoding="utf-8"))
    await host.command(Command.START, 1)
    assert await host.command(Command.MAILBOX_STATUS) == bytes([0, 2])
    record = await host.command(Command.READ_SNAPSHOT_EXT, 1)
    assert record[:8] == bytes.fromhex("01 08 01 5a 02 00 00 00")
    assert record[12:] == bytes([1, 2])
    assert await host.command(Command.READ_SNAPSHOT, 1) == record[:12]
    assert await host.command(Command.READ_SNAPSHOT_EXT, 0) == bytes(14)
    dut.ena.value = 0
    await Timer(CLOCK_NS, unit="ns")
    assert host.outputs() == 0 and int(dut.uio_oe.value) == 0
    assert int(dut.uio_out.value) == 0
    dut.ena.value = 1
    await Timer(12 * CLOCK_NS, unit="ns")
    assert await host.command(Command.MAILBOX_STATUS) == bytes(2)
    assert await host.command(Command.READ_SNAPSHOT_EXT, 1) == bytes(14)
    await host.command(Command.START, 0, status=Status.NO_PROGRAM)
    assert int(dut.uio_oe.value) == 0


def check_isolation(dut, label, baseline, armed, record):
    """Compare full pin traces before recording a compact result for each run."""
    assert len(baseline) == len(armed) and baseline and len(baseline) % 3 == 0, label
    if baseline != armed:
        i = next(i for i, (a, b) in enumerate(zip(baseline, armed)) if a != b)
        field = ("output", "enable", "input")[i % 3]
        raise AssertionError(f"{label} tick {i // 3} {field}: {baseline[i]:02x} != {armed[i]:02x}")
    assert len(record) == 24 and record[-1] == 3, label
    dut._log.info("ISOLATION %s samples=%d sha256=%s record=%s", label, len(armed) // 3,
                  sha256(armed).hexdigest(), record.hex())


async def configure_width(host, lane, width):
    # GPIO 0 is the unused second input. Make a known pulse one tick too
    # long, so a disconnected or unarmed monitor cannot pass the comparison.
    settings = bytes([lane, 1, 0, 0]) + (width - 1).to_bytes(2, "little") + bytes(6)
    assert await host.command(Command.CONFIG_MONITOR, payload=settings) == b""


async def check_width(host, trace, first_tick, lane, width, context):
    """Derive the capture edge from the raw pin samples, without internal probes."""
    pins = trace[2::3]
    mask = 1 << lane
    assert pins[0] & mask
    start = next(i for i, value in enumerate(pins) if not (value & mask))
    end = next(i for i in range(start + 1, len(pins)) if pins[i] & mask)
    assert end - start == width
    # The pin is sampled on the next rising edge. Two more edges later the
    # record captures the synchronized byte and pre-transfer core context.
    decision = (first_tick + end + 3) & 0xffffffff
    expected = (bytes([1, 1, 1, pins[end]]) + width.to_bytes(4, "little")
                + decision.to_bytes(4, "little") + context)
    saved = await host.command(Command.READ_MONITOR)
    assert saved == expected, f"Expected {expected.hex()}, received {saved.hex()}"
    assert await host.command(Command.ACK_MONITOR) == b""
    assert await host.command(Command.READ_MONITOR) == bytes(23) + b"\x03"
    assert await host.command(Command.ARM_MONITOR, payload=b"\x00") == b""
    return saved


def frame_8e1(byte):
    """Reference wire order from the payload alone, independent of the firmware."""
    bits = [(byte >> i) & 1 for i in range(8)]
    return [0, *bits, sum(bits) % 2, 1]


async def send_uart(dut, data, ticks):
    # Offset the incoming stream from both the system edge and the TX start bit.
    await Timer(ticks * CLOCK_NS + 107, unit="ns")
    for index, byte in enumerate(data):
        bits = frame_8e1(byte)
        if index == 1:
            bits[9] ^= 1  # Deliberately invert the second byte's parity.
        for bit in bits:
            dut.uio_in.value = 0xfd | (bit << 1)
            await Timer(ticks * CLOCK_NS, unit="ns")


async def observe_uart(dut, tx, ticks, tick_zero_ns, rx=None):
    # Start watching before the host sends START. The reply window alone
    # takes 5120 ticks, longer than two complete frames at this setting.
    for latency in range(4096):
        await FallingEdge(dut.clk)
        if int(dut.uio_oe.value):
            break
    else:
        raise AssertionError("TX never enabled after start")
    first_tick = int((get_sim_time(unit="ns") - tick_zero_ns) // CLOCK_NS)
    driver = cocotb.start_soon(send_uart(dut, rx, ticks)) if rx else None
    expected = [1]  # One driven idle bit before the first start bit.
    for byte in tx:
        expected.extend(frame_8e1(byte))
    trace = bytearray()
    for bit in expected:
        for _ in range(ticks):
            oe = int(dut.uio_oe.value)
            assert oe == 1, f"Unexpected enables at tick {len(trace) // 3}"
            level = int(dut.uio_out.value)
            assert level == bit, f"TX tick {len(trace) // 3} expected {bit}, got {level}"
            # RX changes 7 ns after a falling edge. Read the input at its
            # sampling edge so it is paired with the TX level it overlapped.
            await RisingEdge(dut.clk)
            trace.extend((level, oe, int(dut.uio_in.value)))
            await FallingEdge(dut.clk)
    assert int(dut.uio_oe.value) == 0, "TX did not release after the last stop bit"
    if driver is not None:
        await driver
    return trace, first_tick, latency


@cocotb.test()
async def test_uart_duplex_pins(dut):
    """Compare TX alone, concurrent RX and concurrent RX with an armed monitor."""
    origin = cocotb.start_soon(first_active_edge(dut))
    host = await reset_chip(dut, 0xff)
    tick_zero_ns = await origin
    baud = 115200
    ticks = bit_ticks(baud)
    assert ticks == 174
    tx = bytes.fromhex("00 ff a5 13 81")
    rx = bytes.fromhex("93 00 e7 42 ff")
    await host.command(Command.CONFIG_PINS, 0, payload=b"\x01\x00")
    await host.command(Command.CONFIG_PINS, 1, payload=bytes(2))
    await host.upload(0, tx_source("8E1", baud))
    await host.upload(1, rx_source("8E1", baud))
    payload = b"".join(word.to_bytes(2, "little") for word in [len(tx), *tx])
    await host.command(Command.WRITE_DATA, 0, count=len(tx) + 1, payload=payload)
    observer = cocotb.start_soon(observe_uart(dut, tx, ticks, tick_zero_ns))
    await host.command(Command.START, 0)
    alone, _, _ = await observer

    # RX starts with 0x93, whose first data bit ends the one-bit start pulse.
    await configure_width(host, 1, ticks)
    for armed in (False, True):
        if armed:
            assert await host.command(Command.ARM_MONITOR, payload=b"\x01") == b""
        # Make a stale result from the preceding transfer fail readback.
        payload = len(rx).to_bytes(2, "little") + b"\xad\xde" * len(rx)
        await host.command(Command.WRITE_DATA, 1, count=len(rx) + 1, payload=payload)
        await host.command(Command.WRITE_DATA, 1, address=254, count=2, payload=b"\xff" * 4)
        observer = cocotb.start_soon(observe_uart(dut, tx, ticks, tick_zero_ns, rx))
        await host.command(Command.START_BOTH, payload=bytes(4))
        status = await host.command(Command.STATUS, 1)
        assert status[:2] == b"\x01\x01", "Expected a running receiver during STATUS"
        trace, first_tick, latency = await observer
        assert trace[::3] == alone[::3], "RX changed TX"
        # The second byte must flag parity without losing any subsequent frames.
        records = await host.command(Command.READ_DATA, 1, address=1, count=len(rx))
        assert records == bytes.fromhex("93 00 00 01 e7 00 42 00 ff 00")
        counters = await host.command(Command.READ_DATA, 1, address=254, count=2)
        assert counters == bytes([0, 0, len(rx), 0])
        for core in (0, 1):
            assert await host.command(Command.READ_SNAPSHOT_EXT, core) == bytes(14)
        if not armed:
            assert await host.command(Command.READ_MONITOR) == bytes(23) + b"\x01"
            baseline, delay = trace, latency
        else:
            assert latency == delay, "Monitoring changed UART start latency"
            # TX fetching PC 17, RX sleeping at PC 22. Both engines running.
            context = bytes.fromhex("11000000 16000000 29 03 00 03")
            saved = await check_width(host, trace, first_tick, 1, ticks, context)
            check_isolation(dut, "uart_8e1", baseline, trace, saved)


async def gpio_spi_target(dut, mode, reply, half, setup, hold, tick_zero_ns):
    """Launch MISO and sample MOSI on observed GPIO edges, independent of host SPI."""
    for latency in range(4096):
        await FallingEdge(dut.clk)
        if int(dut.uio_oe.value):
            break
    else:
        raise AssertionError(f"Mode {mode} never enabled the SPI outputs")

    first_tick = int((get_sim_time(unit="ns") - tick_zero_ns) // CLOCK_NS)
    trace = bytearray()
    miso = 1
    idle, phase = divmod(mode, 2)
    total_edges = 16 * len(reply)
    first_edge = half + setup
    deselect = first_edge + (total_edges - 1) * half + hold
    previous_sck, previous_mosi = idle, None
    received = edges = samples = 0
    for tick in range(deselect + half):
        context = f"mode {mode} tick {tick}"
        oe = int(dut.uio_oe.value)
        assert oe == 0x0b, context
        pins = int(dut.uio_out.value)
        sck, mosi, cs_n = pins & 1, (pins >> 1) & 1, (pins >> 3) & 1
        assert cs_n == int(tick < half or tick >= deselect), f"CS_N {context}"
        changed = sck != previous_sck
        assert changed == (edges < total_edges and tick == first_edge + edges * half), context
        sample = changed and (sck != idle) != bool(phase)
        launch = changed and not sample
        if not cs_n and tick != half and not launch:
            assert mosi == previous_mosi, f"MOSI changed outside shift edge, {context}"
        # In CPHA=0 the target must have bit 7 ready before the first edge.
        if (tick == half and not phase) or (launch and samples < 8 * len(reply)):
            miso = (reply[samples // 8] >> (7 - samples % 8)) & 1
        # Model the pad levels between edges. The monitor sees the same
        # CS, SCK and MOSI as the peer, alongside the peer's MISO.
        lines = 0xf0 | (pins & oe) | (miso << 2)
        dut.uio_in.value = lines
        trace.extend((pins, oe, lines))
        if sample:
            received = (received << 1) | mosi
            samples += 1
        edges += int(changed)
        previous_sck, previous_mosi = sck, mosi
        await FallingEdge(dut.clk)

    assert edges == total_edges and samples == 8 * len(reply)
    assert int(dut.uio_oe.value) == 0, "SPI outputs must release after the idle guard"
    dut.uio_in.value = 0xff
    return received.to_bytes(len(reply), "big"), trace, first_tick, latency


@cocotb.test()
async def test_spi_controller_pins(dut):
    """Compare all four GPIO SPI modes with the monitor disarmed and armed."""
    origin = cocotb.start_soon(first_active_edge(dut))
    host = await reset_chip(dut, 0xff)
    tick_zero_ns = await origin
    await host.command(Command.CONFIG_PINS, 0, payload=b"\x0b\x00")
    half, setup, hold = 50, 63, 57
    tx, reply = bytes.fromhex("96 03 81"), bytes.fromhex("42 d9 17")
    # CS stays low across 48 edges, hence 47 half-periods between them.
    width = setup + (16 * len(tx) - 1) * half + hold
    await configure_width(host, 3, width)
    words = [len(tx), *tx]
    payload = b"".join(v.to_bytes(2, "little") for v in words)
    for mode in range(4):
        await host.upload(0, controller_source(mode, half, setup, hold))
        for armed in (False, True):
            if armed:
                assert await host.command(Command.ARM_MONITOR, payload=b"\x01") == b""
            # SPI replaces transmitted words in place. Restore them before every START.
            await host.command(Command.WRITE_DATA, 0, count=len(words), payload=payload)
            await host.command(Command.WRITE_DATA, 0, address=255, count=1, payload=b"\xff\xff")
            assert int(dut.uio_oe.value) == 0
            target = cocotb.start_soon(gpio_spi_target(dut, mode, reply, half, setup, hold, tick_zero_ns))
            await host.command(Command.START, 0)
            mosi, trace, first_tick, latency = await target
            assert mosi == tx, f"Wrong MOSI payload in mode {mode}"
            data = await host.command(Command.READ_DATA, 0, address=1, count=len(reply))
            assert data == b"".join(v.to_bytes(2, "little") for v in reply), f"Wrong MISO in mode {mode}"
            count = await host.command(Command.READ_DATA, 0, address=255, count=1)
            assert count == len(reply).to_bytes(2, "little")
            assert await host.command(Command.READ_SNAPSHOT_EXT, 0) == bytes(14)
            if not armed:
                assert await host.command(Command.READ_MONITOR) == bytes(23) + b"\x01"
                baseline, delay = trace, latency
            else:
                assert latency == delay, f"Monitoring changed mode {mode} start latency"
                # Core 0 in its trailing idle guard. CPHA=0 has three extra instructions.
                pc = 41 if mode & 1 else 44
                context = pc.to_bytes(4, "little") + bytes(4) + bytes.fromhex("05 01 00 03")
                saved = await check_width(host, trace, first_tick, 3, width, context)
                check_isolation(dut, f"spi_mode{mode}", baseline, trace, saved)


async def first_active_edge(dut):
    """The two reset-release stages hold the timestamp at zero for two edges."""
    await RisingEdge(dut.rst_n)
    await ClockCycles(dut.clk, 3)
    return get_sim_time(unit="ns")


async def gpio_i2c_target(dut, target, tick_zero_ns, stalled):
    """Resolve both open-drain lines between system clock edges, including stretches."""
    trace = bytearray()
    for tick in range(16384):
        await FallingEdge(dut.clk)
        if tick == 0:
            # The preceding rising edge drove the outputs we now observe.
            first_tick = int((get_sim_time(unit="ns") - tick_zero_ns) // CLOCK_NS)
        oe = int(dut.uio_oe.value)
        out = int(dut.uio_out.value)
        assert oe & ~3 == 0 and out & oe == 0, f"Illegal I2C drive at tick {tick}"
        lines = target.step(tick, out, oe)
        trace.extend((out, oe, lines))
        dut.uio_in.value = 0xfc | lines
        if stalled and len(target.falling_ticks) == 5:
            elapsed = tick - target.falling_ticks[4]
            # The fifth address bit is zero. SCL is released after 100 ticks
            # but held low by the peer. Timeout cleanup releases SDA at +470.
            if 100 <= elapsed < 470:
                assert oe == 2 and lines == 0, f"Unexpected stalled drive at +{elapsed}"
            if elapsed >= 470:
                assert oe == 0 and lines == 2, "Controller must release both lanes despite held SCL"
            if elapsed == 512:
                return trace, first_tick
        elif target.stops:
            assert lines == 3 and oe == 0, "Both lanes must release at STOP"
            if tick - target.stops[0] >= 100:
                return trace, first_tick
    raise AssertionError("I2C transfer exceeded the observation budget")


async def i2c_register_read(dut, host, tick_zero_ns, stretch):
    # Overwrite both receive and status slots before each run to catch stale results.
    await host.command(Command.WRITE_DATA, 0, address=128, count=2, payload=b"\xff" * 4)
    await host.command(Command.WRITE_DATA, 0, address=253, count=3, payload=b"\xff" * 6)

    # None means the peer holds SCL beyond the observation budget.
    stalled = stretch is None
    target = I2CTarget(0x50, b"\xa5\x5a", stretch_at=4, stretch_ticks=16384 if stalled else stretch)
    driver = cocotb.start_soon(gpio_i2c_target(dut, target, tick_zero_ns, stalled))
    await host.command(Command.START, 0)
    trace, first_tick = await driver
    rises, falls = target.rising_ticks, target.falling_ticks
    data = await host.command(Command.READ_DATA, 0, address=128, count=2)
    results = await host.command(Command.READ_DATA, 0, address=253, count=3)
    snapshot = await host.command(Command.READ_SNAPSHOT_EXT, 0)
    if stalled:
        assert len(target.starts) == 1 and not target.stops
        assert len(rises) == 4 and len(falls) == 5 and not target.addresses
        assert data == b"\xff" * 4 and results == bytes.fromhex("00 00 00 00 03 00")
        # Firmware releases SCL at +100, enters WAIT two ticks later and
        # times out after 256 more ticks. Check the entire core record.
        fall = first_tick + falls[4]
        timeout = (fall + 100 + 2 + 256) & 0xffffffff
        assert snapshot == (bytes.fromhex("01 01 00 fc 4d000000")
                            + timeout.to_bytes(4, "little") + bytes(2))
        return trace, fall, snapshot

    assert target.addresses == [0xa0, 0xa1] and target.writes == b"\x23"
    assert target.read_acks == [True, False]
    assert len(target.starts) == 2 and len(target.stops) == 1

    # Five 9-clock frames plus a raised SCL for repeated START and one for STOP.
    assert len(rises) == len(falls) == 47
    assert falls[0] - target.starts[0] >= 100
    assert target.starts[1] - rises[18] >= 100 and falls[19] - target.starts[1] >= 100
    assert target.stops[0] - rises[46] >= 100
    for i, rise in enumerate(rises):
        low_ticks = rise - falls[i]
        if i in (18, 46):
            assert low_ticks >= 100, f"Short SCL low before repeated START or STOP at {i}"
        else:
            assert low_ticks == (100 + stretch if i == 4 else 100), f"SCL low {i} lasted {low_ticks} ticks"
            assert falls[i + 1] - rise == 100, f"Wrong SCL high time at {i}"

    assert data == bytes.fromhex("a5 00 5a 00")
    assert results == bytes.fromhex("01 00 02 00 00 00")
    assert snapshot == bytes(14)
    return trace, first_tick + rises[4], snapshot


@cocotb.test()
async def test_i2c_controller_pins(dut):
    """Test both sides of the inclusive SCL limit, then withhold the fifth rise."""
    origin = cocotb.start_soon(first_active_edge(dut))
    host = await reset_chip(dut, 0xff)
    tick_zero_ns = await origin
    await host.command(Command.CONFIG_PINS, 0, payload=b"\x03\x03")
    await host.upload(0, i2c_source(timeout=256))
    await host.command(Command.WRITE_DATA, 0, count=4, payload=bytes.fromhex("50 00 01 00 02 00 23 00"))

    # Falling SCL/SDA on lanes 0/1. Check lows of 100..130 ticks, data delay
    # 0..99 and clock return within 355. Encode the wire fields independently.
    settings = bytes.fromhex("08 0f 6400 8200 0000 6300 6301")
    assert await host.command(Command.CONFIG_MONITOR, payload=settings) == b""
    for stretch in (37, 29, 30, 31, None):
        baseline, _, _ = await i2c_register_read(dut, host, tick_zero_ns, stretch)
        assert await host.command(Command.READ_MONITOR) == bytes(23) + b"\x01"
        if stretch is None:
            # Release the simulated peer and clear its first timeout before
            # repeating the same fault with monitoring enabled.
            dut.uio_in.value = 0xff
            assert await host.command(Command.ACK_SNAPSHOT, 0) == b""
            assert await host.command(Command.READ_SNAPSHOT_EXT, 0) == bytes(14)

        assert await host.command(Command.ARM_MONITOR, payload=b"\x01") == b""
        observed, edge, snapshot = await i2c_register_read(dut, host, tick_zero_ns, stretch)
        saved = await host.command(Command.READ_MONITOR)
        # The fifth rise closes WIDTH. When held, the fifth fall instead
        # starts a 355-tick deadline. Both edges take three ticks to reach
        # the decision logic. Core 0 is still in WAIT at PC 77 in either case.
        if stretch is None:
            label = "i2c_stalled"
            event = bytes.fromhex("01 03 04 fc 63010000")
            decision = (edge + 3 + 355) & 0xffffffff
            assert saved[8:12] == snapshot[8:12], "MISSING and WAIT_TIMEOUT must coincide"
        else:
            width = 100 + stretch
            label = f"i2c_{width}"
            event = bytes.fromhex("01 01 01 fd") + width.to_bytes(4, "little") if width > 130 else None
            decision = (edge + 3) & 0xffffffff
        expected = bytes(23) + b"\x03"
        if event is not None:
            expected = (event + decision.to_bytes(4, "little")
                        + bytes.fromhex("4d000000 00000000 04 01 00 03"))
        assert saved == expected, f"{label}: expected {expected.hex()}, received {saved.hex()}"
        check_isolation(dut, label, baseline, observed, saved)
        if stretch == 37:
            dut._log.info("I2C monitor matched %d samples, fifth rise %d, decision %d, record %s",
                          len(observed) // 3, edge, decision, saved.hex())
        assert await host.command(Command.ACK_MONITOR) == b""
        assert await host.command(Command.READ_MONITOR) == bytes(23) + b"\x03"
        if stretch is None:
            # Clearing the monitor must leave the core's own timeout intact.
            assert await host.command(Command.READ_SNAPSHOT_EXT, 0) == snapshot
        assert await host.command(Command.ARM_MONITOR, payload=b"\x00") == b""
