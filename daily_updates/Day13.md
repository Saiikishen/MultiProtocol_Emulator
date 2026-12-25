# Day 13 — Full-duplex UART and error recovery

Core 0 sent five bytes on GPIO 0 while core 1 received five different bytes
on GPIO 1. During the second receive frame, the external sender inverted
parity. The host read STATUS while reception was still active, then fetched
the completed records over SPI. The next three bytes arrived cleanly.

**The transmit waveform matched the isolated run on all 9,744 driven
ticks.** Both the wrapper RTL and the local Day 12 post-fill gate netlist
passed this test. No fabrication RTL, clock constraint or placement changed.

## What the host saw

| Byte position | Core 0 sent | External sender supplied | RX record | Interpretation |
| ---: | ---: | ---: | ---: | --- |
| 1 | 00 | 93 | 0093 | Valid |
| 2 | FF | 00 | 0100 | Byte retained, parity error |
| 3 | A5 | E7 | 00E7 | Valid |
| 4 | 13 | 42 | 0042 | Valid |
| 5 | 81 | FF | 00FF | Valid |

All entries other than positions are hexadecimal. RX data words 254 and
255 reported zero false starts and five complete records. Neither core
captured a hardware failure. Parity and framing flags belong to individual
RX records. A missing start or sustained low line instead causes a bounded
WAIT timeout and a first-failure record.

At 20 MHz the nearest divider for 115,200 baud is 174 ticks. In 8E1 each
frame has a start bit, eight data bits, even parity and one stop bit.
One idle bit plus five frames gives 56 × 174 = 9,744 ticks, or 487.2 µs.
The test also requires GPIO 0 to release on the following tick.

## Run the demonstration

```sh
python3 tools/run_uart_demo.py --framing 8E1 --baud 115200
```

The [D1 runner](../tools/run_uart_demo.py) exports per-core assembly,
program and data images, and a small JSON trace under `reports/local/uart/`.
It runs TX alone, RX alone and both together through the host model.
The default model run uses clean input. Fault injection in the table
above comes from the separate [SPI pin test](../test/test.py).

The [UART guide](../docs/uart.md) describes the three formats, selectable
rates, burst limits, register layout, clock offsets and recovery behavior.
The largest programs use 31 of 256 TX instruction slots and 55 of 256 RX
slots. Each burst supports 1–253 bytes per direction. The loader now tests
images larger than a single eight-word SPI request.

## Local verification

| Check | Result |
| --- | --- |
| Model | All 27 combinations of three formats, three rates and three RX clock offsets passed. Tests include a 253-record burst, false starts, bad parity, bad stops and missing traffic. |
| Direct dual-core RTL | 418 cases across 363,324 clock edges with 1,089,972 comparisons. Three new cases cover 8N1, 8E1 and 8N2 at 174 ticks per bit. |
| External pins | Mailbox and UART tests passed on both RTL and the local post-fill netlist. The UART test exercises 8E1. |
| Existing regressions | 157 Python tests, 10 memory cases, 25 host cases, 9 controller fault cases and project lint passed. |
| Bounded checks | Ten-step FIFO and snapshot assertions passed. The solver also reached the requested simultaneous transfers and record replacement. |

The [verification report](../reports/day13_verification.json) records the
source and netlist hashes. The [Day 12 physical build](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/51239594643)
remains the GDS reference. The local gate simulation used functional cell
models without SDF. Board timing, noise tolerance and silicon operation
remain unmeasured.

### Reproduce the checks

Use the [Linux simulation environment](../test/README.md) with Yosys and
the pinned SRAM models. Run from the repository root.

```sh
python3 -m unittest discover -s tests
make -C test lint
python3 tools/run_memory_rtl.py
python3 tools/run_core_rtl.py
python3 tools/run_host_rtl.py
yosys -s test/core/mailbox_formal.ys
yosys -s test/core/snapshot_formal.ys
make -C test
python3 -m cocotb_tools.check_results test/results.xml
```

For the gate check, point `python3 tools/run_routed_gates.py RUN_DIRECTORY
--pdk-root PDK_ROOT` at a matching LibreLane run with the post-fill netlist
and its state file. The checker requires both named tests to pass exactly
once. A missing test, skipped test or failed test rejects the run.

## Modbus preparation and remaining work

The [independent Modbus CRC reference](../docs/modbus-crc.md) checks the
firmware against five fixed wire frames, rejects reversed CRC bytes and
detects all 64 single-bit corruptions of the read example. The request
`01 03 00 00 00 0A` ends with `C5 CD`. RTU gap timing, the register map,
exception handling and an autonomous server remain open.

The [Day 14 follow-up](Day14.md) implements programmable SPI controller
firmware on the GPIO lanes, separate from the loader. The independent timing monitor
and its own failure record also remain on the [checklist](../docs/project-status.md).

AI assisted implementation and documentation. Verification used independent
wire expectations, direct CPU comparisons, SPI readback, functional gate
simulation and fixed CRC vectors.
