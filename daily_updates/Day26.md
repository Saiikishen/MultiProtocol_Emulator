# Day 26 · Who can drive a pin, and how long can a core wait?

31 December 2026

**Both cores kept exclusive control of their output lanes in a 12-step
formal check.** A separate proof checked the wait counter for every 16-bit
timeout value. In 32 direct simulations, a ready event on the deadline
succeeded, a late event timed out and an accepted STOP canceled the
transfer even when the event arrived on that edge.

[Proofs and rerun commands](../docs/formal-checks.md) · [Wait results](../reports/day26_wait_bounds.json) · [Full regression](../reports/day26_regression.json)

## Two traces from the solver

A passing assertion can tell us little if the relevant state is impossible
to reach. Each [harness](../tools/check_formal.py) therefore also needs a
trace from reset that exercises a particular case. These observations come
from the local Yosys 0.33 run. Other valid traces can use different inputs.

| Step | [Ownership trace](../test/core/ownership_formal.v) |
| --- | --- |
| 3 | Core 0 requests GPIO 7 as open drain. |
| 7 | Core 1 requests GPIO 3. |
| 8 | Core 1 tries to claim GPIO 7 as well. Its proposed mask is `0x80`. |
| 9 | The controller reports an error. The two masks remain `0x80` and `0x08`. |
| 12 | Both cores drive their own lanes. GPIO 7 is low and GPIO 3 is high. |

| Step | [Receive trace](../test/core/wait_formal.v) |
| --- | --- |
| 7 | RECV executes with no word available. |
| 8 | The core waits with two samples left. |
| 9 | The FIFO supplies a word on the final sample. The core pops it once. |
| 10 | The counter is zero and the core is in FETCH with result EVENT. |

## Why check two steps and also run a long simulation?

The wait proof compares the state on either side of one edge. It checks
that a blocked instruction loads its timeout, holds its operand and uses
one sample per tick. The last sample resolves the instruction. A separate
[RTL simulation](../test/core/tb_wait_bounds.v) follows the entire countdown
from `0xffff0001` to timestamp zero. At the maximum timeout, even a one-tick
error would change which sample wins.

| Cases | EVENT | TIMEOUT | STOP | Total |
| --- | ---: | ---: | ---: | ---: |
| Zero timeout | 4 | 8 | 0 | 12 |
| 65,535 ticks | 8 | 8 | 4 | 20 |

The [runner](../tools/run_formal.py) made two temporary copies of the RTL.
It removed the conflict check for GPIO 0 from one copy and changed the
expiration comparison from one sample to two in the other. The solver
found an assertion failure in each. All five original harnesses passed
their assertions and produced the required traces.

## Limits and next step

The [local regression](../reports/day26_regression.json) passed 279 Python
tests, nine wrapper pin tests and five formal harnesses with 41 assertions.
The ten monitor comparisons matched across 68,278 samples. All three
deliberately broken pin simulations and both altered RTL copies produced
their expected failures.

The ownership proof includes both production cores and memory adapters,
with arbitrary SRAM output words. The wait proof checks a valid issue
or pending operation. The simulation uses scripted inputs and FIFO counts.
These checks leave physical timing, asynchronous input margins and board
behavior open. Production RTL and firmware are unchanged.

AI assisted with the harnesses and tests. We checked the results against
the [ISA contract](../docs/isa-v0.1.md#wait-and-delay-boundaries), independent
tick expectations, reachable examples and deliberately broken RTL.

[Day 27](Day27.md) reviews clock, I/O and SRAM timing constraints, corner mapping and warnings.

[Previous day](Day25.md) · [Daily index](README.md)
