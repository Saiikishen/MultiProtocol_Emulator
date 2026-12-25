# Day 15 — 100 kHz I2C controller

Core 0 can now write to a seven-bit I2C address, read from it, or do both
without releasing the bus between transfers. The program fits in **158 of
256 instruction words** on one engine. It uses two open-drain GPIO lanes
and leaves the dedicated SPI host port available for programming and readback.

## Reproduce the register read

Run from the repository root with Python 3.11 or later.

```sh
python3 tools/run_i2c_demo.py --address 0x50 --tx 23 --reply a55a --stretch-ticks 37
```

The [demo](../tools/run_i2c_demo.py) sends a register pointer to an
independent [target model](../emulator/i2c_target.py). The target observes
the wires, decodes the address and returns two bytes. The controller ACKs
the first byte and NACKs the last. The host reads `00A5 005A` from data
words 128 and 129. Words 253–255 contain `0001 0002 0000`, meaning one
acknowledged write, two complete reads and a successful result.

| Model tick | Bus event |
| ---: | --- |
| 149 | START, address byte `A0` and write phase |
| 4,086 | Repeated START, address byte `A1` and read phase |
| 9,786 | STOP after the final NACK |
| 9,901 | HALT with both drivers released |

Ticks start at the first instruction fetch. Between START and STOP the
exchange takes 9,637 ticks, or 481.85 µs at 20 MHz. The five bytes use 45
data and ACK clocks. Each has 100 low and 100 high ticks except for the
fifth low phase, which the target extends to 137 ticks. The
[controller guide](../docs/i2c-controller.md) covers wiring, data layout,
loading, readback and the two extra SCL rises for repeated START and STOP.

## What happens on a fault

The [firmware](../firmware/i2c/controller.asm.in) records how many bytes
completed before a fault. A missing target returns code 1. Rejection of a
write byte returns code 2 and excludes it from the acknowledged count.
Both cases attempt STOP. An SCL timeout returns code 3 and retains the
first WAIT failure. A stuck SDA can return code 4. Invalid lengths or an
address wider than seven bits return code 5 before any START.

The default WAIT deadline is 256 ticks. The two input stages and WAIT
instruction timing leave 255 extra low ticks available to a target in
the ideal digital model.

| Stretch | Direct-core result |
| ---: | --- |
| 254 ticks | High sampled one tick early, transfer completes |
| 255 ticks | High sampled on the deadline, transfer completes |
| 256 ticks | Timeout captured, incomplete byte excluded |
| Held low | Controller releases both drivers and halts, previous ACK count retained |

A failed transfer can leave the peripheral midway through a byte. If SCL
returns while the firmware is releasing its pins, a STOP-like edge may
have too little setup time. Check the result code and bus idle state
before retrying. The controller cannot force a line high.

## Verification

| Local check | Result |
| --- | --- |
| Python | 189 passed, including 13 firmware and 8 independent target tests |
| Direct-core RTL | 431 cases, 428,374 clock edges and 1,285,122 comparisons passed |
| SRAM, host and controller faults | 10, 25 and 9 cases passed respectively |
| Wrapper RTL | All four pin tests passed, including a host-loaded I2C register read |
| Routed gate simulation | All four pin tests passed with the same simulated durations as RTL |
| Lint and bounded checks | Verilator and both ten-step Yosys checks passed |

The [firmware tests](../tests/test_i2c.py) fill both 125-byte buffers,
check command boundaries and inject errors during address, data, repeated
START, STOP and cleanup. Two sweeps exercise **all 47 SCL releases** in
the example. At each position, a 31-tick stretch meets a shorter 32-tick
WAIT deadline exactly. Holding SCL low instead must halt the engine with
the correct byte counts. The [target tests](../tests/test_i2c_target.py)
use synthetic wire traces independent of the controller. Nine
[direct-core cases](../test/core/README.md) verify pin state, SRAM and
failure records. The [wrapper tests](../test/README.md) use external pins
for programming, bus traffic and readback.

```sh
python3 -m unittest discover -s tests
python3 tools/run_memory_rtl.py
python3 tools/run_core_rtl.py
python3 tools/run_host_rtl.py
yosys -s test/core/mailbox_formal.ys
yosys -s test/core/snapshot_formal.ys
make -C test lint
make -C test
python3 -m cocotb_tools.check_results test/results.xml
```

The [verification report](../reports/day15_verification.json) records
the test counts, timings and input hashes. The local gate run reused the
[Day 12 post-fill netlist](../reports/day12_gds_repair.json) after matching
its SHA-256 digest. To repeat it, use Icarus 13, the matching CMOS5L PDK
and `python3 tools/run_routed_gates.py RUN_DIRECTORY --pdk-root PDK_ROOT`.
The cell and SRAM models are functional, with no SDF delays. Day 15 did
not run a new GDS build.

## Limits and next work

The target runs in the testbench. Stateful sensor firmware and measurements
of pull-up rise time and board loading remain open. The design assumes a
single controller. Fabrication RTL, the 8×4 footprint and timing constraints
are unchanged.

**[Day 16](Day16.md)** starts the independent timing monitor. Define the signals,
thresholds, phase rules and reporting latency. Use the I2C traces to check
that intentional START and STOP edges do not trigger data-phase alarms.
See the [remaining checklist](../docs/project-status.md).

AI assisted the code, tests and documentation. The host readback and
independent wire model check the controller's behavior.

[Previous day](Day14.md) · [Daily index](README.md)
