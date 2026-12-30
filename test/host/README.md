# Serial host verification

Run `python3 tools/run_host_rtl.py` from the repository root with Python 3.11+,
Icarus Verilog and Yosys installed. Add `--offline` once the pinned IHP SRAM
models have been cached. The runner generates the monitor traces, checks
scenario order and saves logs and `host_rtl.json` under `reports/local/host-rtl/`.

The [Day 22 run](../../reports/day22_host.json) passed 67 serial cases
with 457,462 checks and nine controller fault cases with 1,237 checks.
It repeats the [bit-count workload](../../reports/host_bit_count.json)
and adds six checks of fault timing around a serial acknowledgment.

## Fault capture during serial acknowledgment

The [ACK tests](ack_checks.vh) run the same three timings on each core.
Both programs first time out waiting for GPIO 7 at PC 0, send data and
wait for GPIO 6 at PC 3. An unrelated one-tick low pulse on GPIO 0
violates a two-tick WIDTH rule, filling the third record.

The host sends a real `ACK_SNAPSHOT` packet. The selected core consumes
the acknowledgment on the 16th rising system clock edge after CS rises.
The bench shifts a one-tick GPIO 6 pulse to release both programs two
ticks before the desired failure. The selected core tries to send to
its full FIFO on the same edge that the peer receives from it.

| SEND failure relative to ACK | Selected record after both programs halt |
| --- | --- |
| One tick before | The first timeout blocks the second fault. ACK then clears the slot. |
| Same tick | The new MAILBOX_FULL failure replaces the timeout. |
| One tick after | ACK clears the slot first. The next failure fills it. |

Read-only probes check the ACK pulse, execution edge and slot validity.
The host checks both live queue depths, the peer's original timeout and
the monitor's WIDTH record before reading the selected slot. All 14
bytes must match, including an all-zero reply for an empty slot. Each
replacement must show PC 4, GPIO `0xa1`, the predicted timestamp and
the pre-transfer counts `(2, 1)` or `(1, 2)` in sender order. Both live
counts are already one. The serial checks also compare all 24 bytes
of the monitor reply against the earlier waiting context.

As a negative control, a temporary simulation copy allowed capture only
when the old slot was empty. The one-tick-early case still passed and
`core0_fault_on_ack` failed at the check for a valid replacement on
the ACK edge. The unmodified RTL passed all six cases.

## Synchronized monitor tests

