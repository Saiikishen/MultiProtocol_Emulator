# MultiProtocol Emulator progress and remaining work

Updated 1 January 2027

**[Day 28](../daily_updates/Day28.md) measures latency and throughput.**
The model and RTL agreed on 38,802 [mailbox events](mailbox-timing.md).
An [SPI status read](host-timing.md) took 330.4 microseconds in all four workloads.

**[Day 27](../daily_updates/Day27.md) checks the 20 MHz timing constraints.**
The [routed replay](timing-constraints.md) covered both SRAMs and all active I/O at three corners.
Six new checks track latency, starvation and recovery under overload.

**[Day 26](../daily_updates/Day26.md) checks GPIO ownership and wait deadlines.**
The [proofs](formal-checks.md) cover competing pin requests and the 16-bit wait counter.
[All 32 simulations](../reports/day26_wait_bounds.json) passed at zero and 65,535 ticks.

**[Day 25](../daily_updates/Day25.md) adds a [Linux SPI host driver](host-driver.md).**
The [wrapper test](../test/host_driver.py) recovered a 39-byte fetch, saved both faults
and moved GPIO ownership during a two-core reload. The bit counter returned 17.

**[Day 24](../daily_updates/Day24.md) confirms that the firmware fits.**
The largest of [79 profiles](../reports/day24_capacity.json) uses 158 of 256 instructions.
UART RX, SPI and I2C fill their data banks. [Seven RTL tests](../reports/day24_capacity_rtl.json)
check maximum and oversized transfers.

**[Day 23](../daily_updates/Day23.md) combines the digital tests in [one command](regression.md).**
The [run](../reports/day23_regression.json) caught three deliberate faults and passed
256 Python tests, eight pin tests and three ten-step proofs. The [manifest](../reports/day23_manifest.json)
records seeds and 18 images.

**[Day 22](../daily_updates/Day22.md) checks fault recovery during an interrupted SPI read.**
After 65,536 ticks, the [retry](../reports/day22_recovery.json) still returned the original failure.
A fresh command returned the replacement. The [routed simulation](../reports/day22_routed_gates.json)
matched RTL. Six [serial cases](../reports/day22_host.json) tested faults one tick before, on and after acknowledgment across both cores.

**[Day 21](../daily_updates/Day21.md) checks concurrent mailbox traffic.**
Each core received 2,048 ordered words. Restarting core 1 preserved two queued words and
core 0's 40-tick pulse schedule. [Rollover tests](../test/host/README.md#deadlines-across-timestamp-wrap)
covered SPI replay, deadlines at zero and late responses.

