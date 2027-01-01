"""Measure payload service and blocking on the existing UART, SPI and I2C firmware."""
import argparse
from itertools import pairwise
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator import i2c, spi, uart
from emulator.assembler import assemble
from emulator.i2c_target import I2CTarget
from emulator.model import Machine
from emulator.spi_target import SpiTarget
from tools.run_uart_demo import serial_bits


CLOCK = uart.CLOCK_HZ
TX = bytes.fromhex("00ff81a5369df278")
RX = bytes.fromhex("ff00c72d4a8619b3")
PEER = bytes(range(254))
TIMEOUT = 256


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def service(completions, halt):
    """Ticks are zero-based. Include both the initial FETCH and final HALT in the rate."""
    gaps = [b - a for a, b in pairwise(completions)]
    require(gaps and min(gaps) > 0 and 0 <= completions[0] < completions[-1] <= halt,
            "Invalid completion schedule")
    return {
        "completed_ticks": completions, "start_to_halt_ticks": halt + 1,
        "gap_min_ticks": min(gaps), "gap_max_ticks": max(gaps),
        "gap_spread_ticks": max(gaps) - min(gaps),
        "payload_bytes_per_second": round(len(completions) * CLOCK / (halt + 1), 3),
    }


def start(machine, core, source, data):
    machine.load(core, assemble(source))
    for address, value in enumerate(data):
        machine.write_data(core, address, value)
    machine.start(core)


def record(ticks, count, tick):
    if count is None or count == len(ticks):
        return
    require(count == len(ticks) + 1, "Skipped or regressed byte count")
    ticks.append(tick)


