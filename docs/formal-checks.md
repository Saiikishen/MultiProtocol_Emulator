# Bounded formal checks

The three Yosys scripts check **ten steps including the initial reset**.
Each script asks two questions. First, can any input sequence violate a
harness assertion? Second, can a particular corner case actually occur?
A passing run needs both an assertion proof within the bound and a trace
that reaches the corner case.

## Reproduce the checks

Use Bash from the repository root with Python 3.11 or newer and Yosys.
The log checker was tested with Yosys 0.33. Use a fresh directory to
keep failed runs from reusing earlier evidence.

```sh
set -eo pipefail
mkdir -p reports/local
logs=$(mktemp -d reports/local/formal.XXXXXX)
for name in mailbox snapshot monitor_record
do
  yosys -q -l "$logs/$name.log" -s "test/core/${name}_formal.ys"
done
python3 -c 'import sys; from pathlib import Path; from tools.check_formal import check_formal; print(check_formal(Path(sys.argv[1])))' "$logs"
```

Require exit code zero from each script before reading its log. The
first SAT query uses `-verify -prove-asserts` and must print
`no model found: SUCCESS!`. The second uses `-falsify` to challenge
the claim that the witness signal is always zero. Its expected
`model found: FAIL!` means Yosys found the required trace. The
[checker](../tools/check_formal.py) verifies both outcomes in order,
the top module, ten steps per query, reset constraints, assertion
counts, and a complete trace in which the named witness goes high.
A missing trace or a failed first query stops verification. A change
in Yosys log format may require a parser update.

## Assumptions and coverage

All three scripts flatten their respective harness and run `async2sync`.
They constrain `rst_n` low in step one and leave it free thereafter.
Other primary inputs are unconstrained at each step. A witness shows
that a case is reachable under these inputs. The solver may choose a
different witness on a different run.

| Harness | Assertions per step | Required signal and event |
| --- | ---: | --- |
| [Mailbox](../test/core/mailbox_formal.v) | 3 | `exercised` after simultaneous push and pop requests at empty, one word and full |
| [Core snapshot](../test/core/snapshot_formal.v) | 4 | `replaced` when a host ACK permits MAILBOX_EMPTY to replace MAILBOX_FULL with changed counts |
| [Monitor record](../test/core/monitor_record_formal.v) | 8 | `replaced` when ACK and MISSING at timestamp zero replace WIDTH and WINDOW at `0xffffffff` |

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