The [trace generator](../../tools/monitor_traces.py) specifies raw pin
schedules and expected events directly from edge spacing. It uses neither
the emulator's detector nor its host codec. The [monitor checks](monitor_checks.vh)
configure and arm the monitor over SPI, drive the raw GPIO pins and read
back every byte of the [24-byte response](../../docs/host-interface.md#timing-monitor-commands).

Across 131,416 raw samples, 15 traces stay clear and 15 produce a total
of 17 decision edges. The bench checks WIDTH and WINDOW one tick below,
at and above both inclusive bounds. Other cases cover deadline ties at
zero and at 65,535, late responses, different GPIO lanes and polarities,
simultaneous causes with different intervals, I2C phase exclusions and
a 65,539-tick interval that saturates at 65,536.

The bench launches each raw value on a falling edge or 1 ps before the
next rising edge. If that rising edge is N, the input stages sample at N
and N+1. The monitor and cores consume the sample at N+2. A separate clock
count from reset release supplies the expected timestamp. Read-only probes
check the live hits, both intervals and all 109 saved bits after each edge.
The runner repeats a failing pulse with the expected decision one tick
early and requires the bench to reject it on the synchronization check.

Two further scenarios check the command boundary.

- Invalid requests and a bad CRC must leave the configuration intact.
  A hit after a short read leaves the original empty response available
  for replay. A fresh read after disarming must still show the hit.
  Chip disable clears the settings, armed state and saved record.
- Both cores already hold failures when a single synchronized sample
  releases both WAITs and triggers WIDTH and MISSING. The record must
  show the pre-release PCs 3 and 2, FIFO counts `(2, 1)` and WIDTH as
  the winner. An ACK for core 0 preserves the monitor. The bench then
  aligns a new WIDTH violation with the edge that consumes `ACK_MONITOR`.
  The new record wins and reports both cores stopped. A separate monitor
  ACK clears only that slot, leaving core 1's WAIT_TIMEOUT readable.

## Deadlines across timestamp wrap

Four [Day 21 scenarios](wrap_checks.vh) check the shared 32-bit
timestamp while an SPI STATUS response is in flight. The bench loads
both programs, configures MISSING, arms the monitor and starts both cores
through the serial interface. With both engines waiting for GPIO 0 low,
the bench seeds only the shared timestamp register on a falling edge.
This simulation shortcut avoids a four-billion-cycle initial delay. The
counter then increments normally. An independent tick loop checks every
increment through zero. These are RTL tests with internal probes.

The synchronized fall of GPIO 0 opens a 2,048-tick monitor deadline and
releases both cores. Two ticks later, core 0 waits for GPIO 1 high and
core 1 waits for GPIO 2 high. Their 2,046-tick waits expire on the same
edge as the monitor. One input rises on that exact sample and the other
rises one tick late.

| Deadline timestamp | Input on time | Core 0 | Core 1 | Monitor watching GPIO 1 |
| --- | --- | --- | --- | --- |
| `0xffffffff`, `0`, `1` | GPIO 2 | TIMEOUT | EVENT | MISSING at the deadline |
| `0` | GPIO 1 | EVENT | TIMEOUT | No hit |

STATUS must preserve the pre-wrap WAIT state even though both programs
halt before the response completes. Afterward the host reads all 24
monitor bytes and both 14-byte core records. The bench checks the valid
bit independently of the timestamp, including a valid failure at zero.
It also checks the GPIO sample, both pre-resolution monitor PCs and
phases, the captured queue counts and the absence of a peer fault.

In a separate copy of `mpe_system.v`, replacing only the monitor's
timestamp input with `timestamp == 0 ? 32'd1 : timestamp` caused
`monitor_late_at_wrap` to fail on SPI readback. The immediately preceding
trial with the decision at `0xffffffff` still passed.

## End-to-end pin tests

`tb_host.v` connects the real serial link, command controller, shared timestamp,
input/reset synchronizers, timing monitor, both processor cores and the pinned SRAM
functional models through `mpe_system`. All program and data writes use the
external SPI pins. The simulation-only counter seed described above is
the only direct write to internal state. The bench never writes a
processor register or RAM through the simulator hierarchy.

The host driver independently constructs request packets and checks the
response sequence, status, payload length, CRC and zero padding. The
packet CRC helper must produce `0x4b37` for `123456789`. The test does
not reuse the RTL's CRC logic or the Python host dispatcher to compute
its expected errors.

The host also uploads the [bit counter](../../firmware/examples/bit_count.asm)
as fixed instruction words to core 1 and starts both cores together.
The eight bytes `00 ff a5 81 3c 7e 10 55` contain 29 set bits. Both
core 1's R0 and the SPI readback of data word 255 must return 29 while
core 0 continues to drive the checked GPIO schedule.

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
| Useful firmware | Core 1 counts set bits in eight bytes while core 0 generates the continuously checked pin schedule |

For coherent STATUS testing, a testbench-only history records each core-0 state
before its clock edge. The response's timestamp selects one history entry, and
all 24 response payload bytes must match that one entry. The test also repeats a
response after the core has advanced and checks all 40 fetched bytes remain
unchanged. These checks establish both coherent capture and immutable replay.

An independent testbench observer checks a fixed five-instruction loop.
GPIO must alternate high for 18 ticks and low for 20 ticks. Host traffic
cannot add even one cycle to those intervals on this workload.

The `asynchronous_reset_release_and_gpio_sampling` scenario checks
[reset and input timing](../../docs/reset-and-cdc.md).
Read-only hierarchy access observes internal core/control state, reset and
GPIO synchronization and collects the STATUS history. All stimulus uses
SPI, external pin inputs, reset or enable.

## Failures and evidence

Each completed group prints one `CASE_PASS`. The serial runner expects
the generated `monitor_` names first, then the names in [cases.json](cases.json).
The controller bench follows [fault_cases.json](fault_cases.json).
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
