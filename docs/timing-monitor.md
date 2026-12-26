# Independent timing monitor

The [monitor](../src/mpe_timing_monitor.v) checks two synchronized GPIO signals
against three configurable rules. It can flag a long clock phase even when a
protocol transfer succeeds. The [detector](../src/mpe_timing_rules.v) continues
to report every hit while the [record](../src/mpe_monitor_record.v) holds the
first violation and both cores' state until acknowledgment.

The [integrated monitor](monitor-integration.md) shares the synchronized
input byte and timestamp with both cores. It cannot drive GPIO or stall
either core. Use the [four SPI commands](host-interface.md#timing-monitor-commands)
to configure, arm, read and acknowledge it. The [cycle reference](../emulator/timing_monitor.py)
and standalone RTL tests also exercise the rules independently of SPI.

## Try the I2C experiment

From the repository root, use Python 3.11 or later.

```sh
python3 tools/run_monitor_demo.py
python3 -m unittest discover -s tests -p 'test_*monitor*.py'
python3 tools/run_timing_rules.py
```

The [demo](../tools/run_monitor_demo.py) runs the [Day 15 I2C controller](i2c-controller.md)
through the host model. An independent target stretches only the fifth clock.
The experiment compares the synchronized inputs, controller outputs, output
enables, resolved bus, completion counts and core snapshot against a run
without the observer. The RTL command needs Icarus Verilog, vvp and Yosys.
It replays those input samples and both cores' pre-edge state. The testbench
compares the live decisions and all 109 saved bits after each edge.

Start with SCL on lane 0 and SDA on lane 1. Allow SCL low phases of 100 through
130 ticks. Require SCL to rise within 355 ticks. The two limits answer different
questions. A pulse can exceed the chosen test window while still ending in time
for the firmware to read the device.

| Fifth low phase | Controller | Expected detector output |
| --- | --- | --- |
| 100, 129 or 130 ticks | Read succeeds | No hit |
| 131 ticks | Read succeeds | WIDTH at tick 1,183 |
| 137 ticks | Read succeeds | WIDTH at tick 1,189 |
| 355 ticks | Read succeeds on the deadline | WIDTH at tick 1,407 |
| Held low through shutdown | Code 3 and WAIT_TIMEOUT | MISSING at tick 1,407 |

The 130-tick limit is an experiment setting. Exceeding it does not establish
an I2C specification violation. The 355-tick deadline comes from the 100-tick
low period plus 255 ticks of permitted stretch for this firmware profile.
The model trace starts at the first instruction fetch. The raw fifth fall
occurs at tick 1,049 and reaches the sampled input at tick 1,052. The
[wrapper test](../test/test.py) uses the first active clock edge after
[reset release](reset-and-cdc.md) as tick zero. Its absolute timestamp
includes the SPI upload and setup time.

In the 137-tick case the monitor saves WIDTH at tick 1,189. Core 0 is
waiting at PC 77, core 1 is stopped, both FIFOs are empty and the sampled
GPIO byte is `0xfd`. The model reads the same record at halt on tick 9,901.
With SCL held low, the monitor saves MISSING and core 0 independently
records WAIT_TIMEOUT at tick 1,407. The two records agree on the time
and pin sample `0xfc`.

## Signals, arming and timing

Select two distinct pins A and B from synchronized GPIO 0–7. Both are
taps on `pin_sync` in [mpe_system](../src/mpe_system.v).
A transition into `start_level` on A opens a measurement. A transition into
`response_level` on B is a response. A steady level never counts as an edge.

- Reset clears pending measurements and outputs. While disarmed, the detector
  ignores edges and cancels every outstanding measurement.
- Change configuration only while disarmed. The first armed sample establishes
  the initial levels. A pulse already in progress at that sample is ignored.
- Supply unsigned 16-bit limits from 0 through 65,535 with minimum no larger
  than maximum. The SPI controller checks both bound pairs and requires at
  least one enabled rule. It rejects configuration changes while armed.
- Elapsed ticks equal the closing sample index minus the opening sample index.
  The latency bound **K = 0 additional clock edges** applies from the decisive
  synchronized sample to the registered output just after that edge. A separate
  sequential consumer can sample this output on the next edge. The monitor
  feeds the same combinational decision to the live and retained registers
  in parallel, so capture requires no delayed copy of the core state.

At 20 MHz a tick is 50 ns. An ideal sampled pulse lasting one tick is visible.
A physical pulse can fall entirely between samples. Edge quantization, input
synchronization and pad delays limit what can be inferred from two physical
signals. In the demo, outputs change after tick C, the two input registers
sample at C+1 and C+2, and the engines and observer consume the value at C+3.
This convention does not establish a fixed asynchronous pin-to-result delay.

## Rule contract

| Rule ID | Enable and hit bit | Opening and decision | Reported interval |
| --- | --- | --- | --- |
| 1 · WIDTH | 0 | A enters the selected level. Check on the transition out of that level. | Duration of the completed pulse |
| 2 · WINDOW | 1 | A enters the selected level. Check the first matching B response. | Delay from A to B, including zero |
| 3 · MISSING | 2 | A enters the selected level. Report on the deadline sample only if the response has not occurred. | Configured deadline |

WIDTH and WINDOW accept both endpoints. A missing edge cannot finish a width
or interval measurement. Enable MISSING when absence itself must be reported.
At deadline zero a matching response on the opening sample wins. With a
positive deadline the last permitted sample also wins. An expiry fires once.
A later response can still close WINDOW and report a separate timing error.

Each rule tracks at most one outstanding measurement. A retrigger cannot
restart an outstanding window or timer. When a retrigger and response coincide,
the response consumes the old request and that rule does not open another one
on the same sample. An idle window can open and close on the same sample.
The rules run independently and can produce multiple hit bits together.

The registered three-bit `hits` mask reports only the current decision.
`width_interval` and `window_interval` are zero unless their hit bit is set.
Both 17-bit counters saturate at 65,536, meaning **65,536 ticks or longer**.
This distinguishes an overflow from a valid 65,535-tick measurement.
MISSING uses its own 16-bit countdown. The Python model uses absolute sample
indices and exports the low 32 bits of the decision timestamp. The RTL takes
the common timestamp as an input. Timestamp wrap cannot restart an interval.

## First-violation record

Sample the GPIO byte, timestamp and execution context **before the edge's
state changes**. A core can advance its PC, stop or transfer a word on the
same edge. The saved context shows what the core saw when the violation
occurred. It does not assign blame to either core.

| RTL output | Bits | Meaning |
| --- | ---: | --- |
| `record_valid` | 1 | A violation is waiting for acknowledgment |
| `record_rule` | 2 | Winning rule ID, with zero reserved for an empty slot |
| `record_hits` | 3 | All rules that fired on the saved sample |
| `record_interval` | 17 | Winning width, response delay or zero-extended deadline |
| `record_timestamp` | 32 | Shared tick modulo 2³² |
| `record_pins` | 8 | Entire synchronized GPIO byte |
| `record_pc` | 34 | Two 17-bit program counters, including the fallthrough bit |
| `record_phase` | 6 | Two 3-bit phase codes, STOPPED 0, FETCH 1, EXEC 2, LOAD 3, WAIT 4, SLEEP 5 |
| `record_running` | 2 | One running bit per core |
| `record_mailbox_counts` | 4 | Two 2-bit FIFO counts before any pushes or pops, indexed by sender |

Core 0 occupies the low slice of each paired output, as in
[`mpe_dual_core`](../src/mpe_dual_core.v). The monitor has a dedicated
record bank. [READ_MONITOR](host-interface.md#timing-monitor-commands)
returns a frozen 24-byte response containing the record and current
configured and armed flags. Transient hits after capture remain internal.

**Lowest rule ID wins.** WIDTH has priority over WINDOW, then MISSING.
For example, a retrigger can leave an old response window open while a
new pulse begins. If a 2-tick pulse and a 4-tick window both violate their
limits, the record holds mask `011`, ID 1 and interval 2. The live interval
outputs still report both measurements. Later violations are never queued.

| State before sampling | Monitor ACK | Current hits | Result after sampling |
| --- | --- | --- | --- |
| Empty | Either | Any hit | Save the current decision and context |
| Full | No | Any or none | Hold every field |
| Full | Yes | Any hit | Replace every field on this edge |
| Either | Yes | None | Clear every field |
| Empty | No | None | Stay empty |

Active-low asynchronous reset clears the record and the detector. Disarming
cancels pending measurements while preserving a saved violation. Changing
settings while disarmed, rearming, stopping an engine and clearing a FIFO
also preserve it. Apply `ack` for one sampling edge to acknowledge only the
monitor. ACK leaves pending measurements and the two core records alone.
Core acknowledgments cannot clear the monitor.

The [three-record test](../test/core/tb_monitor_cores.v) uses two actual
RTL cores on the same input and timestamp buses. The [bounded check](../test/core/monitor_record_formal.ys)
exercises arbitrary masks and context at the record interface. See the
[test instructions](../test/core/README.md) for commands and assumptions.

## I2C phase qualification

In I2C mode A is SCL and B is SDA. Set `start_level=0` for falling SCL.

- WIDTH measures SCL low time.
- WINDOW checks the first selected SDA transition during that low phase.
  A change sampled together with falling SCL has delay zero. Rising SCL
  closes the phase and discards any unanswered window. A data bit may repeat.
- SDA changes sampled with SCL high are excluded, including START, repeated
  START and STOP. A simultaneous SCL rise and SDA change is excluded too.
- MISSING expects SCL to rise. Data changes cannot satisfy the clock timer.

This is a phase filter. It does not decode addresses or determine whether a
payload is correct. The [independent target](../emulator/i2c_target.py)
and host readback check those properties. The [Day 16 results](../reports/day16_verification.json)
cover the original detector. The [Day 17 results](../reports/day17_verification.json)
include the first-violation record and the three-record test.
