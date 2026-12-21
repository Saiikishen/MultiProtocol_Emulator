# Day 6 Serial programming and validated image loading

12 December 2026. The two cores now have a serial host path in
`src/mpe_system.v`: external SPI pins feed packet validation, image loading,
control and status readback. Programs are written through the real SRAM
adapters. The system also contains a shared 32-bit timestamp, synchronized
protocol inputs and reset-release logic.

This is the functional emulator integration. `src/project.v` and `info.yaml`
still describe the Tiny Tapeout adder baseline. Connecting the emulator to the
fabrication flow requires the real SRAM physical views, power connections and
clock constraints; the existing passing GDS does not validate this new system.

## What changed

- [SPI transport](../src/mpe_spi_link.v): mode 0, MSB-first requests, READY,
  complete-byte checking, saturating length checks and response replay.
- [Host controller](../src/mpe_host_controller.v): all 14 host commands,
  packet CRC, sequential image uploads, complete-image CRC, coherent status
  and snapshots, and acknowledged SRAM operations.
- [System integration](../src/mpe_system.v): connects the serial path to both
  cores, adds the timestamp and input synchronizers, and releases outputs on
  reset or disable.
- [Serial regression](../test/host/README.md): independently checks bytes,
  CRCs, state changes and execution through the external SPI pins.
- [Reproducible runner](../tools/run_host_rtl.py) and
  [GitHub workflow](../.github/workflows/host.yaml): actual pinned SRAM models,
  simulation, generic synthesis and source/artifact provenance.

## Loading is now validated in hardware

The Day 5 core COMMIT remains a trusted internal operation. Day 6 places the
validation controller in front of it. A complete request must have the right
framing, version, length and packet CRC before any command effect is issued.
BEGIN declares 1..256 words and invalidates the stopped target's old image.
WRITE_PROGRAM accepts only contiguous chunks of 1..8 words within that declared
length. The upload cursor and rolling image CRC advance only after all writes
in the validated chunk are acknowledged.

COMMIT_PROGRAM requires all declared words and the correct whole-image CRC.
Only then does the controller invoke the core's internal COMMIT and make the
image startable. Raw malformed instructions may still be loaded; the existing
execution-time illegal-instruction rule diagnoses them. Data transfers use
1..16 words and validate the full address span before accessing SRAM.

Only one host operation can be outstanding. Serial reception and response
fetching do not stop the executing engines. Memory commands target a stopped
core; STATUS and READ_SNAPSHOT capture control registers without using its
SRAM port. START_BOTH validates both entries before issuing one dual-start
operation. This host SPI transport is separate from the planned firmware SPI
controller demonstration on the programmable lanes.

## Interrupted transactions and recovery

A request takes effect after its CS window ends and validation finishes.
Partial final bytes, excess bytes and bad CRCs do not execute a command. READY
becomes high only when the complete response, including its CRC, is frozen.
Fetch that response in a separate CS window containing exactly 40 zero bytes.

Short, long or partial fetches retain the same response for replay from byte
zero. A nonzero fetch marker is ignored. Traffic that begins while the command
processor is busy stays ignored for that entire CS window, even if READY rises
partway through it. These rules prevent a response from changing transaction
type halfway through a transfer. Sequence numbers correlate responses; they
do not deduplicate repeated requests.

The controller bounds its wait for a downstream acknowledgment. An impossible
bus error or missing acknowledgment returns `INTERNAL_ERROR=16`. This is an
integration failure requiring reset/reload; it cannot undo already acknowledged
writes. Normal packet/command validation failures are detected before writes.
The host decoder also recognizes the core's `MEMORY_RESPONSE=7` snapshot cause.

## Reset and serial timing

Asserting reset or taking `ena` low releases all output enables and resets the
host and cores. Disable is destructive in this system: it discards upload,
program-valid and response state. Re-enabling requires configuration and reload.
SRAM bits are not erased. Initialize data before reading it; there is no
per-word initialized-data tracking in hardware.

Reset assertion is asynchronous and release passes through two system-clock
registers. Both cores observe the same two-stage synchronized lane inputs and
the same timestamp counter. The serial link separately synchronizes CS, SCK
and MOSI; every sequential block runs on the system clock.

