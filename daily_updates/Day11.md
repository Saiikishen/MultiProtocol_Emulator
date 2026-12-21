# Day 11 · Inter-core mailboxes with bounded waits

21 December 2026 · IHP CMOS5L · 8×4 tiles

The two engines can now exchange data without SPI traffic or access to each
other's SRAM. One engine can sample a device while its peer processes an
earlier sample. If the peer stops responding, firmware gets a deadline and
can take a recovery branch. The [checklist](../docs/project-status.md) now
records 16 of 39 items complete.

## What changed

Each direction has a separate FIFO with **two 16-bit words**. One register fits
in a message. A second slot allows a short burst, for example a reply and a
completion token. This costs 64 payload bits and four count bits across both
directions. The private SRAM allocations and external pin map stay unchanged.

- `SEND R3, 0` tries once to put R3 in the outgoing FIFO.
- `RECV R2, 16` tries to take the oldest incoming word into R2, allowing up to
  16 more ticks after its first attempt.
- `JEV` and `JTO` inspect the last WAIT, SEND or RECV result. Check it before
  another such operation changes it. A timeout leaves the transfer undone
  and preserves the receive register. The first failure records MAILBOX_FULL
  (8) or MAILBOX_EMPTY (9) with the PC, tick and sampled pins.

The [RTL](../src/mpe_dual_core.v) uses registered counts to decide which transfers
can complete. This keeps either engine's request out of its peer's ready logic.
The [cycle model](../emulator/model.py) stages both cores' changes before committing.

| Words before the edge | SEND and RECV attempted together on that FIFO | Words afterward |
| --- | --- | --- |
| 0 | Only SEND succeeds. The receiver can retry on the next tick. | 1 |
| 1 | Both succeed. RECV takes the original head. | 1 |
| 2 | Only RECV succeeds. The sender can retry on the next tick. | 1 |

## Measured response time

The [direct tests](../tools/generate_core_vectors.py) start RECV at execution edge
C. The sender loads a register and sends 0x2468 at C+2. The receiver first
sees the word at C+3. Both directions produced the following results.

| RECV timeout | Result | Immediately following taken branch |
| --- | --- | --- |
| 2 | TIMEOUT at C+2, word stays queued | JTO at C+4 |
| 3 | EVENT at C+3, exactly on deadline | JEV at C+5 |
| 4 | EVENT at C+3, one tick early | JEV at C+5 |

The 65,535-tick case without a sender timed out on the exact deadline across
32-bit timestamp wrap. STOP on a ready edge cancels the selected core's
transfer. Already queued messages survive a stop, halt, fault or reload.

## Try the two-program example

1. Reset, configure GPIO 0 as push-pull for [core 0](../firmware/examples/mailbox_worker.asm)
   and GPIO 7 as open-drain for [core 1](../firmware/examples/mailbox_client.asm).
   Load each eight-instruction program and issue START_BOTH at entry zero.
2. In the [pin test](../test/test.py) the harness holds the input byte at 0x5A.
   Core 1 stores it and sends it to core 0. Core 0 XORs it with 0xBEEF, sends
   back 0xBEB5 and leaves 0xD00E queued. Core 1 stores the reply in data word 1.
3. Read MAILBOX_STATUS (0x50). The two bytes are `01 00`, in sender order.
   A clear while running returns CORE_RUNNING. Both snapshots remain empty.
4. Stop only core 1. READ_DATA returns `5a 00 b5 be` while core 0 still drives
   GPIO 0. The pin test then disables the device and checks for empty queues
   and invalid programs. The direct test separately verifies the token value.
5. To reuse the device without resetting, stop both cores and send
   CLEAR_MAILBOXES (0x51) before loading unrelated work. This preserves
   snapshots. Both global commands use target 0xff and empty fields.
   See the [host contract](../docs/host-interface.md).

## Local verification

| Check | Result |
| --- | --- |
| Python | 123 tests passed |
| Differential RTL | All 31 opcodes, 414 cases, 338,972 edges and 1,016,916 comparisons |
| Host | 23 serial scenarios with 21,527 checks and 8 controller fault scenarios with 1,107 checks |
| Yosys SAT | Ten steps against an independent ring buffer. Count and FIFO order held. Simultaneous requests reached all three occupancies. |
| Wrapper | Pin test passed in RTL and mapped functional gates at 6,797,275 ns simulated time each. Lint and structural checks passed. |

Run in Linux or WSL with Python 3.11+, Make, Icarus, Yosys and Verilator.
Set ASIC_VENV to the environment containing the [test dependencies](../test/requirements.txt).
The first run fetches pinned models. Use `--offline` for the Python hardware
runners and `OFFLINE=yes` for the wrapper after caching them.

```sh
python3 -m unittest discover -s tests
python3 tools/run_core_rtl.py
yosys -s test/core/mailbox_formal.ys
python3 tools/run_host_rtl.py
bash tools/run_baseline.sh
python3 tools/map_emulator.py --output reports/local/day11_area.json
```

For the mapped check, use a fresh checkout with Icarus 13, cocotb 2.0.1 and
PDK_ROOT pointing at the pinned CMOS5L PDK. After mapping, copy
`reports/local/day7-audit/gate_level_netlist.v` into `test/` and follow
the [gate test commands](../test/README.md). Keep this netlist separate from
any routed submission netlist. The [verification report](../reports/day11_verification.json)
records source and model hashes. The [SAT report](../reports/day11_formal.json)
explains the expected witness from the second query and the ten-step limit.

## Physical cost and next work

The [mapped estimate](../reports/day11_area.json) counts 17,448 standard cells
plus two SRAMs, or 32.9754% of the die by outline. The
[earlier estimate](../reports/day8_area_screen.json) was 31.2745%, an increase
of 1.7009 percentage points. Routing, clock trees, power and placement margins
still need evaluation. The [Day 10 repair](Day10.md) depends on its original
placement. Repeat routing, extraction, timing, layout and precheck on changed RTL.

Day 12 should capture occupancy at the failure edge. Live status can change
before the host reads it. Test this with simultaneous failures, delayed reads,
acknowledgments and timestamp wrap. The independent monitor and full protocol
workloads remain open.

AI assisted the design, implementation, tests and documentation. The bounded
check covers one FIFO in isolation. The simulation uses functional models and
independently driven digital inputs. It establishes no physical pad timing,
clock limit or hardware protocol rate.
