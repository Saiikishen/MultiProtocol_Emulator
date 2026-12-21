# Day 3 memory capacity study

[Day 7](../daily_updates/Day7.md) integrates this memory organization in the fabrication top. The study below records the original sizing decision.

Checked 2026-11-28. The candidate is **one private 512 x 32 single-port SRAM per core**, with disjoint program and data windows. Keep the software contract at **256 x 32-bit instructions and 256 x 16-bit data words per core** until real firmware and a routed SRAM prototype justify a change. Two cores need 3 KiB of logical storage; this mapping allocates 4 KiB physically. At the time of this study the SRAM and processor RTL were still pending.

The competition FAQ permits multiple IHP SRAM macros when the complete design fits and passes Tiny Tapeout precheck. It does not certify this project's implementation. [Organizer FAQ](https://blog.janestreet.com/protocol-emulator-asic-competition/#faq)

## Logical capacity and address mapping

| Per core | Logical addresses | Physical SRAM addresses | Width used |
| --- | --- | --- | --- |
| Instructions | 0..255 | 0..255 | All 32 bits |
| Data | 0..255 | 256..511 | Bits 15:0 |

The two logical address spaces remain distinct. For this fixed candidate, the wrapper forms the 9-bit SRAM address from a program/data selector and the 8-bit logical address. Data instructions cannot address the program window. Host range checks must happen before truncating addresses. Reject a 257-word image, address 256, and a burst that crosses an address-space boundary.

Use full-word masks for program writes and the lower-half mask `0x0000ffff` for data writes; ignore the upper half of data reads. Unwritten bits remain unknown. There is no hardware RAM-reset promise. Reset clears control state, prevents execution, and requires a fresh image before starting. Runtime data must be initialized by the host or firmware before it is read.

Across both cores, program storage is 2,048 bytes and logical data storage is 1,024 bytes. The macro allocation has 1,024 bytes of unused upper data halfwords. **There are no unallocated physical words** in a 512-word macro under this mapping. The padding is not a trace buffer, packet queue, or firmware-growth reserve. Registers, snapshots, event records, host buffers and checker state need separate budgets.

## Why one port per core can work

The current software model separates FETCH and EXEC; LD adds LOAD. A candidate wrapper can preserve that schedule as follows:

| Core phase / sampling edge | SRAM operation | Next use |
| --- | --- | --- |
| FETCH | Read program address at the rising edge | SRAM output settles after the edge; EXEC decodes it during the following cycle |
| EXEC, ordinary operation | No SRAM operation | Commit registers/pins at the execution edge |
| EXEC, LD | Read the translated data address | Commit the returned low halfword at the following LOAD edge |
| EXEC, ST | Write the translated data address and low-half mask | Next phase is FETCH |
| Stopped core, host write/read | Host owns that core's port | Finish the memory transaction before acknowledging completion/start |

Ordinary instructions and ST remain two model ticks; LD remains three. The RTL must actually present the address and enables **before** the sampling edge. Registering a FETCH request only at that edge, or inserting an extra instruction-register stage, changes latency. Verify edge-by-edge against the PDK behavioral model before freezing the ISA timings. Decode-to-data-address setup and SRAM-clock-to-execution paths must close timing after routing; the software schedule alone proves neither.

Both cores have their own SRAM and can fetch on the same clock. A single shared one-port SRAM across both cores would require arbitration/stalls and invalidate the present independent timing contract. The macro's BIST interface selects the same internal port; it is not a second concurrent host port. Reject host accesses to a running core, while allowing the other stopped core to be loaded without stalling the running one. Stopping must quiesce pending accesses before handing over ownership. The host SCLK must never directly clock the SRAM; synchronized commands are applied on the core clock.

## Candidate macro: source evidence

The baseline flow uses IHP-Open-PDK revision **`89d42ee6d2fd9b50b86a1aada6fee6673c3e6008`**. At that exact revision, `ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram` is a symlink to `../../ihp-sg13g2/libs.ref/sg13g2_sram`. The shared directory name alone is not evidence of an incompatible metal stack. Keep the exact revision pinned and run the CMOS5L flow/precheck with the actual macro. [Pinned CMOS5L library link](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/89d42ee6d2fd9b50b86a1aada6fee6673c3e6008/ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram)

`RM_IHPSG13_1P_512x32_c2_bm_bist` has 512 words, a 9-bit address and 32-bit data/mask. Its normal port samples on a rising edge; mask bits of one permit writes. Tie `A_DLY` high, disable BIST and tie unused BIST inputs low. The functional model updates its output after a sampled read edge. It has no RAM initialization/reset behavior. [IHP datasheet](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/89d42ee6d2fd9b50b86a1aada6fee6673c3e6008/ihp-sg13g2/libs.ref/sg13g2_sram/doc/RM_IHPSG13_1P_512x32_c2_bm_bist.txt), [shared behavioral model](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/89d42ee6d2fd9b50b86a1aada6fee6673c3e6008/ihp-sg13g2/libs.ref/sg13g2_sram/verilog/RM_IHPSG13_1P_core_behavioral_bm_bist.v)

