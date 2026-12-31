# Formal checks for the programmable cores

Five Yosys harnesses check the production RTL. The [Day 26 regression](../reports/day26_regression.json)
records assertion counts, query depths and the first step at which each
required example appeared. For each harness we ask whether the assertions
can fail, then require a separate trace that exercises a particular corner
case. Two deliberate RTL errors in temporary copies must also be detected.

## Reproduce the checks

Use Bash from the repository root with Python 3.11 or newer, Yosys and
Icarus Verilog. Day 26 used Yosys 0.33 and Icarus 12.0. These focused
commands do not require the SRAM model cache.

```sh
python3 tools/run_formal.py
python3 tools/run_wait_bounds.py
cmp reports/day26_wait_bounds.json reports/local/day26/wait_bounds.json
```

The [formal runner](../tools/run_formal.py) prints the path of a fresh
`reports/local/formal-*/` directory. Alternatively, pass `--output-dir`
with a new directory name. Read `summary.json` and the individual logs
after a successful exit. The [full regression](regression.md) places the
same files in its `formal/` subdirectory.

| Harness | Assertion steps | Assertions per step | Required example from reset |
| --- | ---: | ---: | --- |
| [Mailbox](../test/core/mailbox_formal.v) | 10 | 3 | `exercised` after simultaneous push and pop at empty, one word and full |
| [Core snapshot](../test/core/snapshot_formal.v) | 10 | 4 | `replaced` when a host ACK permits MAILBOX_EMPTY to replace MAILBOX_FULL with changed counts |
| [Monitor record](../test/core/monitor_record_formal.v) | 10 | 8 | `replaced` when ACK and MISSING at timestamp zero replace WIDTH and WINDOW at `0xffffffff` |
| [GPIO ownership](../test/core/ownership_formal.v) | 12 | 13 | `contested` after an ownership conflict, with both cores driving different lanes |
| [Wait transition](../test/core/wait_formal.v) | 2 | 13 | `deadline_recv` after a nonzero receive on the last allowed sample |

### Interpreting solver results

The first SAT query uses `-verify -prove-asserts` and must report
`no model found: SUCCESS!`. The second uses `-falsify` to challenge the
claim that the example signal is always zero. Here `model found: FAIL!`
means that the solver found the required example. Every healthy script
must exit successfully. The [log checker](../tools/check_formal.py)
checks the top module, both query results, step counts, reset constraints,
assertion counts and the complete witness signal through the final step.

The [negative controls](../tools/run_formal.py) make one edit apiece in
separate temporary source trees. One ignores GPIO 0 when checking competing
ownership. The other changes the expiration comparison from one remaining
sample to two. This can end a long wait early or miss a one-tick timeout.
Each must produce a counterexample in the **first** query and exit with
the expected verification error. A missing dependency, unrelated solver
error or unsuccessful reachability query fails the run.

## Assumptions and coverage

The scripts flatten the harnesses and run `async2sync`. Each witness starts
with `rst_n` low at step one. Later resets and other primary inputs are free.
The witness depth is 12 steps for ownership and ten for the other four.
The first four assertion queries also start in reset. The wait proof
deliberately allows arbitrary initial core state. These are synchronous
checks. Timing at physical pins and metastability are outside their scope.

### GPIO ownership

The [ownership script](../test/core/ownership_formal.ys) uses both cores,
the shared command decoder, the GPIO combiner and the two memory adapters.
Only the two SRAM macro outputs are replaced by independent, arbitrary
words each cycle. The solver can exercise instructions and control
requests without first building a consistent program image. The harness
uses the internal synchronous control port. SPI packet validation is
covered separately by the [wrapper tests](../test/README.md).

The reference checks the selected core, its running state, concurrent
host requests, the peer's mask, open-drain eligibility and reserved bits
before predicting both masks and the CONFIG reply. A conflicting request
must return an error and preserve both masks. Owners and output enables
must remain disjoint. Each enabled bit must be owned. A stopped core must
release all lanes, and an enabled open-drain lane must drive zero. A high
latch on a disabled lane is permitted. The checks include the actual
combined output values and enables, reset and a valid STOP.

The witness requires a conflict that would otherwise be eligible,
followed by core 0 driving an open-drain lane low while core 1 drives
another lane high. The ownership result covers the 12-step bound.

### Wait transition

The [wait script](../test/core/wait_formal.ys) adds read-only observation
ports for `remaining`, `wait_kind` and `wait_index` in the solver's copy
of the production core. Their drivers stay connected. It initializes
only the harness flags `observe` and `tie`. No initial counter, core phase,
PC, register value, memory response or reset level is forced.

