# Day 4 SRAM adapter implementation and verification

30 November 2026. The project now has synthesizable memory-adapter RTL for two
private SRAM banks. Both banks use the exact IHP macro selected in Day 3 and
are tested against its pinned functional model. This establishes a checked
memory interface for the next processor and host-control implementation.

The Tiny Tapeout top is still the template adder. These new modules have passed
standalone functional and structural checks; they have not yet been integrated
with a processor, serial SPI loader or SRAM-containing physical build.

## What changed

- [Single-bank adapter](../src/mpe_core_memory.v): bounds checking, separate
  instruction/data windows, write masks, core/host ownership, synchronous read
  responses and reset suppression without erasing RAM.
- [Dual-bank wrapper](../src/mpe_dual_memory.v): two independent macro instances,
  simultaneous core accesses and one host port with checked core selection.
- [Interface contract](../docs/memory-rtl.md): exact ports, edge timing, ownership
  handoff, reset behavior and integration obligations.
- [Independent testbench](../test/memory/tb_memory.v): directed scenarios,
  unknown-value checks, a seeded reference scoreboard and complete bank readback.
- [Pinned model fetcher](../tools/fetch_sram_models.py) and
  [test runner](../tools/run_memory_rtl.py): exact upstream blob verification,
  simulation, generic synthesis and reproducible evidence.
- [Memory CI workflow](../.github/workflows/memory.yaml): reruns the hardware checks
  and uploads reports and logs. The existing model workflow covers the new
  evidence-tool tests as well.

The fetched IHP files retain their license notices and remain outside tracked
source. [Attribution](../ATTRIBUTION.md) records their origin. Our adapter does not
substitute a project-written RAM model for the vendor model.

## Verified behavior

The local run passed **10 scenarios and 16,209 assertion checks**, including
**500 deterministic randomized cycles** and a full readback of 1,024 physical
words across both banks. The [saved result](../reports/memory_rtl_v0.1.json) records
source hashes, exact vendor file hashes, tool versions, commands and case names.
All **71 Python tests** also pass: the previous 68 plus three evidence-tool tests.

Both [memory CI](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/46386324859)
and [model CI](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/46386329699)
passed at source `c6e435eb6d543d17bc61b02452f24889ad7ab82d`. Downloaded results
match the local source hashes and test outputs. [CI evidence](../reports/day4_ci.json)
records those runs. The [project summary](../docs/project-status.md) and
[interactive PDF checklist](../output/pdf/MultiProtocol_Emulator_Progress_and_Checklist.pdf)
cover all work through Day 4 and the remaining acceptance tasks.

| Check | Observed result |
| --- | --- |
| Addresses and windows | First/last instruction and data words stay distinct; full-width invalid addresses are rejected before narrowing |
| Write masks | Instructions use all 32 bits; data writes preserve the upper half and reads zero-extend the low half |
| Read timing | A request sampled at edge E returns data after E, available to consume at E+1, without another data register |
| Ownership | Running cores own their banks; host requests to running targets and core requests to stopped banks are rejected |
| Parallel access | Both core banks can operate on the same edge; a stopped peer can be loaded during continuous core traffic |
| Reset | Responses and requests are suppressed; existing RAM values are retained, and unwritten values remain unknown |
| Structure | Generic synthesis retains exactly two named IHP macros, with no inferred memory arrays or latches |

The test clock is a simulation stimulus, not a supported ASIC frequency.
`FUNCTIONAL` mode omits macro timing checks. Generic synthesis proves retained
structure, not mapped area, power-network correctness or physical timing.

## Reproduce it

Use Linux/WSL with Python 3.11 or newer, Icarus Verilog (`iverilog`, `vvp`) and
Yosys. The first command downloads only two pinned upstream Verilog files;
cached files are rechecked on every run.

```sh
python3 tools/run_memory_rtl.py
python3 -m unittest discover -s tests -v
```

For offline execution after the models have been fetched:

```sh
python3 tools/fetch_sram_models.py
python3 tools/run_memory_rtl.py --offline
```

If WSL networking is unavailable, run the fetcher with Windows Python in the
same checkout, then run the hardware test offline in WSL. The default cache is
`reports/local/pdk-sram/`; hardware reports and logs are in
`reports/local/memory-rtl/`. Do not edit the cached vendor files to make a test
pass: a hash mismatch is deliberately rejected.

The runner uses the real vendor wrapper and behavioral model for simulation.
For synthesis, it reads the wrapper with `-lib -DSYNTHESIS -DFUNCTIONAL`: the
vendor port declaration becomes a black box, while timing-only syntax and
simulation checks are excluded. It then synthesizes and inspects our wrapper's
netlist. This does not synthesize the vendor's functional RAM array into flops.

## Learn and inspect

1. Read the address mapping in `mpe_core_memory.v`. Explain why checking all
   16 address bits before taking the low eight prevents invalid accesses from
   aliasing into a valid word.
2. Trace a host write, a core instruction fetch and a core data read. Identify
   which controls must be stable before the sampling edge and when the returned
   data can be consumed by another sequential block.
3. Inspect the bit-mask tests. Understand why data reads return a known zero
   upper half even though the physical upper half may still be unknown.
4. Follow the nonowner-request tests and response-selector test. A rejected
   request must not interfere with the owner, and changing the next host target
   must not redirect the previous response.
5. Inspect `simulation.log` and `structural.log`, then compare their scope with
   the Day 1 physical report. They answer different questions.

The [SRAM contract](../docs/memory-rtl.md) links the exact IHP source views; the
[memory study](../docs/memory-plan.md) explains capacity, macro dimensions and
physical integration requirements.

## Next milestone

Implement the reusable core and connect this memory interface. Differential
tests must match FETCH/EXEC/LOAD, all opcodes, pins and fault behavior against
the software model. Integrate image validity and host run-control sequencing
before implementing real SPI/CDC and replacing the Tiny Tapeout top. Then add
actual macro views, power connections and constraints to the 8x4 physical flow.

AI assisted implementation and review. Validation uses an independent reference
scoreboard, adversarial cases, the actual pinned IHP functional models and
structural checks. Passing this module's tests is not full-system verification.
