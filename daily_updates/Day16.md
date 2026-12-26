# Day 16 — Independent timing rules

**A successful read can still take longer than the timing budget.** With a
configured limit of 130 ticks, the [Day 15 I2C controller](Day15.md) accepted
a 131-tick SCL low phase and read both bytes correctly. The new detector
flagged the extra tick. At 20 MHz that difference is 50 ns.

The [detector](../src/mpe_timing_rules.v) runs in standalone RTL simulation.
It emits a three-bit mask after each sampling edge. The first-violation
record, host commands and chip-level integration are still ahead.

## What we built

| Rule | What starts it | What we check |
| --- | --- | --- |
| WIDTH | A enters the selected level | Duration when A leaves that level |
| WINDOW | A enters the selected level | Time to the first matching edge on B |
| MISSING | A enters the selected level | Absence of a response at the deadline |

The [rule contract](../docs/timing-monitor.md) specifies two selectable
GPIO inputs, inclusive 16-bit bounds, counters that saturate at 65,536,
arming and disarming, deadline ties, and simultaneous hits. The detector
registers each result on the deciding sample with no extra clock edge.
The first armed sample establishes a baseline.

In I2C mode, A is SCL and B is SDA. Data windows end when SCL rises.
A repeated bit needs no SDA edge. The missing-event rule watches the
return of SCL. Separate tests observed all 33 SDA changes during clock
low and excluded START, repeated START and STOP on the example trace.

## Reproduce the experiment

Run from the repository root. The demo needs Python 3.11 or later. The
RTL comparison also uses Icarus Verilog, vvp and Yosys.

```sh
python3 tools/run_monitor_demo.py
python3 tools/run_timing_rules.py
python3 -m unittest discover -s tests
```

The [demo](../tools/run_monitor_demo.py) runs a register read at address
`0x50`. The independent target stretches the fifth SCL pulse. With the
monitor attached to the synchronized digital inputs, the model produced
the same pin trace and controller results as the baseline in all seven runs.

| SCL low ticks | Host result | Detector |
| ---: | --- | --- |
| 100 | Read A5 5A | Clear |
| 129 | Read A5 5A | Clear |
| 130 | Read A5 5A | Clear |
| 131 | Read A5 5A | WIDTH at tick 1,183 |
| 137 | Read A5 5A | WIDTH at tick 1,189 |
| 355 | Read A5 5A | WIDTH at tick 1,407 |
| Held low | Code 3, WAIT_TIMEOUT | MISSING at tick 1,407 |

A rising edge at exactly 355 ticks satisfies the clock deadline. The width
limit still catches the long pulse. With no rise, both the monitor and
firmware detect the missed deadline on the same sample. The 130-tick limit
is a chosen experiment setting.

## Verification

| Local check | Result |
| --- | --- |
| Python suite | 202 passed, including 13 new timing tests |
| Standalone detector | 149 cases, 228,504 clock samples including resets, zero mismatches |
| Intentional negative test | Testbench rejected an incorrect expected hit on reset |
| Generic Yosys synthesis | 778 generic cells including 90 flip-flops |
| Existing two-core RTL | 431 cases, 428,374 edges and 1,285,122 comparisons passed |
| Existing memory, host and controller fault cases | 10, 25 and 9 passed respectively |
| Lint and bounded checks | Detector and wrapper lint passed. Ten-step mailbox and core snapshot checks passed. |

The [RTL runner](../tools/run_timing_rules.py) compares the Verilog counters
against [Python cycle indices](../emulator/timing_monitor.py). It uses 12
directed cases, seven I2C replays, two I2C phase checks and 128 seeded
traces. The [boundary tests](../tests/test_timing_monitor.py) also exercise
all 56 ordered GPIO pairs and both edge polarities. The
[verification report](../reports/day16_verification.json) records the
source hashes, observations and regression counts.

## Limits and next step

The detector is outside the [fabrication manifest](../info.yaml). Generic
cell counts do not establish mapped area or physical timing. The
[Day 15 GitHub physical run](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/51742813357)
passed GDS, precheck and gate simulation for the previous design. The new
detector needs an integrated build before we can claim the same results.

**Day 17** will capture the first monitor violation. Align the pin sample
and timestamp with the deciding edge, specify simultaneous-hit priority
and test retention until acknowledgment. Preserve the existing per-core
records. See the [remaining checklist](../docs/project-status.md).

AI assisted the implementation, tests and documentation. Hand-derived
intervals, independent bus observations, RTL replay and a deliberately
wrong expectation check the reported behavior.

[Previous day](Day15.md) · [Daily index](README.md) · [Next day](Day17.md)
