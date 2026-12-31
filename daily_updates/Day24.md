# Day 24 · How much memory do the protocols use?

30 December 2026

**Keep the existing 256 instructions and 256 data words per core.**
All three protocols fit. The largest program leaves room for 98 more
instructions. At maximum transfer size, the receive side of UART and
both bus controllers use every data word. A longer transfer needs a
different way to store or refill the payload.

[Memory layout and rerun commands](../docs/memory-plan.md#day-24-transfer-limits) · [Model results](../reports/day24_capacity.json) · [RTL results](../reports/day24_capacity_rtl.json) · [Regression](../reports/day24_regression.json)

## Where the last word goes

| Workload | Largest program | Data words used | Word 255 |
| --- | ---: | ---: | --- |
| UART transmit, 253 bytes | 31 | 254 | Unused |
| UART receive, 253 records | 55 | 256 | Completed record count |
| SPI, 254 bytes each way | 56 | 256 | Completed byte count |
| I2C, 125 bytes each way | 158 | 256 | Result code |
| Bit counter, 254 bytes | 18 | 256 | Number of set bits |

Each UART direction has its own core. SPI overwrites each transmitted byte
with the received byte in the same slot. I2C keeps the two buffers separate
so the host can read both after the transfer. The hardware gives each core
a private SRAM with fixed program and data address ranges.

## What we tested

The [assembler sweep](../tools/program_capacity.py) checked 79 profiles.
The [model](../tools/check_capacity.py) ran eight maximum transfers at
20 MHz. It exercised UART 8N1, 8E1 and 8N2 at 115200 baud, all four SPI
modes and an I2C repeated START with 37 ticks of clock stretching. While
SPI or I2C ran, the second core processed a full bit-count buffer.

The tests checked pin activity, load and store addresses, counters and
every data word after halt. All 35 invalid header cases stopped before a
payload access. Separate [scoreboard tests](../tests/test_capacity.py)
confirmed that an unexpected same-value store or a corrupted unused
word causes a failure.

The [RTL bench](../test/core/tb_capacity.v) ran seven cases using the
pinned IHP functional SRAM models. UART 8E1 loopback, SPI mode 0 with an
inverted reply and a combined I2C write and read completed at their limits.
Requests for 254 UART records, 255 SPI bytes or 126 bytes in either I2C
direction stopped within 59 ticks without starting a transfer.
Every uploaded instruction and all 256 data words on each active core
matched after halt.

## Full regression

The [local run](../reports/day24_regression.json) passed 263 Python tests,
eight wrapper pin tests and three ten-step formal checks. It reproduced
both capacity reports byte for byte. All ten monitor comparisons matched
across 68,278 pin samples. The three deliberately broken simulations
failed for their expected reasons. The [firmware and seed manifest](../reports/day23_manifest.json)
remained unchanged.

## Scope and next step

The tests use simulated peers. The maximum-length RTL checks drive the
cores directly and bypass the serial host and input synchronizers.
The [full regression](../docs/regression.md) exercises those interfaces
separately. Day 24 leaves the firmware and production RTL unchanged.
There were no new gate-level, physical timing or board measurements.

Gate 1 is complete. Next, implement an SPI host driver and document how
to load, start, diagnose and safely reload a program.

[Previous day](Day23.md) · [Daily index](README.md) · [Next day](Day25.md)