**[Day 20](../daily_updates/Day20.md) compares WAIT with polling.**
WAIT caught all 64 one-tick pulses at the [wrapper pins](../test/README.md#compare-wait-and-polling).
Counted polling caught eight and unrolled polling caught 16. Peer activity left results and timing unchanged.

**[Day 19](../daily_updates/Day19.md) checks the monitor during all three protocols.**
Ten [pin comparisons](../test/README.md#compare-monitor-observations-across-rtl-and-gates)
cover armed and disarmed runs. I2C accepts 130 ticks low and flags 131.
The monitor and core agree on the timeout tick for a missing fifth SCL rise.

The [competition answers and supporting tests](submission.md) use the
[Day 18 commit](https://github.com/Saiikishen/MultiProtocol_Emulator/commit/97d0a8e8f891673a19c8c26650632ea8773db628).
Its [Tiny Tapeout run](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/51995363281)
passed GDS generation, precheck and all four gate-level pin tests.
Repeat these checks on the revision chosen for submission.

**[Day 18](../daily_updates/Day18.md) connects the timing monitor to the chip and SPI host.** The [integration tests](monitor-integration.md) checked 30 independent GPIO traces. RTL, mapped and [routed simulations](../reports/day18_routed_gates.json) recorded a 137-tick I2C clock low and preserved the same 11,320 pin samples as the disarmed run. The [local post-fill repair](../reports/day18_gds_repair.json) cleared setup, hold, slew, capacitance and fanout checks at all three corners with 25.531 ns minimum setup slack and 81.3 ps minimum hold slack at 50 ns. Local LVS matched the powered netlist.

**Submission scope.** UART, SPI controller and I2C controller firmware run on the programmable cores. The [simulated I2C target](../emulator/i2c_target.py) supplies test responses. The [bit counter](../firmware/examples/bit_count.asm) exercises the second core without driving any pins.

The Tiny Tapeout project now builds the dual-core emulator. Its two programmable engines share a clock and timestamp, implement all 31 provisional instructions and use private SRAM banks. The dedicated mode-0 SPI host interface accepts 21 commands for loading programs, controlling execution, configuring the monitor and reading results.

**[Day 15](../daily_updates/Day15.md) adds a 100 kHz I2C controller.** The [firmware](i2c-controller.md) writes and reads up to 125 bytes each way. It handles repeated START, address and data NACKs and bounded clock stretching. A separate simulated target drives the return data and can hold the clock low.

**[Day 14](../daily_updates/Day14.md) adds a programmable GPIO SPI controller.** All four modes passed the external-pin tests on RTL and on the local post-fill gate netlist. The [demo](spi-controller.md) compares timing with core 1 idle and again while it counts set bits. The dedicated host interface remains available throughout the burst.

**[Day 13](../daily_updates/Day13.md) demonstrates full-duplex UART.** The [D1 firmware](uart.md) sends and receives independent bursts. All three formats passed direct-core simulation. The SPI-loaded 8E1 demonstration passed on the wrapper RTL and in the [Day 13 GitHub gate test](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/51565919823).

**[Day 12](../daily_updates/Day12.md) records both FIFO counts at the first failure of each core.** READ_SNAPSHOT_EXT returns the full record in a single response. The [Day 12 repair](../reports/day12_gds_repair.json) cleared all measured electrical violations on the local route, with at least 95.181 ps of hold margin after fill. See the [GDS workflow](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/workflows/gds.yaml) for the full build, precheck and gate simulation.

**[Day 11](../daily_updates/Day11.md) adds two inter-core FIFOs with bounded SEND and RECV.** Each direction holds two 16-bit words. The first GitHub build failed a fast-corner hold check on the SPI clock input. The [local route repair](../reports/day11_gds_repair.json) restored positive hold margin and cleared the measured electrical violations at all three corners. The minimum post-fill hold slack is 81.014 ps.

**Day 10 cleared all measured electrical violations on the local 8×4 route.** The [Day 10 route](../daily_updates/Day10.md) passed setup, hold, slew, capacitance and fanout checks at all three tested corners. Minimum hold slack rose from 8.317 ps to 90.552 ps. The routed pin simulation, antenna checks and Netgen LVS passed. The separate [layout checks](../reports/day10_physical.json) found zero main-deck markers and four block-level density markers. The temporary SRAM model remains limited to static power analysis.

The [Day 11 build at `a4d441d`](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/50791842486) passed GDS, Tiny Tapeout precheck and gate simulation. The stricter SRAM check matched 96 overlap fragments to 34 verified power crossings. Both supply rails passed connectivity with the verified analysis model and the extracted circuit matched the netlist.

The [Day 11 stabilization checks](../daily_updates/Day11.md#stabilization-before-day-12) cover project lint, the [reset and GPIO sampling test](reset-and-cdc.md), automatic Python regression coverage and the mandatory post-route repair check. Use the [GDS workflow history](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/workflows/gds.yaml) to match each physical result to its source commit.

The [revised six-week plan](../output/pdf/Jane_Street_ASIC_Competition_Project_Plan.pdf) covers the submission scope, weekly tests and release checks. The [interactive PDF checklist](../output/pdf/MultiProtocol_Emulator_Progress_and_Checklist.pdf) tracks the same acceptance items as this page.

## Competition and submission requirements

The [official announcement and FAQ](https://blog.janestreet.com/protocol-emulator-asic-competition/#faq), reviewed 25 December, give a deadline of **18 January 2027 at 11:59 pm Anywhere on Earth**. The March 2027 shuttle allocation is **8×4 IHP CMOS5L tiles**. Submit a public repository with RTL, tests, a passing Tiny Tapeout GDS/precheck run, architecture and ISA documentation, a toolchain with examples, and a verification write-up describing AI use. The organizers strongly recommend gate-level simulation. FPGA testing and a video are optional. Judging emphasizes reprogrammability, demonstrated capability, design and verification quality, and clear explanations. Check access to the submission form emailed to participants before release.

## Work completed so far

The day labels identify contributions, not consecutive calendar days. The older six-week plan's November–December dates are historical planning dates; completed milestones below are the current evidence.

| Milestone | Completed work | Evidence and limits |
| --- | --- | --- |
| Day 1, 19 November | Fresh public repository, 8x4 CMOS5L configuration, pinned flow, local simulation/lint/structural checks and architecture direction | Template license and attribution retained; history contains project commits. The design being built was the template adder. |
| Day 2, 25 November | Provisional ISA, assembler, two-engine cycle model, UART TX fragment and I2C clock-wait fragment | 33 software tests. Ordinary instructions take two model ticks; LD takes three. No processor RTL or validated bus rate. |
| Day 3, 28 November | Binary host contract/client, chunked loading, CRC checks, simultaneous start, status/snapshot reads, proposed pin map and SRAM capacity study | 68 software tests covered concurrent execution and host loading. Serial SPI and CDC validation followed later. |
| Day 4, 30 November | SRAM adapters, pinned model fetcher, independent testbench, runner and CI | 71 Python tests; 10 RTL scenario groups, 16,209 checks and 500 seeded cycles; two SRAM instances retained in generic synthesis. |
| Day 5, 7 December | Reusable 29-operation RTL core, dual-core SRAM integration, direct synchronous controls and differential regression | Local: 73 Python tests; 369 RTL cases, 200,827 edges and 602,481 comparisons; Yosys checks pass with two retained SRAM instances. No serial loader or emulator physical build. |
| Day 6, 12 December | Mode-0 SPI link, 14-command controller, packet/image CRC validation, shared timestamp and reset/input integration | 19 serial scenarios/18,147 checks; 6 controller-fault scenarios/789 checks; 369 core scenarios and 76 Python tests pass locally and on GitHub. Physical CDC/timing, final fabrication wrapper and SRAM physical implementation remain open. |
| Day 7, 13 December | Fabrication wrapper, shared simulation and synthesis manifest, two CMOS5L SRAMs, power-stripe extension and 50 ns timing constraints | [Pin test and regressions](../reports/day7_ci.json), [mapped area estimate](../reports/day7_area_screen.json) and [physical results and limitations](../daily_updates/Day7.md) |
| Day 8, 19 December | Single SPI request buffer, in-place read responses, congestion map and revised SRAM floorplan | [Serial and fault tests](../reports/day8_host.json), [mapped estimate](../reports/day8_area_screen.json), [stripe checks](../reports/day8_sram_stripes.json) and [local global route](../reports/day8_physical.json). Detailed routing and signoff remain open. |
| Day 9, 20 December | Nine-cell input delay repair, SRAM power verification, post-fill extraction, layout and gate simulation | [Original route](../reports/day9_routed.json), [repair replay](../reports/day9_replay.json), [post-repair checks](../reports/day9_eco.json) and [pin test](../reports/day9_eco_gates.json). See [remaining limits](../daily_updates/Day9.md). |
| Day 10, 21 December | Confirmed Day 9 on GitHub, compared two load-splitting strategies and repaired electrical and antenna violations | [Walkthrough](../daily_updates/Day10.md), [extracted comparison](../reports/day10_electrical.json), [physical checks](../reports/day10_physical.json) and [routed simulation](../reports/day10_gates.json) and [GitHub checks](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/50736128530). |
| Day 11, 21 December | Added two-entry directional FIFOs, SEND/RECV deadlines, SPI status and stopped-only clear. Two programs exchange an input sample and a reply. | [Walkthrough](../daily_updates/Day11.md), [local results](../reports/day11_verification.json), [bounded FIFO check](../reports/day11_formal.json) and [area estimate](../reports/day11_area.json) |
| Day 12, 22 December | Added saved FIFO counts per core and an extended snapshot command. The pin test distinguishes a full FIFO at failure from the live queues after recovery. | [Walkthrough](../daily_updates/Day12.md), [verification](../reports/day12_verification.json) and [area estimate](../reports/day12_area.json) |
| Day 13, 24 December | Compared UART alone and in parallel and tested recovery from bad frames. | [Walkthrough](../daily_updates/Day13.md), [UART guide](uart.md) and [verification](../reports/day13_verification.json) |
| Day 14, 25 December | Added SPI modes 0–3, programmable select timing, continuous byte transfers and independent target checks. | [Walkthrough](../daily_updates/Day14.md), [SPI guide](spi-controller.md) and [verification](../reports/day14_verification.json) |
| Day 15, 25 December | Added seven-bit I2C transfers, clock stretching, rejection handling and partial progress reporting. | [Walkthrough](../daily_updates/Day15.md), [I2C guide](i2c-controller.md) and [verification](../reports/day15_verification.json) |
| Day 16, 25 December | Verified standalone timing rules against synthetic traces and synchronized I2C samples. | [Walkthrough](../daily_updates/Day16.md), [monitor guide](timing-monitor.md) and [verification](../reports/day16_verification.json) |
| Day 17, 26 December | Added a 109-bit first-violation record. Verified simultaneous causes, retention, independent ACK, wrap and pre-transfer counts with two RTL cores. | [Walkthrough](../daily_updates/Day17.md), [record contract](timing-monitor.md#first-violation-record) and [verification](../reports/day17_verification.json) |
| Day 18, 26–27 December | Connected the shared GPIO monitor, implemented four SPI commands and compared disarmed and armed I2C transfers in RTL and mapped simulation. | [Walkthrough](../daily_updates/Day18.md), [verification](../reports/day18_verification.json), [matched maps](../reports/day18_area.json), [routed timing](../reports/day18_gds_repair.json) and [post-fill pin tests](../reports/day18_routed_gates.json) |
| Day 19, 28 December | Compared UART, SPI modes 0–3 and I2C with the monitor off and on. Checked the stretch boundary and forced a missing edge. | [Walkthrough](../daily_updates/Day19.md) and [verification](../reports/day19_monitor_isolation.json) |
| Day 20, 28 December | Compared native WAIT, counted polling and unrolled polling with an idle and active peer. | [Walkthrough](../daily_updates/Day20.md), [measurements](../reports/day20_wait_benchmark.json) and [routed run](../reports/day20_routed_gates.json) |
| Day 21, 29 December | Exchanged ordered mailbox pairs under SPI traffic, stopped and restarted one core and checked deadlines across timestamp rollover. | [Walkthrough](../daily_updates/Day21.md), [stream](../reports/day21_stream.json), [serial tests](../reports/day21_host.json) and [routed run](../reports/day21_routed_gates.json) |
| Day 22, 29 December | Retried a frozen SPI response after firmware recovery and tested ACK timing on both cores. | [Walkthrough](../daily_updates/Day22.md), [pin test](../test/README.md#retry-a-snapshot-during-fault-recovery) and [serial tests](../test/host/README.md#fault-capture-during-serial-acknowledgment) |
| Day 23, 30 December | Repeated the digital regression from a fresh clone and verified that three deliberate failures were detected. | [Results](../reports/day23_regression.json), [firmware and seeds](../reports/day23_manifest.json) and [proof assumptions](formal-checks.md) |
| Day 24, 30 December | Verified maximum firmware and buffer use on both cores and checked rejection of oversized requests. | [Memory limits](memory-plan.md#day-24-transfer-limits), [direct RTL](../reports/day24_capacity_rtl.json) and [full regression](../reports/day24_regression.json) |
| Day 25, 31 December | Loaded firmware through SPI, recovered a short response and reloaded both cores under simulation. | [Host guide](host-driver.md), [editable example](../firmware/host/bit_count.json) and [results](../reports/day25_regression.json) |
| Day 26, 31 December | Checked pin ownership and wait bounds. Detected two deliberate RTL errors. | [Proofs](formal-checks.md), [wait cases](../reports/day26_wait_bounds.json) and [regression](../reports/day26_regression.json) |
| Day 27, 1 January | Replayed the live clock, I/O and memory constraints on the Day 18 layout. Reviewed the clock report and unannotated drivers. | [Constraints](timing-constraints.md), [warnings](timing-warnings.md) and [slack](../reports/day27_routed_timing.json) |
| Day 28, 1 January | Measured byte timing, host blocking and the first mailbox timeout under unequal rates. | [Protocols](protocol-timing.md), [host](host-timing.md) and [mailboxes](mailbox-timing.md) |

The completed adder build passed **10 Tiny Tapeout precheck cases and one gate-level test**. Its source is `6327d96528f02c483ecdad33ee30d942260b8e52`. The measured boundary is 1724.16 by 710.64 micrometers. Logic/buffer cells occupy 821.923 square micrometers; there are no SRAM macros in that build. Clock-tree warnings are expected for this combinational example, so its results cannot establish an emulator clock frequency. [Physical run](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/44458164500), [saved results](../reports/baseline_results_8x4.json)

Day 3's **68 tests passed locally and on GitHub** at commit `6ace70e9a0c171172dd0837604a47ae803b52707`. [Day 3 checks](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/46134762710), [walkthrough](../daily_updates/Day3.md)

The current [host demo](../tools/run_host_demo.py) checks all 160 ticks of a UART frame carrying `0xa5`. Core 0 halts after 188 model ticks. Core 1 counts 29 set bits in eight bytes and halts after 871 ticks. The [dual-core RTL tests](../reports/core_bit_count.json) and [serial host tests](../reports/host_bit_count.json) also exercise this workload.

Day 4 passed locally and on GitHub at `c6e435eb6d543d17bc61b02452f24889ad7ab82d`. Its 353 generic cells include two SRAM instances; this is not mapped area. At that point only the adder had been routed. [RTL checks](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/46386324859), [Python checks](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/46386329699), [saved result](../reports/memory_rtl_v0.1.json)

Day 5's local regression compares both engines' registers, PC, phase, pins, loading state and first-failure records after each tested edge. It covers all 29 operations, memory and branch bounds, malformed encodings, deadline/wrap boundaries, same-edge ACK/capture, STOP cancellation, host-access rejection and concurrent workloads. These results establish functional agreement for the tested cases, not formal correctness, serial-host timing or routed performance. [Walkthrough](../daily_updates/Day5.md), [RTL contract](core-rtl.md), [saved result](../reports/core_rtl_v0.1.json)

GitHub reproduced the Day 5 core and Python results at `8c743d1e6ebc3bbb2e5f83f9a4d52bfe702fb490`. Both workflows passed, and downloaded source/vector hashes and simulation/synthesis results match the local run. [Core checks](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/47767529740), [Python checks](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/47767534352), [saved CI evidence](../reports/day5_ci.json).

Day 6 separates transport framing from command effects. It buffers complete requests, checks packet CRC, validates image chunks before writing, waits for each SRAM acknowledgment, and freezes the complete response before READY. Digital SPI tests use explicit minimum intervals and asynchronous phase offsets; they cannot establish metastability probability or physical pin timing. [Walkthrough](../daily_updates/Day6.md), [host RTL](host-rtl.md), [SPI assumptions](spi-link.md), [serial report](../reports/host_rtl_v0.1.json).

Day 6's three GitHub workflows passed at `6551a95c5aa3eafe0d183038870edee3341d5e1a`, with cloud artifacts matching the local source hashes and functional/structural results. [Serial checks](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/48940160847), [core regression](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/48940163354), [Python checks](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/48940166094), [saved CI evidence](../reports/day6_ci.json).

## Architecture and memory decisions

The fabrication top has two identical engines sharing a clock and the 32-bit timestamp supplied by `mpe_system`, with private PCs, registers and execution state. The provisional ISA has 31 operations, eight 16-bit registers per engine and 32-bit instructions. Output ownership is disjoint; both cores may observe synchronized inputs. Open-drain lanes drive low or release. Reset, stop, HALT and fatal faults release outputs in both model and RTL. `mpe_system` resets and gates outputs when disabled, and re-enabling requires configuration and reload. The [Tiny Tapeout wrapper](../src/project.v) connects this system to the chip pins.

Keep **256 instruction words and 256 data words per core**. One private 512x32 SRAM per core maps instructions to physical words 0–255 and data to the low halves of words 256–511. Across both cores, 3 KiB of logical storage consumes 4 KiB of physical storage. There are **no spare physical words**. Unused upper data halfwords are padding. The [memory tests](memory-plan.md#day-24-transfer-limits) cover 253 bytes each way on separate UART cores, 254 bytes each way in a shared SPI TX/RX buffer and 125 bytes each way in separate I2C buffers. The monitor record uses 109 register bits and no SRAM words. The [matched maps](../reports/day18_area.json) show a 9.14% standard-cell area increase with the monitor and its host interface.

The two `RM_IHPSG13_1P_512x32_c2_bm_bist` macros consume 13.01% of the die by outline. The RTL regression pins the functional models to IHP revision `89d42ee6d2fd9b50b86a1aada6fee6673c3e6008`. The physical flow uses the matching SRAM views from the PDK selected by LibreLane 3.1.0rc1. The fast SRAM Liberty corner is characterized at −55 °C and used as a proxy alongside −40 °C standard cells. Review this mixed corner before making frequency claims.

The host contract permits programming only a stopped target. BEGIN invalidates its previous image; sequential chunks and a final length/CRC check make the replacement valid. The peer continues independently in the model. A frozen response can be replayed after a short read; sequence numbers do not deduplicate commands. The wrapper uses three inputs for host CS/SCK/MOSI, two outputs for MISO/READY and all eight bidirectional lanes for protocols. Output-only MISO needs external gating to share a conventional MISO bus. [Host contract](host-interface.md), [pin map](pin-map.md)

The Day 5 core still exposes a trusted direct COMMIT internally. Day 6 now encloses it in a serial controller that tracks the declared image length, accepted contiguous words and rolling image CRC before issuing COMMIT. Malformed packets and invalid chunks are rejected before memory/control effects. Unexpected bus errors or missing acknowledgments return INTERNAL_ERROR (16); this integration-failure case requires reset/reload and does not promise rollback of already acknowledged writes. Coherent response packing is implemented; physical CDC and timing acceptance remain open.

## Feature and protocol status

The [digital regression](regression.md) checks all three protocols. The
[memory tests](memory-plan.md#day-24-transfer-limits) use simulated peers.
Board timing and final routed checks remain open.

| Priority feature | Available now | Remaining acceptance work |
| --- | --- | --- |
| F1 Event or timeout | Model and RTL pin and FIFO waits, deadline ties, timestamp wrap, zero overshoot and a two-tick recovery branch in the direct tests. [Polling comparison](../daily_updates/Day20.md) with 64 onset phases. | Verify the recovery path in complete applications |
| F2 First-failure records | Both cores and the monitor retain independent records. [Day 22](../daily_updates/Day22.md) covers SPI replay, same-edge replacement and independent clears. | Repeat through the pins on the final routed netlist |
| F3 Independent timing monitor | [Integrated monitor](monitor-integration.md) with three rules, two selectable inputs, SPI control and a 109-bit record. [Pin comparisons](../daily_updates/Day19.md) cover duplex UART, four SPI modes and I2C. | Repeat the comparisons on the release build. Measure physical input margins if hardware is available. |

| Protocol | Existing evidence | Planned supported profile |
| --- | --- | --- |
| UART | [D1](uart.md) covers 8N1, 8E1 and 8N2, independent TX/RX, parity and framing recovery, false starts and timeouts | Measure hardware timing and validate other combinations at the pins |
| SPI | [Controller firmware](spi-controller.md) in modes 0–3, 8-bit MSB-first duplex transfers and configurable CS setup and hold | Validate with external devices and measure board timing |
| I2C | [100 kHz controller](i2c-controller.md) with seven-bit addressing, write/read, repeated START, ACK/NACK, bounded stretching and a stalled-clock test at the wrapper | Measure bus timing and target recovery if hardware is available. |

[UART](uart.md), [SPI](spi-controller.md) and [I2C](i2c-controller.md) have digital simulation evidence. The fixed SPI host port accepts programming commands. Both programmable bus examples currently implement the controller role only. Board validation remains open. I2C at 400 kHz is conditional on measured margins. CAN, USB, Ethernet, additional cores, a history recorder and a large GUI remain outside the current commitment.

## Remaining checklist

**30 of 42 items complete, 12 open.** The original six gates account for 29 of 36. One of the six performance and overload checks is complete. The optional SPI target remains outside the count.

### Gate 1 Integrate memory and the programmable core

- [x] Validate the SRAM adapters against the pinned model; retain two macro instances in generic synthesis and record versions/hashes in the Day 4 result.
- [x] Integrate the adapter into a reusable core implementing all 31 provisional opcodes. Differential tests match register, PC, pin and fault behavior against the Python model.
- [x] Verify FETCH/EXEC/LOAD and ST edge timing with the actual SRAM response; no additional instruction pipeline stage is needed for the tested contract.
- [x] Implement declared image length/validity and address protection; unloaded starts, malformed instructions, out-of-range branches and data accesses fail predictably. Serial upload completeness and CRC acceptance are tracked in Gate 2.
- [x] Implement and test reset, stop and restart across execution phases; STOP suppresses canceled requests, including an EXEC store.
- [x] Instantiate both cores and test private simultaneous accesses; tested peer start/wait/stop/reload cases preserve disjoint workload execution through the direct interface.
- [x] Measure full firmware and buffer requirements. The [maximum transfers](memory-plan.md#day-24-transfer-limits) fit the existing banks. The largest image leaves 98 instruction words free.

### Gate 2 Implement the real host and pin interfaces

- [x] Pass Day 6 serial SPI framing, CRC, READY and replay checks; tested truncated, overlong and partial-bit requests do not partially change state.
- [ ] Validate external SCK/CS margins including the chip pads and board. The [reset and CDC review](reset-and-cdc.md) covers the internal synchronizers and digital timing tests under the eight-system-tick SPI contract. Board timing and metastability reliability remain open.
- [x] Pass BEGIN/WRITE/COMMIT, data access and run-control checks through the serial pins, including running-target rejection and peer isolation.
- [x] Pass coherent status/snapshot response and simultaneous-start checks through the serial interface.
- [x] Connect the ownership and open-drain logic to the wrapper. The pin test checks reset, disable and selective release. The serial regression checks conflicting ownership and invalid open-drain drive.
- [x] Add a [Linux SPI host and reload procedure](host-driver.md). The [driver](../tools/spi_host.py) configures, loads, starts, diagnoses and recovers the simulated chip through its documented pins. The Linux GPIO adapter has mock tests.

### Gate 3 Establish physical feasibility early

- [x] Use the emulator top and the same source list in simulation and fabrication. Verify both cores through the external pins.
- [x] Connect both SRAMs to the intended supplies. [Geometry, rail connectivity and LVS](../reports/day9_eco.json) cover both VDD! and VDDARRAY! on VPWR and VSS! on VGND. Repeat these checks when the floorplan changes.
- [x] Define [clock, I/O and SRAM constraints](timing-constraints.md), map the three corners and review the [timing warnings](timing-warnings.md). Repeat the checks on the release layout.
- [ ] Run matched one-core, two-core and diagnostics-inclusive builds; compare retained logic, memory, routing and timing under identical constraints.
- [x] Demonstrate 8×4 placement and routing with documented layout, LVS, antenna and timing checks. The [Day 9 build](../reports/day9_ci.json) passed all ten official precheck cases. Repeat on the final revision under Gate 6.
- [x] Repeat the pin test on the [routed local candidate](../reports/day9_eco_gates.json) with both SRAMs. Repeat on the exact release netlist after the workflow build.

### Gate 4 Complete coordination and diagnostics

- [x] Define mailbox width, depth, ordering and overflow behavior. The [ISA](isa-v0.1.md) and [host](host-interface.md) contracts cover simultaneous requests at all three occupancies.
- [x] Add bounded mailbox waits. [Day 11](../daily_updates/Day11.md) tests a waiting receiver one tick after a send, exact timeout edges and a recovery branch two ticks after resolution.
- [x] Connect the [first-violation record](timing-monitor.md#first-violation-record) to the synchronized pins, timestamp and execution context. [Day 18](../daily_updates/Day18.md) checks timing against independent raw input traces.
- [x] Integrate [monitor configuration, readback and acknowledgment over SPI](host-interface.md#timing-monitor-commands). The serial tests cover simultaneous causes, independent acknowledgments and a new hit on the monitor ACK edge.
- [x] Implement [standalone pulse-width, cross-signal-window and missing-event rules](timing-monitor.md) with configurable inputs, explicit arming, limits and latency.
- [x] Verify [boundary cases](../reports/day16_verification.json) one tick below, at and above each threshold. Distinguish I2C START and STOP from data-phase checks and document sampling uncertainty.
- [x] Check FIFO order, fault records, [GPIO ownership](formal-checks.md#gpio-ownership) and [wait bounds](formal-checks.md#wait-transition). The five formal harnesses require reachable examples. Ownership is bounded to 12 steps.

### Gate 5 Finish firmware and useful demonstrations

- [x] Demonstrate [D1 UART](../daily_updates/Day13.md) in simulation with independent streams, error recovery and comparison against isolated runs.
- [x] Implement [SPI controller modes 0–3](../daily_updates/Day14.md) and independently check clock polarity, phase, bit order, CS intervals and payloads in simulation.
- [x] Complete [I2C controller transactions](../daily_updates/Day15.md) and bounded stretching in simulation. Test ACK/NACK, repeated START, absent targets and stuck lines.
- [ ] Document pull-ups, voltage levels, wiring and host configuration for UART, SPI and I2C. Claim only demonstrated combinations and rates.

### Gate 6 Package a reproducible submission

- [x] Preserve deterministic seeds, independent scoreboards and adversarial tests. The [Day 23 regression](regression.md) requires failures for a missing response, an unknown pin value and a one-tick deadline error.
- [x] Measure [WAIT versus polling and concurrent versus isolated programs](../daily_updates/Day20.md), including code size, latency and jitter. Record [monitor effects on the bus](../daily_updates/Day19.md) and [mapped area overhead](monitor-integration.md#mapped-cost).
- [ ] Perform FPGA/bench validation if hardware is available; otherwise clearly label its absence and provide independent RTL/gate-level evidence.
- [ ] Finish the architecture/ISA, memory, host, reset, diagnostics and protocol documentation; include examples, known limitations and AI verification disclosure.
- [ ] Retain licenses and vendor provenance; package final GDS/precheck evidence, netlists, constraints, tool versions and checksums for the submitted revision.
- [ ] Reproduce the release from a clean checkout, tag the verified candidate, check the submission form and prepare the repository link and evidence.

### Performance and overload verification

Use the same clock, firmware revisions and traffic definitions for comparisons. Prioritize measurements, firmware policy, stress tests, recovery and documentation. The formal progress check follows once the service bounds are defined.

- [x] Measure worst-case end-to-end latency and throughput for the tested workloads. Check [protocol deadlines, event spacing, service gaps, blocking and jitter](protocol-timing.md). Compare [host](host-timing.md) and [mailbox](mailbox-timing.md) rates in isolation, together and at unequal rates.
- [ ] Define how firmware and the host prevent starvation. Bound retries, backoff and service intervals. Show how both senders recover when both FIFOs are full. Distinguish timeout from successful delivery.
- [ ] Run sustained overload tests. Combine bursts, unequal producer rates, simultaneous saturation of both FIFOs, delayed host polls and repeated timeouts. Record seeds and randomize service delays with the timing monitor enabled.
- [ ] Check data integrity and recovery with independent scoreboards. Account for every accepted, delivered, queued, rejected or discarded word. Check order, duplicates, overflow, peer jitter and recovery time after the load drops.
- [ ] Prove forward progress under stated service bounds. Check the deadline for delivery or explicit failure and show what can stall when a peer or the host stops servicing requests.
- [ ] Publish overload behavior and rerun instructions for each resource. Include rejection, drops, timeouts, retained fault evidence, recovery and measured limits. Separate simulation results from board measurements.

## Completion sequence and principal risks

Next, define a bounded firmware and host service policy and test recovery with both FIFOs full. Repeat [extracted timing](timing-constraints.md) and the official workflow on the submission revision. Keep assembly fill out of the project GDS. The [density preview](density.md) cleared four markers experimentally. Check the filled shuttle when available. Replan repairs if placement changes.

On one release revision, check firmware capacity, input margins, routing, power integrity, isolation, recovery and first-failure capture.

## Last step only · Optional SPI target demonstration

**Start only after all six gates pass and the baseline is tagged.** The [competition FAQ](https://blog.janestreet.com/protocol-emulator-asic-competition/#faq) treats controller and target support as a plus. Attempt this only if there is time to rerun the full release checks before the submission deadline.

1. Run a mode 0 target on GPIO with the existing ISA and dedicated host interface. Test the [SPI controller](spi-controller.md) separately.
2. Drive CS, clock and MOSI externally. Check contrasting bytes both ways, MSB first. Verify MISO release on deselection and clean restart after interruption.
3. Report the fastest tested clock, CS timing and MISO release bound. Compare pins with host data for both roles. Rerun RTL, gate, GDS and precheck tests.

Use the extended revision only if all checks pass in time. Otherwise submit the saved baseline. Record the submitted revision and keep the receipt in either case.