For the functional serial contract, keep each SCK high/low interval and each
CS setup/hold/high-gap interval at least **eight system-clock periods**. Keep
CS high and SCK low through reset/re-enable, then allow reset release and the
idle interval before sending a request. MOSI must meet the setup/hold rules in
the [SPI transport contract](../docs/spi-link.md). These ratios are digital test
assumptions, not a characterized ASIC SPI frequency. Metastability, pad timing,
synchronizer placement and extracted timing still require physical review.

## Verification and reproduction

Use Linux/WSL with Python 3.11+, Icarus Verilog and Yosys:

```sh
python3 -m unittest discover -s tests -v
python3 tools/run_host_rtl.py
python3 tools/run_core_rtl.py
```

After fetching the pinned SRAM models once, add `--offline` to either RTL
runner. The host runner checks serial integration with actual SRAM models and
separately injects downstream bus errors into the controller. It then checks
that generic synthesis retains both SRAM instances, infers no latches and uses
the system clock for all flip-flops. Generic cells are not mapped ASIC area.

The local results are:

| Check | Result |
| --- | --- |
| Serial system with actual SRAM models | 19 scenario groups, 18,147 runtime checks passed |
| Controller with injected downstream failures | 6 scenario groups, 789 checks passed |
| Existing instruction regression | 369 scenarios, 200,827 edges, 602,481 packed-state/response comparisons passed |
| Python model, host and evidence tests | 76 tests passed |
| Generic system synthesis | Two SRAM macros retained; 33,512 generic cells including 2,156 flip-flop cells; no inferred memory or latches; all flip-flops use `clk` |

[The host report](../reports/host_rtl_v0.1.json) and
[core regression report](../reports/day6_core_regression.json) identify the tested
source files, tools, PDK models and exact results. Runtime checks include repeated
pin intervals and packet bytes; they are not independent formal properties.
The instruction regression complements the serial tests by comparing individual
instruction edges against the Python machine.

Icarus reported five expected sensitivity notices for the two-entry upload
tracking arrays. Yosys reported four array-to-register conversions for those
small tracking arrays and the CPU register file, with zero structural problems.
The real SRAM banks remain macro instances. The larger generic system count
includes serial buffers and packet/control logic; it is not a measured physical
area or evidence that the complete emulator fits inside 8x4 tiles.

GitHub reproduced these results at source commit
`6551a95c5aa3eafe0d183038870edee3341d5e1a`. The
[serial host](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/48940160847),
[core regression](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/48940163354)
and [Python model](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/48940166094)
workflows all passed. Downloaded artifacts match the local source hashes,
simulation results, core vectors and generic synthesis structures.
[Saved CI evidence](../reports/day6_ci.json) records the tested revision, run links
and artifact checksums.

## Learning walkthrough

1. Follow a request bit from MOSI through synchronization, byte collection and
   CS deassertion. Explain why the transport cannot execute a command early.
2. Follow the CRC engine through packet validation, rolling image CRC and
   response construction. Check the byte ordering using the literal test cases.
3. Trace a two-word SRAM write through request pulses and acknowledgments.
   Locate the edge where the upload cursor changes and the response becomes valid.
4. Compare incomplete upload, incorrect image CRC and a successful COMMIT.
   Check that only the last makes the target executable.
5. Interrupt a response fetch and repeat it. Observe that the response bytes
   remain frozen while the other core and timestamp continue advancing.
6. Run GPIO activity while serial traffic loads the peer. Compare edge intervals
   with the documented core instruction timing.
7. Inspect the synthesized top: its clocks must all trace to `clk`, and both
   SRAM macros must remain present behind the serially accessible cores.

## Next gate

Connect the tested system to the actual Tiny Tapeout wrapper and source list,
integrate authoritative SRAM physical/timing/power views and run an early 8x4
emulator build. Record clock constraints, retained logic, placement, routing
and timing before claiming fit or supported protocol rates.

Complete the real host adapter/driver, mailboxes, independent timing monitor,
full protocol firmware and stateful I2C fault demonstration afterward as their
dependencies permit. The [project checklist](../docs/project-status.md) tracks
those remaining acceptance gates. The existing PDF remains the historical
Day 4 snapshot. AI assisted implementation and tests; independent CRC checks,
fault injection and the separate model regression provide the saved evidence,
without replacing FPGA, gate-level or silicon verification.
