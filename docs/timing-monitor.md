# Independent timing monitor

The Day 16 [rule detector](../src/mpe_timing_rules.v) compares two synchronized
GPIO signals against three configurable rules. It can flag a long clock phase
even when the protocol transfer succeeds. It has no output path to either
engine or to the pins.

This is a **standalone RTL block** with a [cycle reference](../emulator/timing_monitor.py).
The signals, limits and enable bits are module inputs. The current Tiny Tapeout
top, host commands and ISA do not include the monitor. Registering the first
violation, connecting the synchronized samples, and exposing configuration and
readback over SPI are separate integration steps.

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
It replays those input samples on the standalone block and compares all three
registered outputs on every tick.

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
The trace starts at the first instruction fetch. The raw fifth fall occurs
at tick 1,049 and reaches the sampled input at tick 1,052.

## Signals, arming and timing

Select two distinct pins A and B from synchronized GPIO 0–7. In the planned
integration these are taps on `pin_sync` in [mpe_system](../src/mpe_system.v).
A transition into `start_level` on A opens a measurement. A transition into
`response_level` on B is a response. A steady level never counts as an edge.

- Reset clears pending measurements and outputs. While disarmed, the detector
  ignores edges and cancels every outstanding measurement.
- Change configuration only while disarmed. The first armed sample establishes
  the initial levels. A pulse already in progress at that sample is ignored.
- Supply unsigned 16-bit limits from 0 through 65,535 with minimum no larger
  than maximum. The Python constructor validates these inputs. The RTL assumes
  the integration layer has validated them and holds them stable while armed.
- Elapsed ticks equal the closing sample index minus the opening sample index.
  The latency bound **K = 0 additional clock edges** applies from the decisive
  synchronized sample to the registered output just after that edge. A separate
  sequential consumer can sample this output on the next edge. The interface
  must align timestamp, pin and execution context with the original decision.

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
indices and exports the low 32 bits of the decision timestamp. Timestamp
wrap cannot restart an interval. The hardware timestamp and first-violation
record are still pending.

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
and host readback check those properties. See the [verification record](../reports/day16_verification.json)
for the input hashes, regression counts and synthesis scope.
