# Processor differential verification

Run from the repository root with Python 3.11+, Icarus Verilog and Yosys:

```sh
python3 tools/run_core_rtl.py
yosys -s test/core/mailbox_formal.ys
```

After the pinned IHP models have been fetched, add `--offline` to avoid network
access. This uses the same two actual vendor files as the Day 4 memory tests,
with `FUNCTIONAL` selected for simulation. Instructions and initial data are
loaded through the hardware host-memory port; no testbench writes directly into
the SRAM hierarchy or core registers.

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
comparison checks control responses, host-memory responses, both FIFO
counts and combined GPIO.
Verilog four-state inequality makes an unexpected unknown bit fail the test.
Invalid snapshot payloads are excluded because only a valid record is meaningful.

The test supplies an external timestamp, including a wrap-crossing fixture. The
integrated system supplies this timestamp from its own counter. SRAM retains
physical data through reset even though the Python oracle forgets initialization
tracking. One directed reset-at-store test therefore checks a known retained
physical word explicitly; instruction execution never relies on unknown data.

## Coverage

The Day 11 fixtures contain **414 cases, 338,972 clock edges and 1,016,916
state/response-bundle comparisons**. A comparison checks a complete packed state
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
| Firmware | UART TX for all 256 byte values; I2C clock-wait event boundaries; CRC fixed vectors and seeded messages |
| Parallel execution | Concurrent UART/CRC; UART while the peer waits, stops, reloads and restarts; simultaneous first-failure records |
| Mailboxes | Both directions at occupancies 0, 1 and 2, ready-edge STOP, global clear, deadline ties, timestamp wrap, ACK priority and SRAM reply |
| Seeded mailboxes | 12 pairs of 96 randomized instructions plus setup and HALT, seed `0x5a17` |
| Seeded arithmetic | 24 programs, each with 40 randomized register/ALU instructions, seed `0x5a17` |

The existing Python regression supplies independently decoded UART/CRC
expectations for the model itself. The RTL comparison then checks whether the
hardware follows that model with real synchronous SRAM latency. A differential
pass cannot establish correctness of behavior omitted from both models.

## Generated inputs and fail conditions

Generated files live under `reports/local/core-rtl/vectors/` when invoked through
the runner. `vectors.hex` contains 768-bit records; `case_names.vh` labels their
case boundaries; `manifest.json` records case lengths, opcode/fault coverage,
source hashes and assumptions. The standalone testbench accepts
`+VECTORS=<directory>` and includes `case_names.vh` from the compiler include path.

Each record contains stimulus, two 256-bit core-state expectations and a 64-bit
response expectation. The test prints a named `CASE_PASS` only after the last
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

## Limits

This is direct, already-synchronous bring-up control. COMMIT trusts its caller
to have validated image completeness and CRC. The test does not verify serial
SPI framing, clock-domain crossings, image byte transfer integrity or the final
Tiny Tapeout pin wrapper. SRAM `FUNCTIONAL` simulation omits characterized timing
checks; neither the stimulus period nor generic synthesis establishes ASIC
frequency, area, power or physical feasibility. The independent
timing monitor and complete protocol stacks remain outside this milestone.