def uart_trial(tx, rx, ppm):
    """Observe TX stop completion and RX count stores with independent fractional RX timing."""
    machine = Machine()
    framing, baud = "8E1", 115200
    bit = uart.bit_ticks(baud)
    cells = bytearray([1]) + serial_bits(TX, framing)
    incoming = serial_bits(RX, framing)
    if tx:
        machine.configure_pins(0, 1)
        start(machine, 0, uart.tx_source(framing, baud), [len(TX), *TX])
    if rx:
        start(machine, 1, uart.rx_source(framing, baud), [len(RX)])
    first = bit + 37
    rate, scale = baud * (1_000_000 + ppm), CLOCK * 1_000_000
    tx_end = 1 + len(cells) * bit
    stops, commits, starts = [], [], []
    halts = {}
    previous = 0
    first_tx = 1 + bit
    for tick in range(20_000):
        pos = (tick - first) * rate // scale
        level = incoming[pos] if rx and 0 <= pos < len(incoming) else 1
        frame = machine.tick(0xfd | (level << 1))
        driven = tx and 1 <= tick < tx_end
        value = cells[(tick - 1) // bit] if driven else 0
        require((frame.oe, frame.output) == (int(driven), value), f"UART mismatch at {tick}")
        if (driven and previous and not frame.output and tick > first_tx
                and (tick - first_tx) % (11 * bit) == 0):
            stops.append(tick)
        previous = frame.output
        if rx:
            if 0 <= pos < len(incoming) and pos % 11 == 0 and (tick - first - 1) * rate // scale != pos:
                starts.append(tick)
            record(commits, machine.cores[1].data[255], tick)
        for index, active in enumerate((tx, rx)):
            if active and not machine.cores[index].running:
                halts.setdefault(index, tick)
        if not any(core.running for core in machine.cores):
            break
    else:
        raise RuntimeError("UART missed run bound")
    require(all(core.snapshot is None for core in machine.cores), "UART fault")
    result = {}
    if tx:
        # Each falling START edge after the first closes the previous stop bit.
        stops.append(halts[0])
        require(len(stops) == len(TX) and halts[0] == tx_end, "TX did not finish every frame")
        result["tx"] = service(stops, halts[0])
    if rx:
        data = machine.cores[1].data
        require(data[1:1 + len(RX)] == list(RX) and data[254:] == [0, len(RX)], "RX data or flag error")
        latency = [done - edge for edge, done in zip(starts, commits, strict=True)]
        require(len(latency) == len(RX), "Wrong number of RX frames")
        result["rx"] = dict(service(commits, halts[1]), start_to_count_ticks=latency)
    return result


def controller(source, data, mask, peer, open_drain=False):
    machine = Machine()
    machine.configure_pins(0, mask, mask if open_drain else 0)
    start(machine, 0, source, data)
    if peer:
        counter = (ROOT / "firmware/examples/bit_count.asm").read_text(encoding="utf-8")
        start(machine, 1, counter, [len(PEER), *PEER])
    return machine


def finish_peer(machine, peer):
    if peer:
        core = machine.cores[1]
        require(core.running, "Counter ended before controller")
        while core.running and machine.cycle < 28_000:
            machine.tick()
        require(not core.running and core.snapshot is None
                and core.data[255] == sum(x.bit_count() for x in PEER), "Peer count failed")


def spi_trial(mode, half, peer):
    source = spi.controller_source(mode, half, 63, 57)
    machine = controller(source, [len(TX), *TX], spi.SPI_OUTPUTS, peer)
    target = SpiTarget(mode, RX, half, 63, 57)
    meta = sync = 0
    commits, trace = [], bytearray()
    core = machine.cores[0]
    for tick in range(10_000):
        frame = machine.tick(sync)
        sync, meta = meta, target.miso << 2
        target.observe(tick, frame.output, frame.oe)
        trace.extend((frame.output, frame.oe))
        record(commits, core.data[255], tick)
        if not core.running:
            break
    require(not core.running and core.snapshot is None and target.finish() == TX
            and core.data[1:1 + len(RX)] == list(RX) and len(commits) == len(TX), "SPI result mismatch")
    finish_peer(machine, peer)
    return dict(service(commits, tick), sck_hz=CLOCK // (2 * half),
                edge_spacing_ticks=target.edge_ticks[1] - target.edge_ticks[0],
                cs_low_ticks=target.deselected_tick - target.selected_tick), trace


def i2c_trial(stretch, peer):
    """Apply a schedule of extra low ticks to every SCL release, including restart and STOP."""
    machine = controller(i2c.controller_source(TIMEOUT), [0x50, 2, 2, *TX[:2]],
                         i2c.I2C_PINS, peer, open_drain=True)
    target = I2CTarget(0x50, RX[:2])
    lines = meta = sync = 3
    previous = release_at = 0
    releases, commits, trace = [], [], bytearray()
    core = machine.cores[0]
    for tick in range(27_000):
        frame = machine.tick(0xfc | sync)
        sync, meta = meta, lines
        if previous & 1 and not (frame.oe & 1):
            require(len(releases) < len(stretch), "Unexpected SCL release")
            release_at = tick + stretch[len(releases)]
            releases.append(tick)
        previous = frame.oe
        # Wire-AND target stretch with SCL before the independent target sees it.
        lines = target.step(tick, frame.output, frame.oe | int(tick < release_at))
        trace.extend((frame.output, frame.oe, lines))
        if None not in core.data[253:255]:
            record(commits, sum(core.data[253:255]), tick)
        if not core.running:
            break
    require(not core.running and not frame.oe and lines == 3, "I2C failed to release")
    require(target.addresses == [0xa0, 0xa1] and target.writes == TX[:2]
            and target.read_acks == [True, False] and core.data[128:130] == list(RX[:2])
            and core.data[253:255] == [2, 2], "I2C payload or ACK mismatch")
    extra = [rise - fall - 100 for rise, fall in zip(target.rising_ticks, target.falling_ticks, strict=True)]
    require(len(releases) == 56 and extra == stretch, "I2C low intervals changed")
    finish_peer(machine, peer)
    if stretch[-1] == TIMEOUT:
        require(core.snapshot and core.snapshot.cause == "WAIT_TIMEOUT" and core.data[255] == 3
                and core.snapshot.timestamp == releases[-1] + 2 + TIMEOUT, "Expected overdue STOP")
        return {"stop_scl_release_tick": releases[-1], "timeout_tick": core.snapshot.timestamp,
                "halt_tick": tick, "result": core.data[255], "completed_ticks": commits}, trace
    require(core.snapshot is None and core.data[255] == 0 and len(target.stops) == 1
            and len(target.starts) == 2, "I2C transaction failed")
    # After the write address and two data bytes, one extra SCL rise
    # precedes repeated START. Its high interval includes the START guard.
    ends = target.falling_ticks[1:] + target.stops
    high = [end - rise for end, rise in zip(ends, target.rising_ticks, strict=True)]
    require(high == [100] * 27 + [200] + [100] * 28, "I2C high intervals changed")
    require(target.falling_ticks[0] - target.starts[0] == 100
            and target.starts[1] - target.rising_ticks[27] == 100, "I2C START guards changed")
    return dict(service(commits, tick), scl_releases=len(releases), cumulative_stretch_ticks=sum(extra),
                low_min_ticks=100 + min(extra), low_max_ticks=100 + max(extra),
                start_ticks=target.starts, stop_tick=target.stops[0]), trace


def compare(trial, *args):
    result, trace = trial(*args, peer=False)
    paired, other = trial(*args, peer=True)
    require(result == paired and trace == other, "Peer changed a controller result or waveform")
    return result


def measure():
    tx = uart_trial(True, False, 0)["tx"]
    rx = {}
    for ppm in (-20_000, 0, 20_000):
        isolated = uart_trial(False, True, ppm)["rx"]
        duplex = uart_trial(True, True, ppm)
        require(duplex == {"tx": tx, "rx": isolated}, "Peer changed UART timing")
        rx[str(ppm)] = isolated
    bursts = [dict(mode=mode, **compare(spi_trial, mode, half)) for half in (50, 40) for mode in range(4)]
    transfers = {}
    for name, pattern in (("baseline", [0] * 56), ("alternating", [0, 255] * 28),
                          ("deadline", [255] * 56), ("late_stop", [255] * 55 + [256])):
        data = compare(i2c_trial, pattern)
        if name != "late_stop":
            base = transfers.get("baseline", data)
            require(data["start_to_halt_ticks"] - base["start_to_halt_ticks"] == sum(pattern),
                    "Cumulative stretch differs from observed blocking")
        transfers[name] = data
    return {
        "scope": "Cycle model, immediate start through HALT. No host transfer time or pad delays.",
        "clock_hz": CLOCK, "tx_hex": TX.hex(), "rx_hex": RX.hex(),
        "peer_check": "UART opposite direction, SPI and I2C with 254-byte bit counter. All matched solo.",
        "uart_8e1_115200": {"bit_ticks": uart.bit_ticks(115200), "tx": tx, "rx_by_ppm": rx},
        "spi": bursts, "i2c_100khz": transfers,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "reports/local/day28/protocol_timing.json")
    args = parser.parse_args()
    result = measure()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"UART, SPI and I2C service checks passed. Wrote {args.output}")


if __name__ == "__main__":
    main()
