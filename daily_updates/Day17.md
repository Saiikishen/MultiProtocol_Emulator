# Day 17 — Retaining the first timing violation

**Three failures landed on the same clock edge.** At timestamp
`0xffffffff`, core 0 tried to send into a full FIFO, core 1 timed out
waiting for a pin, and the monitor saw a short pulse and a missing
response. All three records saved the same GPIO byte, `0x55`, and FIFO
counts, `(2, 1)`. Each retained its own cause.

| Source | Saved cause | Execution state on that sample |
| --- | --- | --- |
| Core 0 | MAILBOX_FULL | EXEC at PC 2 |
| Core 1 | WAIT_TIMEOUT | WAIT at PC 1 |
| Monitor | WIDTH, interval 2, hit mask `101` | Both PCs, phases and running flags |

At timestamp 1, after wrap, a late response and a monitor acknowledgment
arrived together. The [testbench](../test/core/tb_monitor_cores.v) saw
the monitor replace its record with WINDOW, interval 4. Both processors
read a word on that edge. Live FIFO counts changed to `(1, 0)`. The
monitor saved the pre-transfer counts `(2, 1)`, and both core records
remained intact.

## How capture works

The [monitor](../src/mpe_timing_monitor.v) feeds each decision to the
live outputs and the [109-bit record](../src/mpe_monitor_record.v) on
the same edge. This keeps the timestamp, synchronized pins and execution
state aligned with the violation. The record uses no SRAM words.

- The lowest rule ID wins in the order WIDTH, WINDOW, MISSING. The
  record saves the winning interval and the entire hit mask.
- A later hit leaves a full record unchanged. ACK clears the monitor
  alone. A hit on the ACK edge immediately fills the slot.
- Disarming, reconfiguring and rearming preserve the record. Reset
  clears every field. The [contract](../docs/timing-monitor.md#first-violation-record)
  gives the field widths and priority table.

## Reading after the I2C transfer

The [I2C demo](../tools/run_monitor_demo.py) now checks the saved record
at halt against the execution state from a separate run without the
observer. In the 137-tick SCL low case, the controller successfully read
`A5 5A`. At halt on tick 9,901 the record still showed WIDTH at tick
1,189, GPIO `0xfd` and core 0 waiting at PC 77.

When SCL stayed low, the monitor recorded MISSING at tick 1,407.
Core 0 independently saved WAIT_TIMEOUT on the same tick. The seven
trials had identical model pin traces and controller results with and
without monitoring.

## Reproduce the checks

Run from the repository root with Python 3.11 or later, Icarus Verilog
and Yosys. The core runner checks the pinned SRAM models. Add
`--offline` to that command if the two files are cached.

```sh
python3 tools/run_monitor_demo.py
python3 -m unittest discover -s tests
python3 tools/run_timing_rules.py
python3 tools/run_core_rtl.py
yosys -s test/core/monitor_record_formal.ys
```

| Local check | Result |
| --- | --- |
| Python suite | 208 passed, including six new record tests |
| Standalone monitor | 154 cases and 294,077 samples including reset, zero mismatches |
| Record behavior | 705 captures into empty slots, 138 replacements on ACK, 945 later hits held out, 622 clears |
| Negative tests | Rejected a false reset hit and a flipped saved FIFO count bit |
| Direct dual-core simulation | Three-record test passed alongside 431 processor cases and 1,285,122 comparisons |
| Bounded checks | Monitor record, core snapshot and FIFO assertions passed over ten steps. All three required witnesses were found. |
| Existing regressions | 10 memory, 25 serial host, 9 controller fault and 4 wrapper pin tests passed |
| Lint and synthesis | Monitor and wrapper lint passed. The standalone monitor used 1,080 generic cells including 199 flip-flops. |

The [test guide](../test/core/README.md) explains the expected Yosys
counterexample in the witness query. The [verification report](../reports/day17_verification.json)
records the seeds, commands, tool versions, source hashes and limits.

## Scope and next step

The three-record test uses direct synchronous signals. The four wrapper
tests exercise the existing [fabrication manifest](../info.yaml), which
still excludes the monitor. SPI configuration, readback and acknowledgment
remain open. Generic synthesis gives no mapped area or timing guarantee.

**Day 18** will connect the monitor to the shared synchronized sample
path and check the timing of captures against independently scored traces.
Then measure its cost with both cores and SRAMs. See the
[project checklist](../docs/project-status.md).

AI assisted implementation, tests and documentation. Hand-derived
expectations, independent bus observations, negative tests and bounded
checks provide separate checks on the model and RTL.

[Previous day](Day16.md) · [Daily index](README.md) · [Next day](Day18.md)
