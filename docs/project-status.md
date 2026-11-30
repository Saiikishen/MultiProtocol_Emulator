# MultiProtocol Emulator progress and remaining work

Status date: 30 November 2026

We are building a runtime-programmable, dual-core protocol emulator for the Jane Street ASIC competition. The project has a working software model, assembler, host-command model and small firmware examples. The Tiny Tapeout toolchain has produced a passing physical build of the template adder. Day 4's standalone SRAM adapter RTL passes functional and structural checks; the processor, serial host interface and complete protocol demonstrations still need implementation.

The immediate priority is an integrated, programmable hardware skeleton whose memory timing matches the model. After that, prove physical feasibility and complete the protocol and diagnostic features. Neither two cores nor additional protocol names establish a competitive advantage by themselves: our intended distinction needs measured timing isolation, bounded recovery and reliable fault evidence.

## Competition and submission requirements

The deadline is **18 January 2027**. The confirmed allocation is **8x4 tiles on IHP CMOS5L**, targeting the March 2027 shuttle. Submission requires a public repository containing RTL, tests, a passing Tiny Tapeout GDS/precheck run, architecture/ISA documentation, a toolchain with examples, and a verification write-up describing AI use. Gate-level simulation is strongly recommended; FPGA testing and a video are optional. Judging emphasizes reprogrammability, demonstrated capability, design/verification quality and clear explanations, with no fixed scoring weights. The final submission form is still to be added. [Official announcement and FAQ, checked 30 November](https://blog.janestreet.com/protocol-emulator-asic-competition/#faq)

## Work completed so far

The day labels identify contributions, not consecutive calendar days. The older six-week plan's November–December dates are historical planning dates; completed milestones below are the current evidence.

| Milestone | Completed work | Evidence and limits |
| --- | --- | --- |
| Day 1, 19 November | Fresh public repository, 8x4 CMOS5L configuration, pinned flow, local simulation/lint/structural checks and architecture direction | Template license and attribution retained; history contains project commits. The design being built was the template adder. |
| Day 2, 25 November | Provisional ISA, assembler, two-engine cycle model, UART TX fragment, I2C clock-wait fragment and Modbus CRC kernel | 33 software tests. Ordinary instructions take two model ticks; LD takes three. No processor RTL or validated bus rate. |
| Day 3, 28 November | Binary host contract/client, chunked loading, CRC checks, simultaneous start, status/snapshot reads, proposed pin map and SRAM capacity study | 68 software tests; host-loaded UART and CRC run concurrently. No serial SPI/CDC validation. |
| Day 4, 30 November | SRAM adapters, pinned model fetcher, independent testbench, runner and CI | 71 Python tests; 10 RTL scenario groups, 16,209 checks and 500 seeded cycles; two SRAM instances retained in generic synthesis. |

The completed adder build passed **10 Tiny Tapeout precheck cases and one gate-level test**. Its source is `6327d96528f02c483ecdad33ee30d942260b8e52`. The measured boundary is 1724.16 by 710.64 micrometers. Logic/buffer cells occupy 821.923 square micrometers; there are no SRAM macros in that build. Clock-tree warnings are expected for this combinational example, so its results cannot establish an emulator clock frequency. [Physical run](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/44458164500), [saved results](../reports/baseline_results_8x4.json)

Day 3's **68 tests passed locally and on GitHub** at commit `6ace70e9a0c171172dd0837604a47ae803b52707`. The host-loaded demonstration checks every tick of a 160-tick UART frame carrying `0xa5`; core 0 halts after 188 ticks. Core 1 computes CRC `0xcdc5` for `01 03 00 00 00 0a` and halts after 731 ticks. These are model ticks, not measured baud rates or hardware throughput. [Day 3 checks](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/46134762710), [walkthrough](../Day3.md)

Day 4 passed locally and on GitHub at `c6e435eb6d543d17bc61b02452f24889ad7ab82d`. Its 353 generic cells include two SRAM instances; this is not mapped area. The only completed physical build remains the adder. SRAM placement, power and timing acceptance are outstanding. [RTL checks](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/46386324859), [Python checks](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/46386329699), [saved result](../reports/memory_rtl_v0.1.json)

## Architecture and memory decisions

The modeled architecture has two identical engines sharing a clock and timestamp, with private PCs, registers and execution state. The provisional ISA has 29 operations, eight 16-bit registers per engine and 32-bit instructions. Output ownership is disjoint; both cores may observe inputs. Open-drain lanes drive low or release. Reset, stop, HALT and fatal faults release outputs in the model.

The candidate memory allocation is **256 instruction words and 256 data words per core**. One private 512x32 SRAM per core maps instructions to physical words 0–255 and data to the low halves of words 256–511. Across both cores, 3 KiB of logical storage consumes 4 KiB of physical storage. There are **no spare physical words**; unused upper data halfwords are padding. Full UART/SPI/I2C/RTU programs have not been sized. [Memory study](memory-plan.md)

The selected candidate is `RM_IHPSG13_1P_512x32_c2_bm_bist`, using pinned IHP PDK revision `89d42ee6d2fd9b50b86a1aada6fee6673c3e6008`. Two macro outlines occupy about 13.01% of the measured tile boundary before routing, power, halos, cores and diagnostics. This is screening arithmetic, not a fit result. The fast SRAM Liberty corner is characterized at −55 °C; any mapping to a flow corner labeled −40 °C needs explicit review.

The host contract permits programming only a stopped target. BEGIN invalidates its previous image; sequential chunks and a final length/CRC check make the replacement valid. The peer continues independently in the model. A frozen response can be replayed after a short read; sequence numbers do not deduplicate commands. The proposed pins reserve three inputs for host CS/SCK/MOSI, two outputs for MISO/READY and all eight bidirectional lanes for protocols. Output-only MISO needs external gating to share a conventional MISO bus. [Host contract](host-interface.md), [pin map](pin-map.md)

## Feature and protocol status

| Priority feature | Available now | Remaining acceptance work |
| --- | --- | --- |
| F1 Event or timeout | Python pin waits, event-wins deadline ties, explicit result branches and peer isolation tests | Equivalent RTL, mailbox-ready waits and measured recovery bounds |
| F2 First-failure records | Per-core Python records with cause, PC, timestamp and sampled pins; coherent host responses | RTL, monitor record, FIFO occupancy, simultaneous-cause priority and acknowledgment races |
| F3 Independent timing monitor | Requirements for two selected signals and timing rules | Model, RTL, configuration, first-violation record and boundary/false-alarm tests |
| F4 Stateful I2C fault sensor | Behavioral specification | Register-based firmware, NACK-first-N, bounded stretching and complete recovery demonstration |

| Protocol | Existing evidence | Planned supported profile |
| --- | --- | --- |
| UART | One-byte 8N1 TX fragment; all 256 byte values checked in the model | TX/RX, 8N1/8E1/8N2, configurable baud and parity/framing recovery |
| SPI | Host command byte format only; no firmware SPI demonstration | Controller, modes 0–3, 8-bit MSB-first transfers and configurable CS timing |
| I2C | Open-drain clock release/wait fragment | Seven-bit controller reads/writes, repeated START and target sensor profile; 100 kHz target |
| Modbus RTU | CRC kernel only | Autonomous functions 03/06 server, 16 holding registers, 9600/19200 baud, 8E1/8N2 |

All listed rates and complete profiles are **targets awaiting validation**. I2C at 400 kHz is conditional on measured margins. The host SPI loader does not count as the firmware SPI example. CAN, USB, Ethernet, SPI target mode, additional cores, a history recorder and a large GUI remain outside the current commitment.

## Remaining checklist

There are **38 remaining items** below and one completed Day 4 item. Check an item only when evidence is saved with its revision. Separate model, RTL, formal, FPGA and physical results.

### Gate 1 Integrate memory and the programmable core

- [x] Validate the SRAM adapters against the pinned model; retain two macro instances in generic synthesis and record versions/hashes in the Day 4 result.
- [ ] Integrate the adapter into a reusable core implementing every committed opcode; differential tests match register, PC, pin and fault behavior against the Python model.
- [ ] Verify FETCH/EXEC/LOAD and ST edge timing with the actual SRAM response; revise the ISA if an added pipeline stage changes timing.
- [ ] Implement image length/validity and address protection; unloaded starts, malformed instructions, out-of-range branches and data accesses fail predictably.
- [ ] Implement reset, stop and restart across all phases; no stale memory request or delayed write survives a canceled operation.
- [ ] Instantiate both cores and test private simultaneous accesses; peer start/wait/stop/reload must not change scheduled edges for disjoint workloads.
- [ ] Measure full firmware and buffer requirements before freezing capacities; resize and rerun affected tests if any required workload exceeds its budget.

### Gate 2 Implement the real host and pin interfaces

- [ ] Implement serial SPI framing, CRC, READY and response replay in RTL; truncated, overlong and partial-bit requests cannot partially change state.
- [ ] Cross CS/SCK/MOSI into the system-clock domain safely; test asynchronous phase sweeps and establish minimum SCK/CS timing limits.
- [ ] Complete BEGIN/WRITE/COMMIT, data access and run-control commands; reject running-target memory access without disturbing the peer.
- [ ] Capture live status/snapshots coherently; verify responses remain stable during execution and both cores start at one validated boundary.
- [ ] Enforce ownership/open-drain masks and safe output enables in the top wrapper; test reset, disable and ownership conflicts.
- [ ] Add a real host driver and reload procedure; a clean host can configure, load, start, diagnose and recover the chip through documented pins.

### Gate 3 Establish physical feasibility early

- [ ] Use the emulator top and authoritative source list in simulation and fabrication; do not submit the passing adder as emulator evidence.
- [ ] Connect exact SRAM GDS/LEF/CDL/Liberty views, legal orientations and power pins; verify both positive supplies and ground reach the intended power network.
- [ ] Define clock, I/O and memory timing constraints; document corner mapping and explain every relevant warning.
- [ ] Run matched one-core, two-core and diagnostics-inclusive builds; compare retained logic, memory, routing and timing under identical constraints.
- [ ] Complete placement/routing and required checks within 8x4; record DRC/LVS/antenna/precheck results and setup/hold timing.
- [ ] Run gate-level tests on the integrated result; resolve failures before adding further protocol scope or claiming operating rates.

### Gate 4 Complete coordination and diagnostics

- [ ] Freeze directional mailbox widths/depths, ordering and overflow behavior; extend ISA/host contracts and test full/empty concurrent operations.
- [ ] Add bounded mailbox waits without hidden indefinite stalls; measure event-to-result, timeout overshoot and recovery-branch latency.
- [ ] Implement independent first-failure records for both cores and monitor; later failures cannot overwrite an unacknowledged record.
- [ ] Specify simultaneous causes and same-clock acknowledgment/capture priority; test wrap, delayed host reads and independent source clearing.
- [ ] Implement configurable pulse-width, cross-signal-window and missing-event monitor rules with explicit arming, limits and latency.
- [ ] Verify monitor boundaries one tick below/at/above each threshold; distinguish I2C START/STOP from data-phase checks and document sampling uncertainty.
- [ ] Prove focused invariants where practical: output ownership, bounded waits, record stability and FIFO ordering; retain assumptions and proof depth.

### Gate 5 Finish firmware and useful demonstrations

- [ ] Complete UART TX/RX formats and error recovery; D1 must pass independent traffic in both directions concurrently and compare against isolated runs.
- [ ] Implement firmware SPI controller modes 0–3; independently check clock polarity/phase, bit order, CS intervals and payloads.
- [ ] Complete I2C controller transactions and bounded stretching; test ACK/NACK, repeated START, absent targets and stuck lines.
- [ ] Implement the sensor register pointer/configuration and exact NACK-first-N policy; verify state across partial transfers, repeated START, STOP and reset.
- [ ] Complete D2: sensor faults trigger an independent controller's recovery while the peer observes its UART report and the monitor records I2C timing.
- [ ] Implement RTU framing/gaps, CRC, addressing, functions 03/06, exceptions and applicable broadcasts; validate reads/writes with an independent client.
- [ ] Document pull-ups, RS-485 transceiver, level requirements, wiring and host configuration; claim only demonstrated combinations and rates.

### Gate 6 Package a reproducible submission

- [ ] Preserve deterministic seeds, independent scoreboards and adversarial tests; missing responses, illegal unknowns and exceeded deadlines must fail the regression.
- [ ] Benchmark native waits versus polling and concurrent versus isolated programs; report actual code size, latency, jitter and diagnostic overhead without assumed speedup.
- [ ] Perform FPGA/bench validation if hardware is available; otherwise clearly label its absence and provide independent RTL/gate-level evidence.
- [ ] Finish the architecture/ISA, memory, host, reset, diagnostics and protocol documentation; include examples, known limitations and AI verification disclosure.
- [ ] Retain licenses and vendor provenance; package final GDS/precheck evidence, netlists, constraints, tool versions and checksums for the submitted revision.
- [ ] Reproduce the release from a clean checkout, tag the verified candidate, check the final submission form and retain the submitted revision and receipt.

## Completion sequence and principal risks

Complete the memory/core/host skeleton and an early physical build before expanding all protocol profiles. In parallel, size realistic firmware and define monitor/mailbox semantics. Then add diagnostics and full protocol tests, rerun physical checks, and reserve time before 18 January for a clean rebuild and review.

The main risks are insufficient firmware capacity, an SRAM-to-core path that changes instruction timing, host synchronization errors, incomplete reset/port handoff, and routing or power integration that fails despite promising area estimates. Functional SRAM tests reduce one risk; they do not close the others. A successful release must connect all evidence to the same integrated design and make unsupported behavior explicit.