The two SAT steps compare the state before and after **one edge**.
The check applies to an active core executing a valid WAIT, SEND or RECV
with a successful instruction read, or to a pending wait with result NONE
and a nonzero count. Reset cancels the comparison. Readiness comes from
the requested pin level or the pre-edge FIFO counts. Each sample is free
to change independently. This check does not assume that a peer eventually
sends, receives or changes a pin.

| Sample | Required action |
| --- | --- |
| Accepted STOP | Cancel the transfer, clear pending state and release outputs. Keep PC, registers and previous wait result. |
| Ready, including at the deadline | Complete once with EVENT. SEND pushes the selected register. RECV pops into the selected register. |
| Blocked EXEC, timeout zero | Complete immediately with TIMEOUT. |
| Blocked EXEC, positive timeout N | Enter WAITING with N further samples and the original operation and operand. |
| Blocked WAITING, count above one | Hold PC, registers and outputs. Reduce the count by exactly one. |
| Blocked WAITING, count one | Complete with TIMEOUT and no transfer. |

A completion advances PC once and returns to FETCH. While processing
a wait there is no SRAM request. A timeout captures the correct cause,
PC, timestamp, GPIO and FIFO context if the record is empty or acknowledged.
An older unacknowledged record has priority.

Together, the entry and decrement rules give a deadline of `C + N` when
EXEC occurs at tick C and neither STOP nor reset intervenes. Every blocked
transition reduces the positive count or completes the instruction.
The solver checks this rule for all 16-bit timeout values. It does not
unroll 65,535 cycles. A separate ten-step query reaches a pending RECV
with a nonzero word on the final sample and checks that EVENT follows.
SLEEP, the following branch instruction and a peer's progress are outside
this transition check.

### Full-length simulation

The [Icarus bench](../test/core/tb_wait_bounds.v) checks the public ports
of a single core with a synchronous instruction responder, scripted
GPIO and FIFO inputs and a 20 MHz clock. Each run starts its wait at
timestamp `0xffff0001`. Adding 65,535 ticks wraps to zero. A sentinel
register, changing inputs and invalid instruction data while stalled
help detect unintended writes or a lost operand.

The [32 results](../reports/day26_wait_bounds.json) cover WAIT low,
WAIT high, SEND and RECV. Each operation sees a hit, a late hit and an
absent event at timeout zero. With timeout 65,535 it sees an early hit,
a deadline hit, a late hit, an absent event and a valid STOP coinciding
with readiness at the deadline. The [runner](../tools/run_wait_bounds.py)
checks the full matrix and decision timestamps. It rejects missing or
duplicate cases, unexpected results and incorrect snapshot causes.

### Mailbox

The [mailbox script](../test/core/mailbox_formal.ys) compares one
production two-entry shift FIFO with a ring buffer. The count must
stay within two, match the pointer difference and point to the expected
oldest word whenever nonempty. Push, pop, clear and data are free.
Requests on full or empty queues use the occupancy before the edge.
The harness checks the FIFO in isolation. It does not establish fairness
or forward progress of the two programs.

### Core snapshot

The [snapshot script](../test/core/snapshot_formal.ys) instantiates one
production core. An invalid record must read zero. Across consecutive
active steps, a firmware ACK clears the record, a valid unacknowledged
record stays unchanged, and a newly valid record must contain the
sampled PC, timestamp, pins and FIFO counts. The witness changes the
packed counts from `0010` to `0001`. It demonstrates one replacement
case. These assertions do not prove every fault cause or that every
possible fault is captured.

Memory responses, control inputs, timestamps and queue counts are free.
The harness derives transmit readiness and receive validity from those
counts. There is no peer, SPI loader or SRAM model enforcing a complete
transaction sequence.

### Monitor record

The [monitor script](../test/core/monitor_record_formal.ys) directly
drives the record module with hit masks, intervals, ACK and live
context. It checks reset, empty state, retention, replacement, hit
priority and captured fields. WIDTH wins over WINDOW, which wins over
MISSING. The witness supplies adjacent timestamp values explicitly.
The rule detectors and timestamp counter are outside this harness.

The checks are bounded and synchronous. They do not establish
unbounded correctness, physical timing, metastability behavior or
board operation. The [pin recovery experiment](../daily_updates/Day22.md)
and [serial ACK tests](../test/host/README.md#fault-capture-during-serial-acknowledgment)
exercise the integrated design separately.
