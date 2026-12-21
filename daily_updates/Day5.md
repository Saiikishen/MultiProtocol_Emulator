# Day 5 Executing cores connected to real SRAM models

7 December 2026. This contribution implements the provisional instruction set
in reusable processor RTL and connects two cores to the Day 4 private SRAM
banks. The new prototype runs assembled programs and is checked against the
existing Python machine on individual clock edges.

The Tiny Tapeout fabrication top remains the original adder. The prototype
uses a direct synchronous control interface and a shared timestamp input.
Serial SPI, the complete image-validation loader, clock-domain crossings and
physical integration are still required before it can become the submitted chip.

## What changed

- [Processor core](../src/mpe_core.v): instruction decode, eight 16-bit registers,
  fetch/execute/load phases, GPIO, bounded waits, delays and first-failure state.
- [Two-core integration](../src/mpe_dual_core.v): shared controls and inputs,
  checked pin ownership, two private SRAM banks and simultaneous start.
- [Core contract](../docs/core-rtl.md): synchronous control operations, acceptance
  rules, state outputs, reset and host/core handoff behavior.
- [Differential vectors](../tools/generate_core_vectors.py) and
  [RTL testbench](../test/core/tb_core.v): compare the hardware's state with the
  existing executable model rather than substituting a new software ISA engine.
- [Verification runner](../tools/run_core_rtl.py) and
  [core workflow](../.github/workflows/core.yaml): pinned memory models, simulation,
  source hashes and generic synthesis checks.

## Timing and control decisions

An ordinary instruction still takes FETCH followed by EXEC. Data loads add a
LOAD edge; stores write on EXEC. The SRAM response is consumed without adding
an instruction-register stage that would silently change the timing contract.
Full addresses and reserved instruction fields must be validated before any
memory, register or GPIO side effect.

WAIT samples the event before deciding a timeout, including an exact-deadline
tie. SLEEP adds its stated number of stall ticks. Per-core counters make those
durations independent of the low 32-bit diagnostic timestamp wrapping. One
engine's wait does not stop the other engine.

Rejected control requests and snapshot acknowledgment do not pause execution.
An accepted STOP must suppress a pending store before the same SRAM sampling
edge; changing only the running flag after that edge would be too late.
Acknowledgment followed by a new fault on one edge lets the new capture win.

Program writes require an upload-active, stopped target. The direct COMMIT
operation is a trusted internal handoff: the future enclosing loader must
validate the complete image and CRC before issuing it. This is not the Day 3
serial command protocol implemented in hardware. The prototype's state ports
are internal verification/debug interfaces, not the proposed Tiny Tapeout pins.

## Verification results

The local regression passed **369 scenarios, 200,827 clock edges and 602,481
packed-state/response comparisons**, covering all 29 opcodes. These are bundle
comparisons, not independent formal properties. All **73 Python tests** also
passed. Coverage includes all 256 UART byte values, CRC fixtures, maximum-length
waits, timestamp wrap, simultaneous start, peer reload, pin protection and
STOP/reset on a store edge.

Generic synthesis retained **two actual SRAM macro instances**, 579 flip-flop
cells and 14,192 total generic cells, with no inferred memory or latches. Its
one warning converts the small eight-register CPU file into registers as
intended; it does not replace the SRAM banks. Structural checks reported zero
problems, and Icarus compilation emitted no warnings. Generic cells and the
testbench clock are not mapped ASIC area or an operating-frequency claim.

[The core RTL report](../reports/core_rtl_v0.1.json) records every case, tool version,
clock count, source hash, generated-vector checksum and pinned PDK model. During
verification, a reload case exposed a test-controller closure that invalidated
the wrong expected core. Correcting that oracle-side control bug restored the
intended BEGIN contract; the processor RTL did not need a change for it.

GitHub reproduced these results at commit
`8c743d1e6ebc3bbb2e5f83f9a4d52bfe702fb490`: both the
[core workflow](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/47767529740)
and [Python workflow](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/47767534352)
passed. Downloaded artifacts match the local source hashes, vector manifest,
simulation results and generic structure. [Saved CI evidence](../reports/day5_ci.json)
records the tested revision and artifact checksums.

## Reproduce the contribution

Use Linux/WSL with Python 3.11+, Icarus Verilog and Yosys. The first hardware
run fetches and verifies the same two IHP model files used in Day 4.

```sh
python3 -m unittest discover -s tests -v
python3 tools/run_core_rtl.py
```

After the models have been cached, use `python3 tools/run_core_rtl.py --offline`.
If WSL networking is unavailable, run `tools/fetch_sram_models.py` with Windows
Python in the same checkout before the offline Linux run. Logs, generated
vectors, netlist and report are saved under `reports/local/core-rtl/`.

Read the compiler or simulator log when a run fails. Do not change expected
traces to make an implementation error pass. Resolve whether the fault is in
the RTL, the existing model or the documented contract, and keep the chosen
behavior independently testable.

## Learning walkthrough

1. Trace a loaded instruction through the SRAM request, FETCH and EXEC edges.
   Check when operands are read and when register or pin effects become visible.
2. Trace LD and ST separately. Explain why LD needs the additional LOAD edge
   and how an accepted STOP prevents an EXEC-stage store from committing.
3. Compare instruction validation with `emulator/isa.py`. Invalid register
   indices, reserved fields and range errors must not alias to valid operations.
4. Follow WAIT at timeout zero, on the final deadline edge and across timestamp
   wrap. Distinguish timer progress from the timestamp captured for diagnostics.
5. Inspect both cores' traces during concurrent execution and peer programming.
   Identify which state is private and which control paths could accidentally
   introduce a stall.
6. Inspect the synthesized netlist summary. Two macro instances must remain;
   a behavioral RAM replaced by registers is not proof of SRAM integration.

## What remains

Integrate the serial SPI front end, validated image upload and shared timestamp
counter. Establish real input synchronization and reset release, then connect
the programmable core system to the Tiny Tapeout wrapper. Run an early 8x4
physical build with actual SRAM views, power connections and clock constraints.

Mailboxes, the independent timing monitor, complete protocol firmware and the
stateful I2C fault demonstration remain open. The first-failure implementation
here covers the core's current ISA faults and pin waits; it is not the complete
monitor/FIFO diagnostic feature set.

AI assisted implementation, test construction and independent review. The
verification compares actual IHP functional-model SRAM behavior and core RTL
against the existing model. Simulation and generic synthesis do not replace
gate-level tests, static timing or physical acceptance.
