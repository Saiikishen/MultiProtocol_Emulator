"""Exercise maximum firmware transfers and verify both 256-word data banks."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from emulator import i2c, spi, uart
from emulator.assembler import assemble
from emulator.host import Command, HostClient, HostEndpoint
from emulator.i2c_target import I2CTarget
from emulator.isa import Opcode, decode
from emulator.model import Machine
from emulator.spi_target import SpiTarget
from tools.firmware_io import read_words, write_words
from tools.program_capacity import program_capacity
from tools.report_memory import capacity_plan
from tools.run_i2c_demo import check_clocks
from tools.run_uart_demo import serial_bits

WORDS = 256
BAUD = 115200
COUNTER = ROOT / "firmware/examples/bit_count.asm"


def payload(n):
    # Odd stride: every byte is distinct until the index wraps at 256.
    return bytes((37 * i + 0xa5) & 255 for i in range(n))


def inverted(data):
    return bytes(b ^ 255 for b in data)


class Transfer:
    """Observe executed LD/ST addresses separately from host initialization and readback."""

    def __init__(self):
        self.machine = Machine()
        self.host = HostClient(HostEndpoint(self.machine))
        info = self.host.transact(Command.INFO).payload
        if info[3:5] != bytes([4, 2]) or info[8:] != WORDS.to_bytes(4, "little") * 2:
            raise ValueError("Unexpected host word widths or bank depths")
        self.programs = [[], []]
        self.reads = [set(), set()]
        self.writes = [set(), set()]
        self.expected = [[], []]

    def load(self, core, source, data, pins=0, open_drain=0):
        program = assemble(source)
        if len(program) > WORDS or len(data) > WORDS:
            raise ValueError("Image exceeds the private bank")
        self.programs[core] = [decode(word) for word in program]
        self.host.transact(Command.CONFIG_PINS, core, payload=bytes([pins, open_drain]))
        self.host.load_program(core, program)
        # High-byte markers make stale records distinguishable even for zero data.
        image = list(data) + [(0xa500 if core == 0 else 0x5a00) | i for i in range(len(data), WORDS)]
        write_words(self.host, core, image)
        self.expected[core] = image

    def peer(self):
        message = payload(254)
        self.load(1, COUNTER.read_text(encoding="utf-8"), [len(message), *message])
        self.expected[1][255] = sum(b.bit_count() for b in message)

    def start(self):
        if all(self.programs):
            self.host.transact(Command.START_BOTH, payload=bytes(4))
        else:
            self.host.transact(Command.START, 0 if self.programs[0] else 1)

    def step(self, pins):
        for index, core in enumerate(self.machine.cores):
            if core.phase == "EXEC":
                insn = self.programs[index][core.pc]
                if insn.op == Opcode.LD:
                    self.reads[index].add(core.regs[insn.b])
                elif insn.op == Opcode.ST:
                    self.writes[index].add(core.regs[insn.b])
        return self.machine.tick(pins)

    def verify(self, core, reads, writes):
        if self.machine.cores[core].running or self.host.transact(Command.READ_SNAPSHOT_EXT, core).payload != bytes(14):
            raise AssertionError(f"Core {core} did not halt cleanly")
        for kind, observed, expected in (("read", self.reads[core], set(reads)),
                                         ("write", self.writes[core], set(writes))):
            if observed != expected:
                raise AssertionError(f"Core {core} {kind} address mismatch: {sorted(observed ^ expected)}")
        actual = read_words(self.host, core, 0, WORDS)
        if actual != self.expected[core]:
            addr = next(i for i in range(WORDS) if actual[i] != self.expected[core][i])
            raise AssertionError(f"Core {core} data[{addr}]: {actual[addr]} != {self.expected[core][addr]}")
        used = self.reads[core] | self.writes[core]
        return {"program_words": len(self.programs[core]), "data_words_used": len(used),
                "data_words_free": WORDS - len(used), "last_data_address": max(used, default=None),
                "read_addresses": len(self.reads[core]), "written_addresses": len(self.writes[core]),
                "data_sha256": sha256(b"".join(w.to_bytes(2, "little") for w in actual)).hexdigest()}


def uart_burst(framing):
    n = uart.MAX_RECORDS
    tx = payload(n)
    rx = inverted(tx)
    trial = Transfer()
    trial.load(0, uart.tx_source(framing, BAUD), [n, *tx], pins=1)
    trial.load(1, uart.rx_source(framing, BAUD), [n])
    trial.expected[1][1:] = [*rx, 0, n]
    trial.start()
    # Independent, fractional RX clock. Score every TX cell and the final release.
    wire = bytearray([1]) + serial_bits(tx, framing)
    incoming = serial_bits(rx, framing)
    period = uart.bit_ticks(BAUD)
    end = 1 + period * len(wire)
    rx_end = period + 37 + (len(incoming) * uart.CLOCK_HZ + BAUD - 1) // BAUD
    for t in range(max(end, rx_end) + period):
        pos = (t - period - 37) * BAUD // uart.CLOCK_HZ
        level = incoming[pos] if 0 <= pos < len(incoming) else 1
        frame = trial.step(0xfd | (level << 1))
        active = 1 <= t < end
        if frame.oe != int(active) or frame.output != (wire[(t - 1) // period] if active else 0):
            raise AssertionError(f"UART {framing} output mismatch at {t}")
        if t >= end and not trial.machine.cores[1].running:
            break
    return {"bytes_each_way": n, "ticks": trial.machine.cycle,
            "tx": trial.verify(0, range(n + 1), []), "rx": trial.verify(1, [0], range(1, 256))}


def spi_burst(mode):
    n = spi.MAX_BYTES
    tx = payload(n)
    rx = inverted(tx)
    trial = Transfer()
    trial.load(0, spi.controller_source(mode, 50, 63, 57), [n, *tx], spi.SPI_OUTPUTS)
    trial.expected[0][1:] = [*rx, n]
    trial.peer()
    target = SpiTarget(mode, rx, 50, 63, 57)
    trial.start()
    sync = meta = 0
    for t in range(16 * n * 50 + 512):
        frame = trial.step(sync)
        sync, meta = meta, target.miso << 2
        target.observe(t, frame.output, frame.oe)
        if not trial.machine.cores[0].running:
            break
    if target.finish() != tx or frame.oe:
        raise AssertionError("SPI sent the wrong data or left outputs enabled")
    return {"bytes_each_way": n, "ticks": trial.machine.cycle,
            "controller": trial.verify(0, range(n + 1), range(1, 256)),
            "counter": trial.verify(1, range(255), [255])}


def i2c_burst():
    n = i2c.MAX_BYTES
    tx = payload(n)
    rx = inverted(tx)
    trial = Transfer()
    trial.load(0, i2c.controller_source(), [0x50, n, n, *tx], i2c.I2C_PINS, i2c.I2C_PINS)
    trial.expected[0][128:] = [*rx, n, n, 0]
    trial.peer()
    target = I2CTarget(0x50, rx, stretch_at=4, stretch_ticks=37)
    trial.start()
    sync = meta = lines = 3
    for t in range((2 * n + 2) * 1800 + 1500):
        frame = trial.step(0xfc | sync)
        sync, meta = meta, lines
        lines = target.step(t, frame.output, frame.oe)
        if not trial.machine.cores[0].running:
            break
    if (frame.oe or lines != 3 or target.addresses != [0xa0, 0xa1] or target.writes != tx
            or target.read_acks != [True] * (n - 1) + [False]):
        raise AssertionError("I2C address, payload, ACK pattern or bus release mismatch")
    return {"bytes_each_way": n, "ticks": trial.machine.cycle,
            "data_and_ack_clocks": check_clocks(target, n, n, 37),
            "controller": trial.verify(0, range(128), range(128, 256)),
            "counter": trial.verify(1, range(255), [255])}


def rejected(source, header, status, pins=0, open_drain=0, idle_high=False):
    """Write an invalid length directly, bypassing the demo's input checks."""
    trial = Transfer()
    trial.load(0, source, header, pins, open_drain)
    first = WORDS - len(status)
    trial.expected[0][first:] = status
    trial.start()
    for _ in range(128):
        frame = trial.step(0xff)
        if (frame.oe, frame.output) != (0, 0) and not (idle_high and (frame.oe, frame.output) == (1, 1)):
            raise AssertionError(f"Unexpected pin activity for {header}")
        if not trial.machine.cores[0].running:
            break
    if frame.oe:
        raise AssertionError("Outputs still enabled")
    trial.verify(0, range(len(header)), range(first, WORDS))


