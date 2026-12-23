# Day 12 — FIFO counts at first failure

When a program times out, the other core can keep transferring words while
the host fetches the error. Each core now saves both queue counts on the
same edge as its first failure. The host can read a single record even if
the queues have since drained or been cleared.

## Observe the difference through the pins

The [wrapper test](../test/test.py) starts the Day 11 worker and client,
stops the client on core 1, then loads the five-instruction
[failure example](../firmware/examples/mailbox_failure.asm) on that core.
Core 0 remains in its idle loop. Counts always appear in sender order.

| Event | Live 0→1, 1→0 | Saved on core 1 |
| --- | --- | --- |
| One completion token remains from the worker | 1, 0 | Empty record |
| Core 1 sends two words | 1, 2 | Empty record |
| Third SEND at PC 2 times out | 1, 2 | MAILBOX_FULL, 1, 2 |
| Core 1 receives the completion token and halts | 0, 2 | MAILBOX_FULL, 1, 2 |
| Host reads the snapshot over SPI | 0, 2 | MAILBOX_FULL, 1, 2 |
| Wrapper is disabled and re-enabled | 0, 0 | Empty record |

The test checks the final live and saved pairs through the external pins in
both RTL and mapped simulation. The intermediate rows follow the instruction
sequence. The host also verifies that core 0 has no record.

## Read the record

Send `READ_SNAPSHOT_EXT` (`0x42`) to core 0 or 1 with zero address, zero count
and no payload. Wait for READY and fetch the existing 40-byte SPI window.
The decoded **payload** contains 14 bytes.

| Offset | Field |
| --- | --- |
| 0–3 | Valid, cause, source core and sampled GPIO |
| 4–7 | Program counter, little-endian |
| 8–11 | Shared timestamp, little-endian, modulo 2³² |
| 12 | Saved words sent by core 0 to core 1, from 0 to 2 |
| 13 | Saved words sent by core 1 to core 0, from 0 to 2 |

An absent record returns fourteen zero bytes. The original
`READ_SNAPSHOT` (`0x40`) still returns the first twelve bytes. Neither read
clears the record. `MAILBOX_STATUS` (`0x50`) reports the live pair at dispatch.
The [host contract](../docs/host-interface.md) describes framing and errors.

## Capture and acknowledgment

- The [core](../src/mpe_core.v) samples the registered counts before any
  transfers on that edge. A receive that times out alongside the first
  peer send sees an empty FIFO. A send that times out alongside a pop
  from a full FIFO sees two words. Both cores observe the same pair.
- Each record gains four bits, two per direction. New failures preserve
  a valid record until firmware ACK, host ACK or reset. A failure on the
  same edge as an accepted host ACK replaces the old record. Clearing the
  queues or reloading an image leaves the saved counts intact.
- The [serial test](../test/host/README.md) interrupts a fetch while firmware
  acknowledges and captures another failure. Retrying the transfer returns
  the original response. A new command sees the replacement.
- The [differential test](../tools/generate_core_vectors.py) checks simultaneous
  failures at tick `0xfffffffc`. At tick zero an ACK, a new timeout and a
  peer send coincide. The replacement contains [1, 1] while live counts
  become [1, 2]. The other core keeps its original record.

## Local results

| Check | Result |
| --- | --- |
| Verilator and Python | Project lint passed and 142 tests passed, including the electrical replay regressions |
| SRAM | 10 cases and 16,209 checks with the two pinned models |
| Dual-core differential | 415 cases, 339,034 edges and 1,017,102 comparisons across all 31 opcodes |
| Serial host | 25 cases and 22,636 checks |
| Controller fault handling | 9 cases and 1,237 checks |
| Bounded formal | FIFO and record assertions passed for ten steps. Both reachability queries found witnesses. |
| External pins | RTL and mapped gates each passed the same test over 10,257,025 ns of simulation |

The [verification report](../reports/day12_verification.json) records source
hashes, tool versions and the mapped netlist digest. The [formal test](../test/core/snapshot_formal.v)
uses one production core with unconstrained inputs after initial reset.
The host ACK replacement witness occurred at step 9. The second Yosys query
deliberately falsifies the claim that replacement is impossible.

## Reproduce locally

Use Python 3.11 or later, Icarus Verilog, Verilator, Yosys, Make and the
[pin test dependencies](../test/requirements.txt). Run from the repository root.

```sh
python3 -m unittest discover -s tests
make -C test lint
python3 tools/run_memory_rtl.py
python3 tools/run_core_rtl.py
yosys -s test/core/mailbox_formal.ys
yosys -s test/core/snapshot_formal.ys
python3 tools/run_host_rtl.py
make -C test
python3 -m cocotb_tools.check_results test/results.xml
python3 tools/map_emulator.py --output reports/local/day12_area.json
```

For the mapped pin test, use Icarus 13 with the matching CMOS5L PDK in
a fresh checkout. Copy the generated `reports/local/day7-audit/gate_level_netlist.v`
to `test/` and follow the [gate test instructions](../test/README.md).

## Physical status and next work

The [area estimate](../reports/day12_area.json) includes 18,034 standard
cells and both SRAM outlines. Estimated occupancy rose from
[32.9754%](../reports/day11_area.json) to 33.2064% of the 8×4 die, an
increase of 0.2310 percentage points. Mapping can change logic throughout
the design. This estimate excludes placement, the clock tree and routing.

The [first Day 12 build](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/51105399024)
stopped after timing analysis. The new placement no longer matched the
Day 11 repair. Input delays protected all eleven sampled inputs. The
post-fill reports still identified 64 distinct nets with slew, capacitance
or fanout violations.

The [measured repair](../tools/snapshot_electrical_targets.json) adds 78
buffers and one antenna diode. To reproduce it, use the
[replay tool](../tools/replay_electrical.py) with the original
`46-project-inputholdrepair` directory, the matching `runs/wokwi` directory
from the failed build, the CMOS5L PDK and a fresh output directory.
The tool reads the checkpoint in `incremental/` before applying the input
delays once. Resume the local measurement through `OpenROAD.STAPostPNR`.

The [local post-fill results](../reports/day12_gds_repair.json) show zero
routing and antenna violations and no setup, hold, slew, capacitance or
fanout violations at any of the three nominal RC corners. Minimum slack
was 95.181 ps for hold and 25.538894 ns for setup at a 50 ns period.
The [GDS workflow](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/workflows/gds.yaml)
checks the complete build, Tiny Tapeout precheck and routed gate simulation.

The optional [iCE40UP5K build](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/51105643605)
requires 9,636 logic cells on a part with 5,280. The ASIC repair leaves the
RTL and FPGA target unchanged. The independent monitor and its own record
remain open.

AI assisted implementation, tests and documentation. Independent checks
used literal SPI payload expectations, the Python cycle model, the production
RTL, bounded SAT queries and the mapped gate netlist.
