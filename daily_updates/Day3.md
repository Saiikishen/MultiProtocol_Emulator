# Day 3: host loading, pin map and memory candidate

28 November 2026. Day 3 connects the Day 2 assembler and engine model to a
binary host-command interface. A host can load separate images, initialize
working data, assign pins and start both engines together. This contribution
also defines the proposed pins and selects a memory candidate for the first
SRAM integration experiment.

**The Verilog top is still the adder baseline.** These results verify software
contracts and planning arithmetic. They do not establish working SPI hardware,
SRAM integration, ASIC clock speed or complete protocol support.

## What was added

| Deliverable | Purpose |
| --- | --- |
| [Host contract](../docs/host-interface.md) | Exact request/response bytes, CRC, READY handshake, command codes, error codes and recovery rules |
| [Host endpoint and client](../emulator/host.py) | Executable command model and a client that uploads images in bounded chunks |
| [Proposed pin map](../docs/pin-map.md) | Dedicated host SPI/READY plus eight programmable protocol lanes |
| [Memory study](../docs/memory-plan.md) | Actual pinned IHP macro views, logical-to-physical mapping, read timing and integration gates |
| [Capacity report](../reports/memory_plan_v0.1.json) | Reproducible storage calculations, example occupancy and source provenance |
| [Dual-core host demo](../tools/run_host_demo.py) | Load UART TX and CRC programs through packets, start together, verify both results |
| [Host tests](../tests/test_host.py) and [memory tests](../tests/test_memory.py) | Corrupt/partial transfers, reset, bounds, concurrent operation and capacity evidence |

The model workflow now runs all tests, the host demo and both reports, then
saves their JSON results as the `model-results` artifact. It can be started
manually for a software-only contribution without rerunning the adder's physical
build. The existing [physical baseline evidence](../reports/baseline_results_8x4.json)
continues to apply only to the adder.

## Decisions to understand

**One outstanding command, one frozen response.** A request carries at most
32 payload bytes and a CRC. The endpoint accepts the full request before
changing state. The host fetches the response in a separate 40-byte transaction.
Interrupted response reads can replay the same bytes without repeating the
command. Sequence numbers identify responses; they do not deduplicate requests.

**An incomplete image cannot run.** BEGIN invalidates the stopped target's
previous program. Sequential WRITE chunks fill its bank. COMMIT checks the
declared length and whole-image CRC before making it valid. A bad or abandoned
upload leaves that core stopped and invalid; the running peer is unchanged.
This avoids requiring a second full program bank for replacement.

**Two cores have independent memory ports.** The current candidate gives each
core its own `RM_IHPSG13_1P_512x32_c2_bm_bist` macro. Physical words 0..255 store
32-bit instructions; words 256..511 store 16-bit data in their low halves.
Both macros together provide 4 KiB physically for 3 KiB of logical storage.
The unused upper data halves are padding: no physical words remain free.

**Read control state while running; stop before memory access.** Status and
first-failure reads capture registers into an immutable response. Program/data
access requires a stopped target, avoiding conflicts on its single memory port.
START_BOTH checks both targets first so a failure cannot start only one.

**Outline area is only an initial screen.** The pinned LEF gives each candidate
macro a 416.64 by 191.34 micrometer outline. Two outlines occupy about 13.01% of
the measured 8x4 boundary before halos, routing, power, cores and diagnostics.
The [memory study](../docs/memory-plan.md#candidate-macro-source-evidence) links the
primary sources and lists unvalidated physical checks. Complete firmware size
also remains unknown; the existing examples are small fragments.

## Run the contribution

Use Python 3.11 or newer from the repository root; no extra packages are needed.

```sh
python -m unittest discover -s tests -v
python tools/run_host_demo.py
python tools/report_model.py
python tools/report_memory.py
```

The suite has **68 tests**: the previous 33 plus 23 host and 12 memory tests.
The demo writes `reports/local/host_demo.json` and must report:

```text
Host-loaded dual start: UART A5 verified over 160 frame ticks; CRC = 0xcdc5
Core 0 halted after 188 ticks; core 1 after 731 ticks; no failure records
```

All program loading, data initialization and start/readback operations in the
demo use host packets. The harness supplies system ticks and checks every tick
of the UART frame against the expected 8N1 bit values. The second core computes
the CRC of `01 03 00 00 00 0a`; it is not yet a Modbus RTU responder. Host
exchanges have no modeled serial duration, and 16 ticks per UART bit is not a
validated baud rate.

Generate reports in the shown order: the memory report checks the example
report's input hashes and rejects stale executable evidence. To retain local
reports without replacing the checked-in planning artifacts, use:

```sh
python tools/report_model.py --output reports/local/model_examples.json
python tools/report_memory.py --model-report reports/local/model_examples.json --output reports/local/memory_plan.json
```

## Walkthrough and learning goals

1. Read the [wire contract](../docs/host-interface.md#request-response-and-recovery).
   Identify byte order, word addresses, byte lengths and the CRC coverage. In
   `test_literal_frames_byte_order_and_known_crc`, compare a fixed packet with
   the encoder. Be able to explain why SPI bit order and payload endianness are
   separate decisions.
2. Follow BEGIN, WRITE and COMMIT in `HostEndpoint`. Then read
   `test_loading_is_invalid_until_complete_crc_commit` and
   `test_program_order_bounds_and_alignment_preserve_upload_cursor`. Explain
   why a rejected chunk cannot advance the cursor and why an old image is no
   longer usable after BEGIN.
3. Follow the pending-response code and its replay test. Explain why a
   truncated response must not repeat a write or start command, and why a
   sequence byte alone does not make retries safe.
4. Run the demo, then inspect `gpio_changes` and `halt_ticks` in its JSON output.
   Read the peer-loading test to see how it compares every subsequent core
   state and output against a reference run.
5. Read the [SRAM scheduling table](../docs/memory-plan.md#why-one-port-per-core-can-work)
   and the linked IHP datasheet/model. Draw FETCH, EXEC, LD/LOAD and ST on clock
   edges. Explain which address must be ready before each edge and why an
   additional instruction register could change the promised cycle count.
6. Review [reset and timing obligations](../docs/pin-map.md#reset-and-timing-obligations-for-rtl).
   List the properties the byte model cannot test: partial final bits, CS/SCK
   synchronization, first response-bit setup, memory-port handoff and pad timing.
   These become the next RTL verification tasks.

## End-of-day goal and next implementation

Day 3 is complete when the command layout is unambiguous, malformed transfers
cannot partially change modeled state, both cores can be loaded and started
through packets, the pin allocation is documented, and the memory choice has
traceable capacity/source evidence. The included tests and demo exercise those
software requirements.

Next, implement the exact SRAM wrapper and a minimal core/host RTL skeleton.
Test real read latency, masks, reset, simultaneous private accesses and host/core
handoff against the model; then run an 8x4 physical build with real macros and
clock constraints. Full UART RX, SPI, I2C, Modbus RTU, mailboxes and independent
timing-monitor hardware remain later implementation work.

AI assisted implementation, documentation and review. Checks include literal
wire packets, an independently expressed CRC reference, adversarial boundaries,
full UART frame expectations and separate code review. Agent agreement is not
substituted for simulation or physical validation.
