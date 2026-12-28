# Day 19 · Does monitoring change the bus?

28 December 2026

The I2C read returned the correct bytes even when SCL stayed low one
tick too long. The monitor accepted **130 ticks** and flagged **131**.
When the target withheld the clock altogether, the core and monitor
independently recorded the same timeout tick.

[Pin tests](../test/test.py) · [Reproduction](../test/README.md#compare-monitor-observations-across-rtl-and-gates) · [Results and checksums](../reports/day19_monitor_isolation.json)

## Ten comparisons at 20 MHz

For each workload the [pin host](../docs/host-interface.md) runs the same
firmware twice, first with the monitor disarmed and then armed. The bench
restores data and overwrites result slots between runs. It checks every
output byte, output enable and observed input sample, then reads the
24-byte monitor response over the separate host SPI port.

| Workload | Pairs | Samples per pair | Expected armed response |
| --- | ---: | ---: | --- |
| Duplex UART, 8E1 | 1 | 9,744 | WIDTH on the 174-tick RX start bit |
| GPIO SPI, modes 0–3 | 4 | 2,570 each | WIDTH on each 2,470-tick select pulse |
| I2C, 29 extra ticks | 1 | 11,312 | Empty at 129 ticks low |
| I2C, 30 extra ticks | 1 | 11,313 | Empty at 130 ticks low |
| I2C, 31 extra ticks | 1 | 11,314 | WIDTH at 131 ticks low |
| I2C, 37 extra ticks | 1 | 11,320 | WIDTH at 137 ticks low |
| I2C, fifth rise withheld | 1 | 2,995 | MISSING at the 355-tick deadline |

All **68,278 paired samples** matched in RTL and again on the post-fill
netlist. The [comparison tool](../tools/compare_monitor_pins.py) also
matched the trace hashes and complete replies across both simulations.
Each pair counts a given tick once. The four default pin tests, 235 Python
tests and Verilator lint passed locally.

## What makes each comparison meaningful?

**UART.** Drive the first received byte `93` hex. Its first data bit is
high, so the start pulse lasts exactly one bit. A deliberately tight
173-tick limit makes that pulse trigger the monitor. The sender changes
RX 7 ns after a falling clock edge. An initial falling-edge observation
predicted the timestamp one tick late. Sampling RX at the next rising
edge aligns it with the [input pipeline](../docs/monitor-integration.md#which-clock-edge-is-recorded).
The receiver still flags the injected parity error on byte two and
decodes the next three bytes correctly. Transmission also matches a
separate run with the receiver stopped.

**SPI.** The simulated peripheral returns the driven CS, MOSI and SCK
levels to the chip’s input pins alongside MISO. At 200 kHz the duration
from selection to deselection is `63 + 47 × 50 + 57 = 2,470` ticks.
Set the limit to 2,469. The saved record must identify the trailing
guard in each mode. Both UART and SPI check the launch delay as well
as the waveform so aligning the traces cannot hide a late start.

**I2C.** Keep the firmware WAIT timeout at 256 ticks and the legal SCL
low range at 100–130. Vary only the fifth low interval. Every completed
register read returns `a5 5a`. The 137-tick case reproduces the
[Day 18 record](../reports/day18_routed_gates.json) at tick 326,500.

## Two independent paths to the same timeout

Take the fifth SCL fall as tick zero. The simulated target keeps SCL
low even after the controller releases it.

| Observer | Timing from the falling edge | Result |
| --- | --- | --- |
| Core 0 | Release at +100, enter WAIT at +102, wait 256 ticks | WAIT_TIMEOUT at +358, PC 77 |
| Monitor | Consume synchronized fall at +3, wait 355 ticks | MISSING at +358, PC 77 |

Both records contain timestamp **858,406**. The controller releases both
outputs at +470 and the target still holds SCL low. Receive slots stay
untouched, the program reports status 3 and clearing the monitor leaves
the core record intact. External bus recovery remains untested.

## Checks on the tests

In separate RTL copies, raising the UART limit to 174 moved the first
violation to a later 348-tick pulse. Lowering the I2C limit to 129 made
the 130-tick case fail. The bench rejected both changes for the expected
reason. The [editable exercises](../test/README.md#try-a-different-protocol-without-changing-rtl)
also passed in RTL, including the 100 kHz SPI variant and the four-instruction
request and acknowledgment example.

The routed simulations reused the [Day 18 layout](../reports/day18_gds_repair.json)
and its two SRAMs. The hardware, timing constraints and protocol firmware
are unchanged. These are digital, functional tests without SDF or board
measurements. The new tests still need a run on the submission revision.
AI assisted test development, inspection of results and documentation.

**Next experiment.** Compare native WAIT against a firmware polling loop
under identical input schedules. Measure code size, detection latency,
deadline behavior and missed events.

[Previous day](Day18.md) · [Daily index](README.md) · [Next day](Day20.md)
