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
of 1.7009 percentage points. This estimate excludes routing and clock trees.

### Repairing the fast-corner hold failure

The [first mailbox build](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/50740383890)
and [documentation rebuild](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/50741436908)
both failed the final hold check. The new placement no longer matched the
[Day 10 repair](Day10.md). Skipping that repair also removed the extra input
delays. In the first build, SPI SCK on `ui_in[1]` reached the first sampling
register `_34925_/D` 66.153 ps too early. Setup passed. The workflow stopped
before the official precheck and gate test.

The [repair step](../librelane_plugin_input_hold.py) now derives the delay sites
from the live SPI and GPIO connections. If the placement changes, it still
protects those eleven inputs when the expected single-load topology is present.
Internal buffer and diode edits require matching hashes for the DEF, ODB and
both netlists. A changed placement needs its own electrical review.

Testing delays alone fixed hold but left 59 nets over electrical limits.
The [mailbox plan](../tools/mailbox_electrical_targets.json) adds 72 load
buffers on the first pass. The second pass adds two more for bank 0 outputs
6 and 24 plus one antenna diode. The 50 ns clock, uncertainty and I/O delays
are unchanged.

| Local post-fill measurement | Failed build | Input delays only | Selected repair |
| --- | ---: | ---: | ---: |
| Fast SCK hold slack (ps) | -66.153 | 175.160 | 175.077 |
| Worst hold slack (ps) | -66.153 | 81.342 | 81.014 |
| Worst setup slack (ns) | 25.640212 | 25.638823 | 25.638777 |
| Slow-corner slew / capacitance / fanout violations | 51 / 13 / 13 | 51 / 13 / 13 | 0 / 0 / 0 |

The [local verification report](../reports/day11_gds_repair.json) covers
the incremental replay, nominal RC extraction at three library corners and
the post-fill pin simulation. The two-core mailbox test passed on the routed
netlist. Netgen reported a unique match with zero LVS errors. All 96 Magic
overlap fragments matched the 34 SRAM power regions checked against macro
geometry. Both supply rails passed the connectivity check with the verified
analysis-only SRAM model.

KLayout reported zero markers in the main minimum-rule deck. The separate
density deck still flagged Metal2, Metal3, Metal4 and TopMetal1, as on Day 10.
The [assembly preview](../docs/density.md) reproduced all four global minimum
markers and cleared them on an experimental copy. The submitted macro must
remain free of assembly fill. Final density requires the filled shuttle GDS.

The [repaired GitHub build](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/50765913625)
passed GDS, Tiny Tapeout precheck and gate simulation at `bc4b02b`. Both repair
flags were set. The extracted timing matched the selected repair above.

The subsequent local checks keep the same routed circuit. The build now
compares every Magic overlap against the verified SRAM crossings and checks
continuity on both supply rails. Moving a single edge by 5 nm in a copy of
the report failed the check even with the original 96 fragments. The routed
report collector now reads the SRAM power analysis and separates the router's
initial counts from the final counts after the input repair.

The corrected SPI testbench drives the first SCK edge one simulator tick
before and after a sampling edge in separate transactions. It exercises the
eight-clock minimum CS setup. All 23 serial and eight controller fault cases
passed. Shorter windows reduced the number of sampled GPIO checks, giving
21,513 serial checks and 1,107 controller checks on rerun.

To reproduce, extract `GDS_logs` from run 50740383890 and set `run` to its
`runs/wokwi` folder. Use the pinned LibreLane image and CMOS5L PDK in the
report. Run the following from the repository root, using a fresh output
directory and a PDK_ROOT containing `ihp-sg13cmos5l`.

```sh
out=reports/local/mailbox-replay
python3 tools/replay_electrical.py "$run/46-project-inputholdrepair" "$run" \
  "$PDK_ROOT/ihp-sg13cmos5l" "$out"
```

This stops before fill. For local signoff checks, update the original runner
paths in `$out/state.json` to the extracted artifact directory and resume the
merged configuration at `Odb.RemoveRoutingObstructions`. Compare both runs
using `tools/compare_electrical.py` and run `tools/run_routed_gates.py` on
the new run directory.

### Next checks

Day 12 should capture occupancy at the failure edge. Live status can change
before the host reads it. Test this with simultaneous failures, delayed reads,
acknowledgments and timestamp wrap. The independent monitor and full protocol
workloads remain open.

AI assisted the design, implementation, tests and documentation. The bounded
check covers one FIFO in isolation. The simulation uses functional models and
independently driven digital inputs. It establishes no physical pad timing,
clock limit or hardware protocol rate.
