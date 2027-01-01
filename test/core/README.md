# Processor differential verification

Run these checks from the repository root with Python 3.11+, Icarus Verilog and Yosys.

```sh
python3 tools/run_core_rtl.py
python3 tools/run_timing_rules.py
python3 tools/run_wait_bounds.py
cmp reports/day26_wait_bounds.json reports/local/day26/wait_bounds.json
python3 tools/mailbox_timing.py --offline
cmp reports/day28_mailbox_timing.json reports/local/day28/mailbox.json
python3 tools/run_formal.py
```

After the pinned IHP models have been fetched, add `--offline` to
`run_core_rtl.py` to use the cached files. The core runner uses the same two
vendor files as the Day 4 memory tests, with `FUNCTIONAL` selected for simulation.
The testbench loads instructions and initial data through the hardware
host-memory port. The standalone timing runner needs no SRAM files.

## Mailbox timing

The [timing bench](tb_mailbox_timing.v) observes every push, pop, timeout
and HALT in 55 schedules, checks receive writeback and compares both
FIFO depths on every execution tick. See the [measurement guide](../../docs/mailbox-timing.md)
for the program definitions, rates and deadline boundaries.

## Full buffer tests

Run `python3 tools/run_capacity_rtl.py --offline` after the core runner
has fetched the two SRAM models. The [testbench](tb_capacity.v) drives
the control and memory ports of `mpe_dual_core` at 20 MHz. It writes
distinct markers into unused slots, then reads every uploaded instruction
and all 256 data words per active core after halt. Unknown outputs, a core
failure, missing acknowledgments or unreleased pins fail the run.

| Connection | Expected transfer | Expected rejection |
| --- | --- | --- |
| Core 0 UART TX looped to core 1 RX, 8E1 at 115200 baud | 253 records | 254 records |
| SPI mode 0 with inverted MOSI on MISO | 254 bytes each way | 255 bytes |
| I2C target at `0x50`, repeated START without stretching | 125 written and 125 read | 126 written or 126 read with 125 in the other direction |

