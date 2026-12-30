# Development checklist

Updated 30 December 2026. Historical starting notes remain in [Day 1](../daily_updates/Day1.md).

Run the [digital regression](regression.md) with `python3 tools/run_regression.py`.
The [formal checks](formal-checks.md) document the assumptions behind each proof.

See the [complete progress summary and remaining checklist](project-status.md)
for current status. The [PDF with interactive checkboxes](../output/pdf/MultiProtocol_Emulator_Progress_and_Checklist.pdf)
is generated from the same checklist with `python3 tools/build_status_pdf.py` and ReportLab.

## 1. Establish the 8x4 toolchain baseline

- [x] Run the unchanged adder test locally; save simulator/tool versions.
- [x] Pass Verilator lint and the Yosys structural check.
- [x] Pass the new repository's RTL test and documentation workflows.
- [x] Complete 8x4 GDS generation with the pinned CMOS5L flow.
- [x] Pass Tiny Tapeout precheck and gate-level simulation on that build.
- [x] Save the run ID, source SHA, artifacts, warnings and physical results.

A passing combinational example validates the flow, not the proposed emulator.
Do not infer a core frequency or SRAM feasibility from this result.

The completed checks used source `6327d96528f02c483ecdad33ee30d942260b8e52`.
Cloud evidence: [RTL test](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/44458164499)
and [documentation](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/44458164455).
The [physical workflow](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/44458164500)
completed successfully. Its 10 precheck cases and one gate-level test passed.
[Saved results](../reports/baseline_results_8x4.json) identify the source, PDK,
GDS checksum, physical metrics and warnings. Downloaded raw artifacts remain
under ignored `reports/local/cloud/8x4/` in the local working copy.

Warning disposition: clock-tree warnings are expected for the combinational
adder, and generic fallback SDC provides no core-frequency evidence. KLayout
DRC skipped inside hardening is covered by the separate passing CMOS5L precheck.
OpenROAD's unsupported LEF rule warnings, absent long-wire threshold and absent
IR-drop voltage-source locations remain recorded limitations. Power-pin/antenna
metadata warnings are retained; the flow/precheck passed. Review these again
with real memories and sequential RTL, rather than treating them as waived.

## 2. Define the programmable engine before RTL expansion

- Write instruction encodings and cycle-by-cycle behavior, including memory
  read latency, arithmetic, shifts/XOR, branches, pin reads and writes.
- Define reset/program-valid behavior and host load/start/stop/readback commands.
- Define output ownership, open-drain behavior and synchronization assumptions.
- Measure the UART, SPI controller and I2C controller programs and their data buffers.
- Choose memory views, capacities and ports from actual available CMOS5L macros
  or measured flip-flop implementations; do not assume automatic SRAM inference.

Deliverable: architecture/ISA v0.1, pin/register maps, executable model and a
minimal assembler, with explicit unresolved choices.

Day 2 introduced the [instruction and cycle contract](isa-v0.1.md), two-core
Python model, assembler, UART TX example, SCL release/wait primitive and
behavioral tests. The [current example measurements](../reports/model_examples_v0.1.json)
also cover the [bit counter](../firmware/examples/bit_count.asm) used in dual-core tests.

Day 3 adds the [host command contract](host-interface.md), byte-level loader
model/client, [pin map](pin-map.md), [candidate SRAM mapping](memory-plan.md),
adversarial transfer tests and a host-loaded two-core demo. Read the
[Day 3 walkthrough](../daily_updates/Day3.md) for the commands and expected results.

Review physical SPI/CDC timing, SRAM placement and power, complete firmware
capacity and monitor parameters as logic grows. [Day 11](../daily_updates/Day11.md)
sets the FIFO depth at two 16-bit words in each direction.
The integrated design uses one SRAM macro per core. Physical feasibility
depends on the implementation evidence for the actual emulator.

## 3. Build and measure the feasibility skeleton

Day 4 completes the standalone SRAM adapters and their functional/structural
checks: 10 scenarios, 16,209 checks, 500 seeded cycles and two retained macro
instances. See [Day 4](../daily_updates/Day4.md) and the [memory interface](memory-rtl.md).
At that milestone there was no integrated processor or SRAM physical build.

Day 5 adds one reusable core implementing all 29 provisional operations and two
instances connected to the private SRAM adapters. Local checks pass 369 cases,
200,827 clock edges and 602,481 comparisons against the Python oracle, plus
73 Python tests. Yosys structural checks pass and retain two SRAM instances.
See [Day 5](../daily_updates/Day5.md), the [core/control contract](core-rtl.md) and
[saved results](../reports/core_rtl_v0.1.json). These are functional and generic
synthesis results, not emulator placement, routing or clock-rate evidence.

Day 6 adds `mpe_system`: serial SPI framing, all host commands, packet/image CRC,
complete-image loading, frozen responses, a shared timestamp and synchronized
inputs/reset release. Read [Day 6](../daily_updates/Day6.md), [host RTL](host-rtl.md),
[SPI timing assumptions](spi-link.md) and the [serial report](../reports/host_rtl_v0.1.json).
Its serial acceptance checks are recorded separately from the Day 5 core tests.
The eight-system-tick SPI interval assumptions are digital functional limits;
physical CDC, pad timing and operating frequency still require validation.

[Day 7](../daily_updates/Day7.md) connects this system to the Tiny Tapeout wrapper. Its
[pin-level test](../test/README.md) passed locally using the project source
list in [info.yaml](../info.yaml). The test loads both cores through SPI,
observes simultaneous GPIO activation, reads back a sampled input from SRAM
and verifies disable and restart behavior. See Day 7 for the separate physical
build results and decisions.

- [x] Implement one reusable core and instantiate two copies with private state,
  direct synchronous controls and observable execution/failure state.
- [x] Test the exact pinned SRAM wrapper's windows, masks, synchronous read
  latency, reset, ownership and two simultaneous private accesses.
- [x] Verify core instruction/memory timing and safe stop/start/port handoff
  through the direct control interface, including cancellation of an EXEC store.
- [x] Compare both cores against the model, including malformed instructions,
  waits/deadlines, first-failure capture, ownership and peer execution.
- [x] Pass Day 6 loader tests: the serial controller validates
  written-word completeness, chunk order and image CRC before direct COMMIT.
- [x] Pass host framing/CRC/READY tests for truncated bit/byte frames,
  reset during transfers, response replay and asynchronous SCK/CS boundaries.
- [x] Load distinct programs through host pins, exercising execution,
  memory and I/O while the peer continues.
- [x] Connect the timestamp, reset and synchronized I/O system to the Tiny
  Tapeout wrapper and verify the public pins in RTL.
- [ ] Compare one core, two cores and diagnostics-inclusive builds using identical
  8x4 boundaries, flow versions and clock constraints.
- [ ] Inspect retained netlist state, memory views, placement, routing and timing.
- [ ] Record missing logic and its budget before deciding whether the complete
  dual-core architecture remains feasible.

Only after this gate should protocol and diagnostic implementation expand.

## Evidence rules

Each result identifies its source SHA, parameters, tool versions and exact
commands. Keep simulation, formal, FPGA and silicon results distinct. The final
submission includes a verification write-up describing AI use and independent
checks. Do not mark checklist items complete based only on plans or old runs.
