# Day 21 · Mailbox traffic under SPI control

29 December 2026

Both cores exchanged **2,048 ordered 16-bit words each way** while the
host queried them over SPI. Each response pulse arrived eight ticks
after the request, exactly on the monitor deadline. Stopping and
restarting core 1 preserved the final two queued words. Core 0 kept
driving its original 40-tick period throughout.

[Run the pin test](../test/README.md#stress-the-mailboxes-during-host-traffic) · [Stream results](../reports/day21_stream.json) · [Routed test](../reports/day21_routed_gates.json) · [Serial RTL results](../reports/day21_host.json)

## What ran on the two cores

The [core 0](../firmware/examples/stream_tx.asm) and
[core 1](../firmware/examples/stream_rx.asm) images each occupy 38
program words. START_BOTH aligns them. In every iteration both write
two words before either reads. They begin with different values and
add 257 modulo 65,536 for each new word. Each receiver checks both
words against its own expected sequence. A mismatch halts that engine.

| Tick within a pair | Mailbox action | GPIO action |
| ---: | --- | --- |
| 0 | Both FIFOs empty | Core 0 raises GPIO 0 |
| 2, 6 | Each sender fills its two slots | GPIO 0 stays high |
| 8 | Both queues full | GPIO 0 falls and core 1 raises GPIO 1 |
| 10 | Both receivers take the oldest word | GPIO 1 stays high |
| 18 | Each queue has one word left | Core 1 lowers GPIO 1 |
| 22 | Both receivers take the second word | Both pins low |
| 40 | Next pair begins | GPIO 0 rises again |

At a simulated 20 MHz the 1,024 pairs take **40,960 ticks or 2.048 ms**.
That gives **1 million words per second per direction** during the
steady stream. The measurement excludes the SPI upload and the restart
sequence. The two GPIO markers follow the instruction schedule. Their
zero observed jitter measures alignment between the programs. It
does not measure the latency of an external device reacting to a pin.

## What the host and monitor saw

The [wrapper test](../test/concurrent_stress.py) made 36 host requests.
Five completed during the steady stream. Two STATUS replies matched
the expected phase, PC, pin state and ownership at their timestamps.
The host received CORE_RUNNING when it tried to read active SRAM and
clear active queues. READ_MONITOR returned an empty armed slot.

The bench feeds the two driven pins back to the inputs. The monitor
checks GPIO 0 high for exactly eight ticks and GPIO 1 rising exactly
eight ticks after GPIO 0 rises. The response at the deadline wins.
After pair 1,024, core 1 waits on an inactive GPIO 7 instead. The next
request has no response.

| Relative tick | Observation |
| ---: | --- |
| 40,960 | First unanswered request. Core 0 starts sending the final pair. |
| 40,963 | The monitor consumes the synchronized request edge. |
| 40,971 | MISSING at timestamp 204,757. Both engines are running. Core 0 is sleeping at PC 31 and core 1 is waiting at PC 26. Queue depths are (2, 0). |
| 49,029 | STOP releases GPIO 1. The host cannot assign core 0's GPIO to the stopped peer. Both words remain queued. |
| 69,012 | Core 1 restarts at PC 28, drains `0x0031` then `0x0132` and halts. The saved monitor record is unchanged. |
| 95,351 | The host stops core 0. All outputs release and both core snapshots are empty. |

The host read the last regular pair from each core and both retained
words from core 1. The [cycle replay](../tools/check_stream.py) used
the observed control edges and independently checked the expected
contents of both FIFOs on every stream tick, **81,920 model checks**.
The pin tests use only external ports. They observe the firmware's
error response, final RAM values, queue counts and GPIO waveforms.

## Rollover during a live read

The [integrated RTL bench](../test/host/README.md#deadlines-across-timestamp-wrap)
exercises four additional cases. Each seeds the shared counter once
near rollover, then lets it increment normally through zero. With
a STATUS reply in progress, both cores and the monitor reach their
deadlines together. A one-tick-late input caused a timeout and MISSING
at `0xffffffff`, zero and one. An on-time response at zero prevented
MISSING. The frozen STATUS reply still held the earlier WAIT state.

These tests use an RTL counter seed and internal probes. The wrapper
runs start at reset and reach the missing response without a timestamp
wrap. Two [model replays](../tests/test_stream_stress.py) separately
put rollover at the second enqueue into both FIFOs and at the missed
response deadline.

## Verification notes

The first comparison found a one-tick offset in the stop sequence.
The host began a new SPI request on a rising sampling edge. Moving
that launch to the falling edge and bounding each control transition
between request and reply gave matching GPIO and enable traces across
**95,354 ticks** in the cycle model, RTL and functional routed simulation.
The count includes two initial low ticks and the final release.

In isolated copies, swapping each pair sent by core 0 broke the first
STATUS check, and changing a captured timestamp from zero to one
failed monitor readback. The unmodified tests passed again.
AI assisted with firmware, test design, checking results and writing.

The regression passed 249 Python tests, 431 core RTL cases, 154 timing
cases, 61 SPI host scenarios and nine controller fault cases. Lint,
the four standard wrapper tests and the [WAIT benchmark](Day20.md)
passed as well. The [ten-step formal checks](../test/core/README.md)
passed for mailbox order, core snapshots and monitor records.

The simulation used the [existing Day 18 route](../reports/day18_gds_repair.json).
The chip RTL and constraints are unchanged. No SDF, board measurements
or new physical sign-off are included.

**Next experiment.** Collide new faults with acknowledgment, delay
record inspection, and test whether a frozen SPI reply preserves the
original failure throughout recovery.

[Previous day](Day20.md) · [Daily index](README.md) · [Next day](Day22.md)
