# Day 20 · Which short pulses does polling miss?

28 December 2026

**Native WAIT caught all 64 one-tick pulses.** The counted loop caught
8 and the unrolled code caught 16. All three drove the result four
ticks after a successful sample. The difference came from the gaps
between samples.

[Programs](../emulator/wait_benchmark.py) · [Measurements](../reports/day20_wait_benchmark.json) · [Reproduce the tests](../test/README.md#compare-wait-and-polling) · [Routed run](../reports/day20_routed_gates.json)

## One deadline, three programs

Core 0 watches GPIO 7 for HIGH. On GPIO 0 it enables a high output for
a hit or a low output for timeout. The first sample defines tick 0.
Each program gets its final chance at tick 64, inclusive. The tables
use a simulated 20 MHz clock, or 50 ns per tick.

| Program | Standalone words | First sample from first FETCH | Sample interval | Hits at widths 1 / 2 / 4 / 8 ticks |
| --- | ---: | ---: | ---: | ---: |
| WAIT and JEV | 6 | 1 tick | 1 tick | 64 / 64 / 64 / 64 |
| Counted polling | 10 | 5 ticks | 8 ticks | 8 / 16 / 32 / 64 |
| Unrolled polling | 39 | 3 ticks | 4 ticks | 16 / 32 / 64 / 64 |

Each column of hit counts covers 64 onsets from 0 through 63.
The programs include setup, both result paths and HALT. Each word is
32 bits. The counted loop initializes a nine-sample counter and
decrements it after each miss. Unrolling uses 17 copies of the same
two instructions. Both polling programs exploit the zero-extended
input byte. The unsigned comparison `127 < input` tests bit 7 even
while lower bits change. Other pin choices may need different code.

## Time from synchronized input to response

The eight-tick pulses let every method detect every event. Jitter is
the maximum latency minus the minimum across these 64 onsets. The
[full report](../reports/day20_wait_benchmark.json) separates misses
from hit-only latency at each width.

| Program | Detection delay | GPIO 0 response | Mean response | Peak-to-peak jitter |
| --- | ---: | ---: | ---: | ---: |
| WAIT | 0 ticks | 4 ticks | 4 ticks | 0 ticks |
| Counted | 0–7 ticks | 4–11 ticks | 7.5 ticks | 7 ticks |
| Unrolled | 0–3 ticks | 4–7 ticks | 5.5 ticks | 3 ticks |

For example, a pulse starting at tick 1 and lasting eight ticks produced
a response at tick 5 with WAIT, tick 8 with unrolled code and tick 12
with the counter. If it lasted only one tick, both polling programs
missed it.

Three separate trials tested the boundary. All methods accepted a
one-tick pulse at **64** and drove HIGH at **68**. All rejected a pulse
starting at **65** and timed out with no input. The last sample was
always at 64 in these three trials. WAIT and unrolled polling drove LOW
at 68. The counted loop also executed its decrement and loop branch,
so it drove LOW at 72. Only WAIT generated a hardware timeout record.
After both timeouts the host checked the retained cause, pins and PC 4
in the batch image. It acknowledged the record before restarting.

## What the tests checked

The [model runner](../tools/run_wait_benchmark.py) inspected the
standalone programs at instruction level. It checked each sample
against an independently calculated schedule. For the [pin test](../test/benchmark_wait.py),
the host uploaded a batch version over SPI. Seven extra words per
program provide a repeat loop, a marker and output release. The marker
on GPIO 1 precedes the first sample by four ticks. Driving the external
input on the falling edge after tick T makes it available to the core
at rising edge T+3 under this digital model. Pin comparisons use the
scheduled stimulus and observed output enables and values.

Each program ran 259 trials alone and again alongside a three-word
program on core 1 driving GPIO 2 every six ticks. Across the **1,554
trials** the active peer changed no core 0 result or response tick.
The [Day 13 UART test](Day13.md) also matched all 9,744 transmit ticks
during concurrent reception. Separately, [Day 19](Day19.md) measured
no bus changes in 68,278 paired samples with the monitor enabled.
The [matched area comparison](../docs/monitor-integration.md#mapped-cost)
measured 9.1376% more standard-cell area for monitor integration
including host control. It does not isolate the area cost of WAIT.

All six traces matched the model in wrapper RTL and on the local
[post-fill netlist](../reports/day20_routed_gates.json). Each view
covered **94,470 pin ticks** across the six batches. The netlist and
five cell and SRAM model hashes match the [Day 18 run](../reports/day18_routed_gates.json).
Both simulations used functional models without delay annotation.
Lint, 242 Python tests, 431 direct core cases with 1,285,122 checks,
154 timing-rule cases and the four standard RTL wrapper tests passed
locally.

In a separate RTL run, reducing only the firmware deadline to 63
made the pin check fail at trace tick 12,231. The timeout output
enabled one tick early in the deadline trial. The healthy run passed
again. [Unit tests](../tests/test_wait_benchmark.py) also inject a
delayed response, a corrupted peer bit and incomplete logs.

These results cover synchronized digital inputs. They establish no
minimum physical pulse width, pad timing, metastability margin or power
savings. The design RTL and timing constraints are unchanged. AI
assisted with program generation, testing, result analysis and writing.

**Next experiment.** Exercise host traffic, both cores and the monitor
together. Check mailbox order, pin ownership, deadlines, stop and
restart behavior, and timestamp wrap under load.

[Previous day](Day19.md) · [Daily index](README.md) · [Next day](Day21.md)