def rejected_counts():
    uart_counts = [0, uart.MAX_RECORDS + 1, 65535]
    spi_counts = [0, spi.MAX_BYTES + 1, 65535]
    high = i2c.MAX_BYTES + 1
    pairs = [[0, 0], [high, 1], [1, high], [65535, 1], [1, 65535]]
    for framing in uart.FORMATS:
        for count in uart_counts:
            rejected(uart.tx_source(framing, BAUD), [count], [], pins=1, idle_high=True)
            rejected(uart.rx_source(framing, BAUD), [count], [0, 0])
    for mode in range(4):
        for count in spi_counts:
            rejected(spi.controller_source(mode), [count], [0], spi.SPI_OUTPUTS)
    for tx, rx in pairs:
        rejected(i2c.controller_source(), [0x50, tx, rx], [0, 0, 5], i2c.I2C_PINS, i2c.I2C_PINS)
    total = 2 * len(uart.FORMATS) * len(uart_counts) + 4 * len(spi_counts) + len(pairs)
    return {"uart_tx_and_rx_each_format": uart_counts, "spi_each_mode": spi_counts,
            "i2c_tx_rx": pairs, "cases": total}


def report():
    geometry = capacity_plan()
    programs = program_capacity()
    if (not geometry["capacity_ok"] or geometry["cores"] != 2 or
            geometry["program_words_per_core"] != programs["words_per_core"] or
            geometry["data_words_per_core"] != WORDS):
        raise ValueError("Unexpected SRAM partition")
    return {
        "scope": "Assembled images and cycle model with binary host commands. No physical timing or hardware.",
        "geometry": {key: value for key, value in geometry.items() if key != "physical_feasibility"},
        "program_capacity": programs,
        "rejected_counts": rejected_counts(),
        "max_transfers": {
            "data_sha256_format": "All 256 data words in address order, little-endian unsigned 16-bit",
            "uart_baud": BAUD, "uart": {fmt: uart_burst(fmt) for fmt in uart.FORMATS},
            "spi_half_setup_hold_ticks": [50, 63, 57], "spi": {str(i): spi_burst(i) for i in range(4)},
            "i2c_stretch_ticks": 37, "i2c": i2c_burst(),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "reports/local/day24/capacity.json")
    path = parser.parse_args().output
    result = report()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"Capacity checks passed. Report saved to {path}")


if __name__ == "__main__":
    main()