The LEF origin is `(0, 0)` and the outline is **416.64 x 191.34 micrometers**. Signal pins are on Metal2; supply pins `VDD!`, `VDDARRAY!` and `VSS!` are on Metal4. Both positive supplies need connection to the design's power network. The inspected LEF uses Metal1..Metal4 and Via2; this is not a GDS layer audit. [Pinned LEF](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/89d42ee6d2fd9b50b86a1aada6fee6673c3e6008/ihp-sg13g2/libs.ref/sg13g2_sram/lef/RM_IHPSG13_1P_512x32_c2_bm_bist.lef)

The upstream tree contains GDS, LEF, CDL, datasheet, Verilog wrapper, shared behavioral model, and fast/typical/slow Liberty views for this macro. The generated report records each exact Git blob ID and source URL. Datasheet, LEF and both Verilog contents were inspected; GDS/CDL/Liberty were inventoried, not independently validated. Available SRAM Liberty corners are 1.32 V/-55 C, 1.20 V/25 C and 1.08 V/125 C. A flow corner labeled -40 C must not silently be presented as exact characterization when using the -55 C file. Review and document that mapping during integration.

Ken Pettit's organizer-linked CMOS5L example demonstrates the same macro family, Metal4 power hookup, orientation and gate-level model setup. It is an integration reference, not evidence that our different floorplan or timing passes. In particular, do not copy its coordinates or power assumptions without checking the pinned LEF and current tile grid. [Author's walkthrough](https://kdp1965.github.io/ihp-um-janestreet-prism/ihp_sram_macro.html)

## What the numbers do and do not show

The actual baseline 8x4 boundary is **1724.16 x 710.64 micrometers**, from its generated die bounding box. Two candidate macro outlines total **159,439.7952 square micrometers**, about **13.01%** of that rectangle. This excludes halos, power routing, signal access, cores, clock tree and all extra features. It is useful screening arithmetic; it is not a placement, routing, timing or power result. The original passing GDS/precheck belongs to the template adder, which contains no SRAM.

| Existing example | Program use | Program headroom at 256 words | Initialized data | Highest data address |
| --- | --- | --- | --- | --- |
| UART TX, one 0xA5 frame | 33 words / 132 bytes | 223 words | 0 words | None |
| I2C clock release/wait fragment | 9 words / 36 bytes | 247 words | 0 words | None |
| MODBUS CRC kernel, six-byte fixture | 22 words / 88 bytes | 234 words | 8 words | 255 |

The CRC fixture needs its current address span to reach 255 even though it initializes only eight data words. That output-slot choice can be changed; it does not establish a minimum RAM size. These examples do not implement UART RX, a complete SPI controller/target, a complete I2C stack, MODBUS RTU framing, timing-check event logging or the full fault campaigns. **None establishes that the final firmware fits.** Measure combined feature programs and worst-case buffers before freezing capacity.

## Alternatives and decision gates

Separate program and data macros per core preserve the logical split and can reduce unused word bits. They introduce four macro placements/power connections instead of two, and their total area depends on which fixed macros actually exist. No 256x16 or 256x32 physical macro is selected merely because the logical arrays have those dimensions. Verify exact views before comparing area. A larger 32-bit macro per core would create real growth space at the cost of area and access timing. Halfword packing is another design change with addressing/mask complexity; it is outside the current mapping.

The final macro choice remains open until these checks pass:

1. Implement a minimal dual-macro wrapper with exact black-box names and pinned simulation views. Test first/last program and data addresses, both bit masks, read latency, reset/reload, unknown reads, and both cores accessing memory on the same edge.
2. Differentially check FETCH/EXEC/LOAD and ST scheduling, host access rejection during execution, safe stop/restart, and loading core 1 while core 0 continues its timing test.
3. Declare GDS/LEF/CDL/Liberty views in the pinned Tiny Tapeout flow. Include the wrapper plus shared SRAM model in RTL and gate-level simulation; use the documented `FUNCTIONAL` mode for functional testing, not as timing evidence.
4. Choose legal orientations/halos and power connections for `VDD!`, `VDDARRAY!`, `VSS!`. Check Metal4 strap overlap, shorts/opens and signal-pin access. Do not infer legal placement from the outline percentage.
5. Run synthesis and full place-and-route with real core/host/checker estimates, then inspect setup/hold, clock-tree and routing results, DRC/LVS/antenna/precheck and gate-level tests. Record exact source/PDK/action hashes and disclose corner substitutions.
6. Re-measure complete UART/SPI/I2C/MODBUS workloads and event storage. Resize before hardware freeze if either program or data budget is insufficient. A clean small-wrapper run is an intermediate milestone, not final system sign-off.

## Reproduce the report

From the repository root, run `python tools/report_model.py`, then `python tools/report_memory.py`. Run the focused checks with `python -m unittest discover -s tests -p test_memory.py -v`. Both scripts use the Python standard library.

CI can use its freshly generated artifact explicitly: `python tools/report_memory.py --model-report reports/local/model_examples.json --output reports/local/memory_plan.json`. The selected model report is hashed and its executable inputs checked in the same way as the default tracked report.

The memory report hashes the local model/example inputs, the exact example report, the physical baseline summary and its own generator. It rejects changed executable example inputs or a different baseline PDK revision until the evidence is refreshed. Tests cover capacity boundaries, sparse addresses, insufficient word width, one-word overflow, stale source evidence and PDK revision drift. `reports/memory_plan_v0.1.json` is a reproducible planning artifact, not an SRAM acceptance report.
