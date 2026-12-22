# Serial host verification

Run `python3 tools/run_host_rtl.py` from the repository root with Python 3.11+,
Icarus Verilog and Yosys installed. Add `--offline` once the pinned IHP SRAM
models have been cached. The runner checks the exact ordered scenario lists in
`cases.json` and `fault_cases.json`, captures the logs and retains evidence
under `reports/local/host-rtl/`.

## End-to-end pin tests

`tb_host.v` connects the real serial link, command controller, shared timestamp,
input/reset synchronizers, both processor cores and the actual pinned SRAM
functional models through `mpe_system`. All program and data writes use the
external SPI pins. The test never writes a processor register or RAM through
the simulator hierarchy and never forces a hardware signal.

The host driver independently constructs request packets and checks the full
response: sequence, status, payload length, CRC and zero padding. The CRC helper
is checked against the literal `123456789 -> 0x4b37` answer. Fixed instruction
words and the CRC result `01 03 00 00 00 0a -> 0xcdc5` provide independent
checks beyond packet round trips. The test does not reuse the RTL's CRC logic or
the Python host dispatcher to compute its expected errors.

The [Day 8 run](../../reports/day8_host.json) covers all 14 host commands
in **21 serial scenarios with 19,738 checks**, plus **seven controller fault
scenarios with 924 checks**. The new fault case checks that a read failing
after one acknowledged word returns an empty error response and leaves the
next successful read clean.

Day 11 adds two global commands and expands the suite to 23 serial scenarios
and eight controller fault scenarios. The controller captures both counts
in sender order when it dispatches `MAILBOX_STATUS`. The test interrupts the
response fetch after eight bytes. After a GPIO edge releases a waiting
sender, the retained response must still report the old counts. A new request
must report the additional word. The tests also reject a clear while either
engine is running and verify that a missing clear acknowledgment times out
without issuing a second request.

Day 12 adds `READ_SNAPSHOT_EXT` (`0x42`) and brings the suites to 25 serial
and nine controller scenarios. The 14-byte reply keeps the 12-byte
`READ_SNAPSHOT` payload and appends the two FIFO counts at the failure edge,
ordered by sender. A receive that times out on the first peer send must
record an empty queue. Another test reads the full-queue failure after
the host has cleared both queues and compares the old and new reply formats.

The simultaneous-failure test starts with both cores running. At PC 2,
core 0 cannot send and core 1 times out waiting for a pin. Both records
must show counts `[2, 1]` and the same timestamp. The host reads only
20 bytes of the response window, through the two count bytes. A GPIO
transition then lets core 0 acknowledge its record in firmware, drain one
word and time out on a second receive. An exact retry must still return
the old response. A fresh read must return `[2, 0]` for core 0. After a
host acknowledgment, core 1 must still return its original `[2, 1]`.
The controller bench also supplies deliberately stale fields with a low
valid bit and checks zero masking. It checks packet encoding at timestamps
`0xffffffff` and `0` using injected records.

| Group | Acceptance checks |
| --- | --- |
| Reset and discovery | Safe outputs, invalid images, literal INFO geometry, empty snapshot, idle poll |
| SPI timing | Six combinations of clock phase and half-period, beginning with the declared minimum of eight system ticks per half-cycle |
| Framing | Empty CS, partial first/final byte, truncation, bad magic/version/length, corrupt CRC, extra bytes and a 300-byte overflow without counter aliasing |
| Transaction boundary | A complete valid packet held under asserted CS cannot create a response or change ownership before CS rises |
| Adjacent windows | A deliberately short one-clock CS gap cannot overwrite a pending command or replay an already consumed reply. Hosts must still allow eight clocks. |
| Read staging | Exercise all 16 read lengths in descending order, check the data and padding, and replay each interrupted fetch byte for byte |
| Response recovery | Short, overlong and partial-bit fetches retain an identical response; only a complete 40-byte fetch consumes it |
| Pending response | A new request or nonzero fetch marker cannot execute, replace or consume the saved response |
| Rejection priority | Unknown command, wrong core, reserved fields, wrong payload sizes, bad counts, no upload and unloaded start |
| Upload validity | Contiguous chunks only; gaps/overlap/range rejected; rolling image CRC; incomplete/bad-CRC commit remains invalid; replacement BEGIN invalidates the old image |
| Capacity | All 256 instructions loaded serially; entry 255 executes, 256 and 65535 reject without aliasing |
| Data | Full 16-word chunks, little-endian readback, bank separation, upper boundaries and rejected writes leaving all prior words intact |
| Pin ownership | Disjoint masks, open-drain subsets, ownership conflict, active-high open-drain fault and selected STOP release |
| Dual start | An unloaded peer or invalid entry starts neither engine; successful START BOTH changes both running bits on one edge |
| Diagnostics | Independent first-failure records, source/cause/PC/timestamp/pins, captured occupancy, selected ACK, interrupted snapshot reads and coherent live STATUS |
| Inter-core mailboxes | Check full and empty causes and timestamps, sender order, immutable status replay, retained data across STOP, rejected clears, and a global clear that preserves fault records |
| Timing isolation | A live pin loop preserves every 18/20-tick edge interval throughout host traffic, rejected running-target commands, peer upload/run and status replay |
| Busy window | A response that becomes ready after CS assertion cannot appear in or be consumed by that already-started busy transaction |
| Reset and disable | Reset during request bits, processing, pending response and response bits; disable releases pins and requires image reload |
| Reset release and GPIO sampling | Check asynchronous assertion, two-edge release and two-stage sampling on all eight lanes with reset release, enable and input changes 1 ps before and after an active clock edge |
| Useful firmware | A serial-loaded CRC kernel executes in core 1 while core 0 generates the continuously checked pin schedule |

For coherent STATUS testing, a testbench-only history records each core-0 state
before its clock edge. The response's timestamp selects one history entry, and
all 24 response payload bytes must match that one entry. The test also repeats a
response after the core has advanced and checks all 40 fetched bytes remain
unchanged. These checks establish both coherent capture and immutable replay.

The live GPIO monitor checks transitions independently of the instruction
interpreter: a fixed five-instruction loop must alternate high for 18 ticks and
low for 20 ticks. Host traffic cannot add even one cycle to those intervals.
This is a checked workload, not a proof for every possible program.

The 24th serial scenario checks [reset and input timing](../../docs/reset-and-cdc.md).
Read-only hierarchy access observes internal core/control state, reset and
GPIO synchronization and collects the STATUS history. All stimulus uses
SPI, external pin inputs, reset or enable.

## Failures and evidence

Each completed group prints one `CASE_PASS` with the name from `cases.json`.
The final `HOST_RTL_PASS cases=N checks=N` appears only after every group has
completed. A failed four-state check prints its group, time and explanation and
terminates unsuccessfully. The runner rejects missing/duplicate/out-of-order
groups, missing summaries and inconsistent case counts. Check totals count
runtime comparisons, including packet padding and repeated GPIO intervals;
they are not separate formal properties or instruction counts.

The separate controller-fault testbench exercises downstream errors/timeouts
with a mock interface. Its evidence is distinct from the end-to-end real-SRAM
run. Neither testbench replaces static timing, CDC analysis, metastability
characterization, physical sign-off or gate-level simulation. The SPI timing
sweeps validate the stated digital sampling assumptions; they do not establish
a silicon clock rate. Uninitialized data reads are deliberately excluded
because the SRAM has no initialization-validity tracking.
