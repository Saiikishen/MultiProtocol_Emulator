# Firmware and memory capacity

## Day 24 transfer limits

Keep **256 instruction words and 256 data words per core** for the current
firmware. The [largest program](../reports/day24_capacity.json) leaves
98 instruction words free. At maximum length, UART RX, SPI, I2C and the
bit counter use every data word in their respective banks. The memory
adapter fixes the boundary between the two windows. Increasing the
payload limit would require a new buffer layout or a change to that adapter.

| Firmware | Instructions | Maximum payload | Data addresses at that limit | Free data words |
| --- | ---: | --- | --- | ---: |
| [UART TX](uart.md) | 29 or 31 | 253 bytes | Count at 0, bytes at 1–253 | 2 |
| [UART RX](uart.md) | 49, 55 or 52 | 253 records | Limit at 0, records at 1–253, false starts at 254, count at 255 | 0 |
| [SPI controller](spi-controller.md) | 56 or 53 | 254 bytes each way | Count at 0, TX replaced by RX at 1–254, completed count at 255 | 0 |
| [I2C controller](i2c-controller.md) | 158 | 125 bytes each way | Address and counts at 0–2, TX at 3–127, RX at 128–252, counts and status at 253–255 | 0 |
| [Bit counter](../firmware/examples/bit_count.asm) | 18 | 254 bytes | Count at 0, bytes at 1–254, result at 255 | 0 |

### How to read the results

The [assembly sweep](../tools/program_capacity.py) builds 79 profiles.
These include 11 static examples, 18 UART programs, 40 SPI programs, three
I2C timeout settings and seven WAIT benchmark programs. UART TX/RX use
29/49 words for 8N1, 31/55 for 8E1 and 29/52 for 8N2 at 9600, 19200 and
115200 baud. SPI modes 0 and 2 use 56 words, modes 1 and 3 use 53. Each
mode includes eight combinations of timing extremes and two common
profiles. I2C uses 158 words at timeouts of 1, 256 and 65,535 ticks.
These are image sizes. The maximum transfers use the settings below.

The [cycle model test](../tools/check_capacity.py) loads both cores
through the binary host model, initializes every data word, records the
addresses of each executed load and store and reads both banks back.
It checks the expected sets of read and write addresses separately.
For example, an unexpected store to an unused address fails the test
even if the stored value matches the original marker.

- UART transmits and receives different streams in each of the three
  formats at 115200 baud. The input source uses an independent fractional
  clock. The test checks each output tick, each record and both counters.
- SPI runs all four modes with 50/63/57 ticks for half-period, setup and
  hold. The target returns the inverse of each transmitted byte.
- I2C writes 125 bytes to address `0x50`, issues a repeated START and
  reads 125 bytes with a final NACK. The target stretches one clock by
  37 ticks. The test checks all 2,268 address, payload and ACK clocks.
- During each SPI and I2C run the other core counts set bits in a full
  254-byte buffer. The bit counter assumes its caller supplies a valid length.

The model also writes **35 invalid length combinations** directly into
firmware headers. Zero-length UART and SPI requests, empty I2C requests,
one-over-limit counts and 65,535 are rejected before any payload access.
UART TX can drive idle high while checking. UART RX and SPI clear their
counters. I2C clears both counts and reports status 5.

The [seven direct RTL tests](../test/core/README.md#full-buffer-tests)
repeat representative boundaries with the pinned functional SRAM models.
They read back the uploaded instructions as well as every data word.
These tests cover digital behavior. Pad timing, physical SRAM timing and
board operation need separate evidence.

### Reproduce the checks

From the repository root on Linux or WSL with Python 3.11+ and Icarus Verilog,
run the following commands. Add `--offline` to the RTL command when both
verified SRAM models are cached. The [complete regression](regression.md)
also performs both comparisons.

```sh
python3 tools/check_capacity.py
cmp reports/day24_capacity.json reports/local/day24/capacity.json
python3 tools/run_capacity_rtl.py
cmp reports/day24_capacity_rtl.json reports/local/day24/rtl/capacity_rtl.json
```

## Day 3 memory capacity study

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
| [Bit counter](../firmware/examples/bit_count.asm), eight input bytes | 18 words / 72 bytes | 238 words | 10 words | 255 |

The bit counter reads a length from word 0 and one byte per word from words 1 through 254. It stores the total at word 255. The eight-byte example therefore uses ten data words and leaves the GPIO pins free for the other core. See the [current memory budget](project-status.md) for the UART, SPI and I2C programs.

## Alternatives and decision gates

Separate program and data macros per core preserve the logical split and can reduce unused word bits. They introduce four macro placements/power connections instead of two, and their total area depends on which fixed macros actually exist. No 256x16 or 256x32 physical macro is selected merely because the logical arrays have those dimensions. Verify exact views before comparing area. A larger 32-bit macro per core would create real growth space at the cost of area and access timing. Halfword packing is another design change with addressing/mask complexity; it is outside the current mapping.

The final macro choice remains open until these checks pass:

1. Implement a minimal dual-macro wrapper with exact black-box names and pinned simulation views. Test first/last program and data addresses, both bit masks, read latency, reset/reload, unknown reads, and both cores accessing memory on the same edge.
2. Differentially check FETCH/EXEC/LOAD and ST scheduling, host access rejection during execution, safe stop/restart, and loading core 1 while core 0 continues its timing test.
3. Declare GDS/LEF/CDL/Liberty views in the pinned Tiny Tapeout flow. Include the wrapper plus shared SRAM model in RTL and gate-level simulation; use the documented `FUNCTIONAL` mode for functional testing, not as timing evidence.
4. Choose legal orientations/halos and power connections for `VDD!`, `VDDARRAY!`, `VSS!`. Check Metal4 strap overlap, shorts/opens and signal-pin access. Do not infer legal placement from the outline percentage.
5. Run synthesis and full place-and-route with real core/host/checker estimates, then inspect setup/hold, clock-tree and routing results, DRC/LVS/antenna/precheck and gate-level tests. Record exact source/PDK/action hashes and disclose corner substitutions.
6. Re-measure UART, SPI and I2C workloads and monitor storage. Resize before hardware freeze if either program or data budget is insufficient. Repeat the physical checks on the integrated design.

## Reproduce the report

From the repository root, run `python tools/report_model.py`, then `python tools/report_memory.py`. Run the focused checks with `python -m unittest discover -s tests -p test_memory.py -v`. Both scripts use the Python standard library.

CI can use its freshly generated artifact explicitly: `python tools/report_memory.py --model-report reports/local/model_examples.json --output reports/local/memory_plan.json`. The selected model report is hashed and its executable inputs checked in the same way as the default tracked report.

The memory report hashes the local model/example inputs, the exact example report, the physical baseline summary and its own generator. It rejects changed executable example inputs or a different baseline PDK revision until the evidence is refreshed. Tests cover capacity boundaries, sparse addresses, insufficient word width, one-word overflow, stale source evidence and PDK revision drift. `reports/memory_plan_v0.1.json` is a reproducible planning artifact, not an SRAM acceptance report.
