# Mailbox latency and sustained transfer rates

**A full FIFO can be harmless.** In the [Day 21 stream](../daily_updates/Day21.md)
each FIFO was full for 4,096 ticks, yet no SEND had to wait. A sender
blocks only when it tries to add a word while both slots are occupied.
With unequal rates a single SEND waited as long as 18 ticks in the
period sweep. The same run accumulated 3,532 ticks of sender blocking.

[Results](../reports/day28_mailbox_timing.json) · [Programs and measurements](../tools/mailbox_timing.py) · [RTL bench](../test/core/tb_mailbox_timing.v) · [Deadline tests](../tests/test_mailbox_timing.py)

## How fast can each workload run?

At 20 MHz a tick is 50 ns. Each result below counts **16-bit words
delivered per second in each active direction**. Both directions run
simultaneously except in the one-way row. Each active direction delivered
2,048 words. The last column measures the interval between consecutive
deliveries, including gaps for loop control.

| Workload | Words/s per direction | SEND issue to RECV, ticks | Delivery gaps, ticks |
| --- | ---: | ---: | ---: |
| Day 21 order checks, GPIO and RAM stores | 1,000,000 | 8–16 | 12–28 |
| One way, repeating four values | 9,696,970 | 1 | 2–6 |
| Full duplex, repeating four values | 4,923,077 | 2 | 4–8 |
| Core 1 takes four extra ticks per exchange, 0 to 1 | 2,480,620 | 2–7 | 8–12 |
| Same run, 1 to 0 | 2,480,620 | 1–2 | 7–12 |

The first case uses the original [sender](../firmware/examples/stream_tx.asm)
and [receiver](../firmware/examples/stream_rx.asm) through the final
iteration. At PC 26 a HALT replaces the start of the separate host
restart experiment. Both programs still check their peer's changing
payload and write it to memory. The first GPIO rise is tick 14 relative
to START_BOTH. Sends must occur 2 and 6 ticks later, receives 10 and 22
ticks later. This exact schedule repeats every 40 ticks for 1,024 pairs.

For the faster rows, the [generator](../tools/mailbox_timing.py) preloads
four values, unrolls 64 words per block and repeats 32 blocks. One-way
delivery takes two ticks per word within a block. A duplex exchange
takes four ticks, plus any deliberate peer delay. Each block adds four
ticks for counter update and branch. The measured rate excludes the
first block and runs from the last receive of that block to the last
receive of the final block. For example, 1,984 duplex words over
8,060 ticks give 4,923,077 words/s in each direction. These loops
exercise FIFO bandwidth with a repeating pattern. They omit the Day 21
data checks, stores and GPIO markers. The testbench checks the payload.

## When does queuing begin?

A separate one-way test sends 256 changing words with 32-tick timeouts.
Each core checks its timeout flag after every operation and halts on
failure. Four nominal sender periods crossed with four receiver periods
give 16 schedules. The table shows selected rows. Each 32-word block
adds four loop ticks. All rows delivered every word.

| Producer / consumer period in ticks | Words/s | Total SEND wait | Total RECV wait | Longest SEND wait | Longest issue to delivery |
| --- | ---: | ---: | ---: | ---: | ---: |
| 6 / 6 | 3,265,306 | 0 | 1 | 0 | 1 |
| 6 / 8 | 2,461,538 | 496 | 1 | 6 | 21 |
| 6 / 12 | 1,649,485 | 1,508 | 1 | 10 | 33 |
| 6 / 20 | 993,789 | 3,532 | 1 | 18 | 57 |
| 20 / 6 | 993,789 | 0 | 3,571 | 0 | 1 |

The last four columns are ticks over the complete run. The rate uses
224 words after the first block. At 6 / 20, the longest issue-to-delivery
delay was 2.85 µs. The longest time **after acceptance** was 43 ticks.
The longest SEND wait and longest queue residence need not belong to
the same word. Adding their maxima would overstate this measurement.
At 20 / 6 the throughput was the same but the receiver spent 3,571 ticks
waiting for input. Throughput alone cannot distinguish the two cases.

## How much startup skew can a timeout tolerate?

The two directions have separate two-entry FIFOs. Readiness comes
from the state before the rising edge. With an eight-tick deadline,
the 34 startup tests delayed one side at a time in one-tick steps.
The other side attempted its first operation at tick 8. Both programs
normally issue every six ticks for one 32-word block.

| Delayed side | Last working delay | First failing delay | Reason |
| --- | ---: | ---: | --- |
| Sender, swept 0–10 | 7 | 8 | A send at 15 becomes visible to the waiting receiver at its deadline of 16. A send at 16 arrives too late. |
| Receiver, swept 0–22 | 19 | 20 | The third send issues at 20 with the FIFO full. A pop at 27 frees space at the deadline of 28. A pop at 28 arrives too late. |

Waiting on both cores can end without delivering anything. In
`both_full`, each core accepts two outgoing words, then waits on a
third SEND before attempting a receive. Both time out at tick 24 and
halt. Two words remain queued in each direction. A bounded wait gives
firmware a decision point. Useful progress still requires a servicing
policy. The [checklist](project-status.md#performance-and-overload-verification)
tracks this separately.

## Verification and rerun

Use the [regression environment](regression.md). The first command
uses the cached SRAM models. Omit `--offline` for an initial fetch.

```sh
python3 tools/mailbox_timing.py --offline
cmp reports/day28_mailbox_timing.json reports/local/day28/mailbox.json
python3 -m unittest discover -s tests -p 'test_mailbox_timing*.py'
```

For a Python-only run use `--model-only --output reports/local/day28/model.json`.
The report labels its scope and records zero RTL checks. In the full
run, `mailbox-rtl/mailbox_cases.txt` and `mailbox-rtl/mailbox.log` next to
the report contain the assembled images and all observed events.

1. The cycle model logs issue and retirement ticks. An independent
   calculation checks when each transfer first becomes eligible. Read
   number i needs write i to have completed on an earlier edge. Write
   number i needs read i−2 to have completed, with two free slots at
   reset. A transfer eligible on the deadline wins.
2. The direct RTL bench loads both functional SRAMs, issues START_BOTH
   at tick 0, watches actual FIFO push and pop signals and checks receive
   writeback. It rejects empty bypass and full replacement. A separate
   counter for each direction must match the hardware on every tick.
3. Across 55 cases the [runner](../tools/mailbox_timing_rtl.py) observed
   38,802 events and the bench performed 271,692 count comparisons.
   Event order, tick, core, data, timeout and HALT must agree. Accepted
   words must equal deliveries followed by any retained contents in order.

The direct bench uses internal probes, synchronized inputs held low and
no SPI traffic. The [wrapper test](host-timing.md) measures simultaneous
host traffic using an externally visible exchange loop. All rates are
finite-window measurements of the listed programs. Arbitrary firmware
can delay service indefinitely. No physical maximum or guarantee for
unobserved workloads follows from these runs.
