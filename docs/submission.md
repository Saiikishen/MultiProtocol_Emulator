# Jane Street ASIC competition submission draft

These answers describe [Day 18 at `97d0a8e`](https://github.com/Saiikishen/MultiProtocol_Emulator/commit/97d0a8e8f891673a19c8c26650632ea8773db628).
The first four fields have a 100-word limit each. Copy the answer text
without the headings and word counts. The fifth field links directly to
the reviewed revision.

## 1. Which protocols have you demonstrated?

*89 words*

We simulated full-duplex 8E1 UART, a 200 kHz SPI controller (modes 0–3) and a 100 kHz I2C controller with repeated START and clock stretching. Two on-chip engines run firmware from private SRAM and time GPIO edges. The host assembles firmware and uses a separate SPI port to upload programs, start execution and read results.

Adapt firmware/spi/controller.asm.in and the peer in test/test.py for new framing. Change half from 50 to 100 in test_spi_controller_pins. Run make -C test PWD=. COCOTB_TEST_FILTER=test_spi_controller_pins to assemble, upload and verify 100 kHz SPI without changing RTL.

## 2. Which 2–3 capabilities are you most proud of?

*88 words*

These pin tests passed at 20 MHz in RTL and gate-level simulation (test/test.py, reports/day18_routed_gates.json).

In test_i2c_controller_pins, the data arrived correctly but SCL stayed low for 137 ticks. The monitor flagged the 130-tick limit violation without changing any of 11,320 samples.

In test_uart_duplex_pins, concurrent reception left 9,744 transmit ticks unchanged. The receiver flagged a parity error and decoded three subsequent bytes correctly.

In test_serial_dual_core_pins, a timeout snapshot preserved queue depths (1, 2) after counts changed to (0, 2).

Board timing and monitor isolation during UART and SPI remain untested.

## 3. How did you verify your design?

*84 words*

We compared RTL with a cycle model across 431 cases covering all 31 instructions and both SRAM banks. The serial bench exercised 57 host scenarios and nine controller fault cases. Simulated peripherals reacted to observed pin edges. Four cocotb tests loaded firmware over SPI on RTL and the routed netlist. Tiny Tapeout GDS generation, precheck and gate simulation passed in GitHub Actions run 51995363281. We checked extracted timing separately at three corners.

See test/README.md and docs/monitor-integration.md#reproduce-locally for commands and reports/day18_verification.json for results and versions.

## 4. If you used AI tools, how did you convince yourself of the design’s correctness and consistency with the spec?

*89 words*

Codex assisted with design, RTL, software, tests, measurements and documentation. The model and RTL could share a mistake, so we derived expected monitor decisions directly from 30 GPIO edge schedules (tools/monitor_traces.py), including responses exactly at the deadline. We moved one expected violation a tick early and required the bench to reject it for that exact reason.

Yosys checked FIFO ordering and failure record retention over ten steps, with witnesses for simultaneous requests and replacement during acknowledgment (test/core/README.md). These are bounded component checks. We have no FPGA or silicon measurements.

## 5. Where can we read about your design?

- [Architecture](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/docs/architecture.md#purpose-and-agreed-structure) — Two engines, GPIO ownership, private SRAM and mailboxes.
- [Instruction encoding and timing](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/docs/isa-v0.1.md#candidate-state-and-encoding) — 32-bit instructions, execution costs and deadline semantics.
- [Program upload and host interface](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/docs/host-interface.md#request-response-and-recovery) — SPI framing, CRC, command payloads, loading and recovery.
- [Firmware example](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/docs/spi-controller.md#run-a-transfer) — Editable SPI assembly, on-chip data layout and timing.
- [Independent timing monitor](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/docs/monitor-integration.md#which-clock-edge-is-recorded) — How a synchronized input becomes a timestamped failure record.
- [Tests and reproduction](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/docs/monitor-integration.md#reproduce-locally) — Commands for model, RTL, formal, gate and physical checks.

## Evidence for the answers

| Claim | What to inspect | Result at `97d0a8e` |
| --- | --- | --- |
| Reloadable firmware | [SPI program](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/firmware/spi/controller.asm.in), [assembler and SPI upload](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/test/test.py#L91-L100), [mode loop](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/test/test.py#L291-L312) | All four modes passed with 50 clocks per half-period. The 100-clock edit is a separate local RTL exercise. |
| Concurrent UART | [Pin test](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/test/test.py#L211-L243) | Five 8E1 frames at 174 clocks per bit, plus one idle bit. The second received byte has bad parity. |
| I2C monitoring | [Read and comparison](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/test/test.py#L343-L410), [routed results](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/reports/day18_routed_gates.json) | A 37-tick stretch on clock five triggered the monitor. Both runs returned `a5 5a`. |
| Saved mailbox state | [Pin test](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/test/test.py#L118-L162), [timeout program](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/firmware/examples/mailbox_failure.asm) | A full queue timed out at PC 2. A later receive changed the live counts before SPI readback. |
| Independent checks | [Edge schedules](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/tools/monitor_traces.py), [deliberate mismatch](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/tools/run_host_rtl.py#L107-L115), [formal harnesses](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/test/core/README.md) | 30 traces, 131,416 raw samples and three ten-step checks. |
| Physical timing | [Extracted results](https://github.com/Saiikishen/MultiProtocol_Emulator/blob/97d0a8e8f891673a19c8c26650632ea8773db628/reports/day18_gds_repair.json) | Local minimum setup slack of 25.531 ns and hold slack of 81.3 ps at a 50 ns period. Nominal RC only, with a −55 °C SRAM proxy for fast −40 °C logic. |

The [RTL run](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/51995363202) and [gate simulation](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/51995363281/job/160789971724)
each passed all four pin tests. The [GDS build](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/51995363281/job/160762859899)
and [Tiny Tapeout precheck](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/51995363281/job/160789971738) passed on the same commit.
The gate tests use functional cells without delay annotation. See also the
[230 Python tests](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/51995363227), [core and formal checks](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/51995363207)
and [serial host tests](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/51995363217).

## Candidate update for question 2

Use this 87-word alternative once the submission revision passes the
[monitor comparisons](../test/README.md#compare-monitor-observations-across-rtl-and-gates)
and the [WAIT benchmark](../test/README.md#compare-wait-and-polling).
The current evidence is in the [Day 19 comparison](../reports/day19_monitor_isolation.json)
and [Day 20 routed test](../reports/day20_routed_gates.json).

In 20 MHz RTL and routed simulations, native WAIT caught 64/64 one-tick pulses across 64 arrival times. Counted polling caught 8 and unrolled polling caught 16. Running the second core changed no response times (test/benchmark_wait.py, reports/day20_wait_benchmark.json).

Arming the monitor left 68,278 paired samples unchanged across UART, SPI and I2C. It flagged a 131-tick I2C clock low even when the data was correct.

When a clock edge never arrived, the monitor and core recorded the same timeout tick (test/test.py, reports/day19_monitor_isolation.json).

Physical pulse capture and board timing remain untested.

## Candidate update for question 3

Use this 76-word alternative after repeating the [stream](../test/README.md#stress-the-mailboxes-during-host-traffic),
[recovery](../test/README.md#retry-a-snapshot-during-fault-recovery),
[serial ACK tests](../test/host/README.md#fault-capture-during-serial-acknowledgment)
and [bounded proofs](../test/core/README.md) on the submission revision.
See the [Day 22 results](../daily_updates/Day22.md) for the deliberate failure and simulation limits.

We compared 431 dual-core RTL cases with a cycle model and exercised 67 SPI host scenarios. Both cores exchanged 2,048 ordered words each way under host traffic. We injected faults one tick before, on and after acknowledgment. RTL and routed simulations replayed the original SPI reply after firmware recorded a new fault. Removing the firmware ACK made the fresh read fail. Three ten-step proofs checked FIFO order and record retention. Rerun using test/README.md, test/host/README.md and test/core/README.md.

## Candidate update for question 4

Use this 84-word alternative after repeating the [digital regression](regression.md)
and checking the [results](../reports/day23_regression.json) on the submission revision.

Codex assisted with RTL, firmware, tests and documentation. To check that the tests could detect mistakes, we shortened a firmware timeout by one tick, blocked SPI READY and forced an unknown value on MISO in separate simulations. Each failed for the predicted reason. The unchanged firmware passed all eight pin tests. We compared GPIO observations with independent schedules and checked FIFO ordering and record retention with ten-step Yosys proofs. See docs/regression.md and docs/formal-checks.md for commands and assumptions. We have no FPGA or silicon measurements.

## Before submitting a later revision

- Run the [digital regression](regression.md) from a clean checkout, including
  the editable example. The [request and acknowledgment exercise](../test/README.md#try-a-different-protocol-without-changing-rtl),
  [WAIT benchmark](../test/README.md#compare-wait-and-polling),
  [concurrent stream](../test/README.md#stress-the-mailboxes-during-host-traffic)
  and [delayed snapshot read](../test/README.md#retry-a-snapshot-during-fault-recovery)
  are separate from the four tests in the Day 18 GitHub run.
- Repeat GDS, precheck, gate simulation and the [verification commands](monitor-integration.md#reproduce-locally)
  for the proposed revision. Check the actual result counts, clock margins
  and any limitations before updating the answers.
- Point every link and run number at the revision being submitted. Confirm
  the AI disclosure covers the tools and work used throughout the project.
  Recount the four fields after editing. Keep the [release checklist](project-status.md#gate-6-package-a-reproducible-submission)
  with the evidence for that revision.