For rejected requests the test checks that no transfer starts and that
the payload remains intact. The [results](../../reports/day24_capacity_rtl.json)
give the execution ticks. This test drives ideal GPIO peers directly.
The SPI host transport and pad synchronizers are outside this setup.
See the [memory plan](../../docs/memory-plan.md#day-24-transfer-limits)
for the wider model sweep and rerun commands.

## Standalone monitor check

The [timing rule runner](../../tools/run_timing_rules.py) uses Icarus and
Yosys independently of the SRAM tests. It drives the [monitor](../../src/mpe_timing_monitor.v)
from a Python-generated trace with one sample per clock. It compares the
hit mask, both measured intervals and all 109 record bits after each rising
edge, including reset and disarmed cycles. It also checks asynchronous
clearing before the reset clock edge. Two separate runs must reject a
false reset hit and a flipped bit in the expected saved FIFO count.
Temporary vectors and netlists are discarded.

The [testbench](tb_timing_rules.v) receives synthetic cases, deterministic
random inputs and the synchronized input stream from the Day 15 I2C model.
Synthetic traces vary both PCs, phases, running flags and counts. I2C
traces replay the controller model's actual pre-edge context. The last
five vector fields carry timestamp, ACK, live context, the 63-bit saved
event and the 46-bit saved context.
The [monitor guide](../../docs/timing-monitor.md) defines each interval,
the timing of the result and the I2C phase filter. This test does not
instantiate the dual-core wrapper. The processor counts below are separate.

## Three independent first-failure records

The [core runner](../../tools/run_core_rtl.py) also runs a
[hand-scored bench](tb_monitor_cores.v) with two RTL cores, the pinned
SRAM models and the monitor. The three records share a timestamp and GPIO
sample. Both engines fail on the same edge as WIDTH and MISSING. The
bench checks that a late response with ACK replaces only the monitor
record, that both simultaneous FIFO pops use the old counts for capture,
and that a later hit leaves the record unchanged. It also tests HALT,
FIFO clear, independent ACKs, reconfiguration while disarmed and rearming.
The success marker is `MONITOR_CORES_PASS`. The core synthesis report
still covers the dual-core design alone.

The [record harness](monitor_record_formal.v) explores ten steps with
reset asserted on the first step. It leaves all later resets, ACKs,
masks, intervals and context inputs unconstrained. The first SAT query
checks clearing, stability, hit priority and coherent capture. The second
uses `-falsify` to require a witness in which MISSING at timestamp zero
replaces a WIDTH and WINDOW collision saved at `0xffffffff`. Yosys prints
`model found: FAIL!` for this expected counterexample to "replacement never
happens". Both commands must exit successfully. The proof covers the record
interface. Detector reachability and actual core activity are separate
simulation checks.

## What the oracle compares

`tools/generate_core_vectors.py` generates one expectation for each real clock
edge, including memory programming and direct control requests. Instruction
execution uses the existing `emulator.model.Machine`; the generator does not
contain a second instruction interpreter. Its small controller models only the
documented synchronous controls including global mailbox clear.

Accepted STOP and ACK are applied before advancing the oracle edge. STOP cancels
the selected core's operation; ACK permits a new same-edge capture to win.
Accepted START is applied after the edge so its first FETCH occurs on the next
edge. Stopped-core loading/configuration also takes effect after that edge.
Rejected requests and control/memory collisions do not pause running cores.
The peer advances during every setup or control edge unless it is stopped.

For both cores, every edge compares all eight registers, PC, phase, running and
program-valid state, upload state, image length, output latch/enables, ownership,
open-drain masks, WAIT result and any valid first-failure record. The third
comparison checks control responses, host-memory responses, combined GPIO,
the two live FIFO counts and the two counts saved by each core.
Verilog four-state inequality makes an unexpected unknown bit fail the test.
After acknowledgment or reset, the saved counts must return to zero.
Other snapshot fields are compared only when the record is valid.

The test supplies an external timestamp, including a wrap-crossing fixture. The
integrated system supplies this timestamp from its own counter. SRAM retains
physical data through reset even though the Python oracle forgets initialization
tracking. One directed reset-at-store test therefore checks a known retained
physical word explicitly; instruction execution never relies on unknown data.

## Coverage

The [current run](../../reports/core_bit_count.json) covers **431 cases,
454,071 clock edges and 1,362,213 state/response-bundle comparisons**.
A comparison checks a complete packed state
or response bundle; these figures are not instruction counts or independent
formal properties.

| Group | Checks |
| --- | --- |
| ISA execution | All 31 valid opcodes; wrapping arithmetic, register dependencies, logic/shifts, input/output masks, loads, stores and branch behavior |
| Encoding and range failures | 26 malformed encodings; invalid data addresses; taken invalid branches; untaken invalid targets; PC 256 fallthrough without aliasing |
| GPIO | Ownership and open-drain violations, atomic release, fatal-fault output release |
| Waits and delays | Already satisfied/zero timeout; before/on/after deadline; 65,535-tick wait across timestamp wrap; SLEEP 0/1/14/65,535 |
| Records and control | First-record retention, instruction ACK, simultaneous host ACK/new capture, independent per-core clearing, atomic dual start and rejected controls |
| Memory cancellation | Exact EXEC/ST edge with STOP, reset, accepted ACK, rejected START and colliding host/control requests; stopped-core readback detects lost or unintended stores |
| Restart | STOP/reset during FETCH, LOAD, WAIT and SLEEP; stop/start without reload; reload retention of data, output latch, ownership and record |
| Firmware | UART TX for all 256 byte values, I2C clock-wait event boundaries and eight [bit-count fixtures](../../firmware/examples/bit_count.asm) |
| [Full-duplex UART](../../docs/uart.md) | Three formats at 174 ticks per bit, false starts, corrupt parity or stop, recovery, exact TX waveform and RX data readback |
| [GPIO SPI](../../docs/spi-controller.md) | Modes 0–3 with five independent bytes each way, an edge-driven target, continuous SCK across word boundaries, host readback and simultaneous bit counting on core 1 |
| [I2C controller](../../docs/i2c-controller.md) | Write, read, repeated START, wrong address, data NACK, three stretch durations around the deadline, and a held clock after one acknowledged byte. Check SRAM, pin release and saved timeout state. |
| Parallel execution | UART TX alongside bit counting, UART while the peer waits, stops, reloads and restarts, and simultaneous first-failure records |
| Mailboxes | Both directions at occupancies 0, 1 and 2, ready-edge STOP, global clear, deadline ties, timestamp wrap, ACK priority and SRAM reply |
| Saved FIFO counts | Pre-edge occupancy during peer transfers, independent records after simultaneous failures, retention through clear, host and firmware ACK, fault capture at tick zero |
| Seeded mailboxes | 12 pairs of 96 randomized instructions plus setup and HALT, seed `0x5a17` |
| Seeded arithmetic | 24 programs, each with 40 randomized register/ALU instructions, seed `0x5a17` |

The bit-count fixtures cover an empty buffer, a single zero, `01 7f 80 fe`,
254 copies of `ff` and four seeded buffers of 1, 3, 8 and 15 bytes. The
generator independently sums Python's `int.bit_count()` for each input byte
and checks both R0 and data word 255. It presets word 255 to `0xdead`
before every run and reads it through the stopped-core memory port afterward.
The concurrent UART TX and four SPI cases use `00 ff a5 81 3c 7e 10 55`,
which contains 29 set bits.

The Python regression supplies independently decoded UART expectations.
The RTL comparison checks whether the hardware follows the model with
real synchronous SRAM latency. A differential pass cannot establish
correctness of behavior omitted from both models.

The `mailbox_snapshot_ack_wrap` case starts with two words from core 0 and
one from core 1. Both cores fail at `0xfffffffc` and save `(2, 1)`. A peer
pop changes the live counts to `(1, 1)` while core 0 times out again. Both
records must stay unchanged. At timestamp zero, core 0 receives a host ACK
and times out on the same edge as a peer push. Its replacement record must
show `(1, 1)` even though the live counts advance to `(1, 2)`. A firmware
ACK frees core 0's record for a fatal pin-ownership fault. Clearing the
queues must preserve both records. A host ACK of core 1 clears only its own
record, and reset clears the remaining record.

## Generated inputs and fail conditions

Generated files live under `reports/local/core-rtl/vectors/` when invoked through
the runner. `vectors.hex` contains 768-bit records; `case_names.vh` labels their
case boundaries; `manifest.json` records case lengths, opcode/fault coverage,
source hashes and assumptions. The standalone testbench accepts
`+VECTORS=<directory>` and includes `case_names.vh` from the compiler include path.

Each record contains stimulus, two 256-bit core-state expectations and a 64-bit
response expectation. Response bits 55–52 hold the live counts. Bits 59–56
and 63–60 hold core 0's and core 1's saved pairs, respectively. In each
four-bit pair, bits 1–0 count words sent by core 0 and bits 3–2 count words
sent by core 1. The test prints a named `CASE_PASS` only after the last
checked edge of that case. A mismatch reports the case, clock/timestamp, core,
PC and packed expected/actual values, then terminates unsuccessfully. The runner
also rejects missing cases, inconsistent totals, absent opcode coverage, bad
vendor hashes or a synthesized design that loses a macro.

## Bounded FIFO check

The [Yosys script](mailbox_formal.ys) checks the production shift FIFO against
an independent two-slot ring for ten steps. The first SAT query must find no
ordering or count counterexample. The second query uses `-falsify` to require
a witness for simultaneous requests at all three occupancies. A model found
for this second query is expected. Check the overall exit status. See the
[assumptions and results](../../reports/day11_formal.json).

## First-failure record checks

Run `yosys -s test/core/snapshot_formal.ys` at the repository root. The
[harness](snapshot_formal.v) instantiates one production core, begins with
reset asserted and explores ten steps with arbitrary controls, clocked input
samples, memory replies and four count bits. It checks that an invalid record
is zero, an unacknowledged record stays stable, firmware ACK clears the
record, and a new or replacement record samples the PC, time, pins and
counts from the capture edge. The separate `-falsify` query requires a trace
from MAILBOX_FULL to MAILBOX_EMPTY on a host ACK with changed counts.
Finding this witness is expected. These bounded checks leave the FIFO inputs
unconstrained. Actual two-core transfers are checked in the differential suite.

## Ownership and wait deadlines

The [formal runner](../../tools/run_formal.py) checks five harnesses,
their witnesses and two deliberate changes to temporary RTL copies.
The [ownership harness](ownership_formal.v) includes both real cores
and the memory adapters. Only the two SRAM outputs use arbitrary words.
It checks competing requests and actual output drive over 12 steps.
The [wait harness](wait_formal.v) checks a single transition with
an arbitrary starting core state, then separately requires a reachable
receive on the deadline. See the [assumptions and commands](../../docs/formal-checks.md).

The [direct test](tb_wait_bounds.v) runs WAIT low, WAIT high, SEND and
RECV at both timeout extremes. The maximum wait crosses timestamp
rollover. A hit at timestamp zero succeeds, a hit at one is late and
STOP at zero cancels even a ready transfer. The [32 results](../../reports/day26_wait_bounds.json)
also record the saved cause. This bench uses a synchronous instruction
responder and scripted FIFO counts. The integrated RTL regression
exercises the real queues separately.

## Limits

These benches use direct synchronous control. COMMIT trusts its caller to
have validated image completeness and CRC. SRAM `FUNCTIONAL` simulation
omits characterized timing checks. The stimulus period and generic synthesis
cannot establish ASIC frequency, area, power or physical feasibility.

Day 18 connects the monitor to the same synchronized GPIO byte and timestamp
as both cores in [`mpe_system`](../../src/mpe_system.v). The [serial suite](../host/README.md)
checks the input delay, the four monitor commands and a violation on the
same edge as a serial acknowledgment. The [wrapper tests](../README.md)
compare I2C transfers with the monitor disarmed and armed through chip pins.
