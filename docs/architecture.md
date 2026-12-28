# Architecture contract: provisional implementation

Updated **28 December 2026**. The Tiny Tapeout fabrication top
[`tt_um_saiikishen_mpe`](../src/project.v) instantiates the two programmable
cores, their private SRAM banks, the serial loader and the
[timing monitor](monitor-integration.md) through `mpe_system`. The host supports
[21 commands](host-interface.md#commands) over the existing SPI pins.
[Day 11](../daily_updates/Day11.md) added inter-core transfers.
[Day 12](../daily_updates/Day12.md) records both FIFO counts at failure. The Day 11
[local timing repair](../reports/day11_gds_repair.json) fixes a short
SPI input path on the mailbox placement. The internal load edits are specific
to the measured layout. The input delays use the current sampled pin connections.

Update, 25 November: the separate [v0.1 instruction contract](isa-v0.1.md),
Python model, assembler and small firmware examples are now available. They
use provisional 16-bit registers and 32-bit instructions. They do not implement
the SPI loader, mailboxes or monitor hardware, and their candidate capacities
remain subject to firmware sizing and physical validation.

Update, 28 November: the [host command contract](host-interface.md), byte-level
loader model, [physical pin proposal](pin-map.md) and [memory study](memory-plan.md)
are available. The provisional memory mapping uses a private 512x32 single-port
SRAM per core, split into 256 instruction words and 256 low-half data words.
At that milestone, neither SPI RTL nor SRAM integration had been implemented
or physically tested.

Update, 30 November: [Day 4](../daily_updates/Day4.md) implements and tests standalone
single-bank and dual-bank SRAM adapters using the exact pinned functional PDK
model. Generic synthesis retained two real macro instances. At this milestone
the Tiny Tapeout top still contained the original adder.

Update, 7 December: [Day 5](../daily_updates/Day5.md) connects two reusable cores to those SRAM
banks through a direct synchronous control interface. All 29 operations, pin
waits, per-core first-failure records and independent run control are implemented.
Local differential tests pass 369 cases and 200,827 edges against the Python
model; generic synthesis retains both SRAM instances. See the
[RTL contract](core-rtl.md) and [saved results](../reports/core_rtl_v0.1.json).
At that milestone, serial loading/CDC, mailboxes, the independent monitor,
complete firmware and emulator physical integration remained open.

Update, 12 December: [Day 6](../daily_updates/Day6.md) adds a mode-0 SPI transport, all 14 host
commands, complete-image length/order/CRC validation and immutable responses.
`mpe_system` also supplies the shared timestamp, input synchronizers and reset/
disable handling. See the [host RTL contract](host-rtl.md), [SPI timing contract](spi-link.md)
and [serial verification report](../reports/host_rtl_v0.1.json) for exact scope
and recorded evidence. Digital synchronization tests do not establish physical
CDC margins or a silicon rate.

On 13 December the [wrapper test](../test/README.md) passed locally in RTL.
It uses the same project source list as the fabrication flow and drives only
external pins. Two different programs enabled GPIO 0 and GPIO 7 on one clock
edge. Core 1 sampled the input byte and stored it in its own SRAM. The host
stopped core 1 and read back that word while core 0 kept driving GPIO 0.

## Purpose and agreed structure

Build a protocol emulator whose pin behavior is controlled by reloadable
firmware. The submission examples cover [full-duplex UART](uart.md),
an [SPI controller](spi-controller.md) and an [I2C controller](i2c-controller.md).
Demonstrate concurrent operation, bounded recovery and independent timing
checks. The [active checklist](project-status.md) tracks remaining work.

| Element | Agreed design requirement |
| --- | --- |
| Engines | Two instances of one reusable core design, with independent PCs, registers, timers and working state. Both use a common system clock. |
| Program access | Private, independently writable program banks with independent fetch access sufficient for the documented instruction timing. No hidden shared-memory stall may invalidate that timing. |
| Host interface | SPI loading/control with explicit core selection. Program writes are allowed only to the selected stopped core; prohibited writes are rejected. The loader is distinct from firmware SPI emulation. |
| Coordination | Two directional FIFOs (two 16-bit words each), independent run/stop control, a simultaneous-start operation and a shared timestamp. |
| Pin ownership | One engine owns each driven output. Both may observe inputs. Ownership changes require the affected engines to be stopped; conflicts are rejected. |
| I2C pins | Open-drain behavior through output enables, with external pull-ups. The design must never actively drive the bus high. |
| Diagnostics | Per-core wait and failure logic, plus an independent two-signal timing monitor with its own failure record. |

The timing-isolation requirement applies to independent programs using private
state and disjoint driven pins, under a defined host-access policy. Starting,
stopping or stalling the peer must not change scheduled pin transitions. Shared
mailbox interactions follow the [transfer timing rules](isa-v0.1.md#inter-core-transfers).
Day 5 tests
exercise private execution while the peer runs, waits, stops and reloads. This
is functional RTL evidence under the direct synchronous interface. Day 6 adds
serial host traffic around the same private core ports. Its supported cases are
recorded in the serial regression; routed timing isolation and complete-protocol
workloads remain acceptance requirements.

## Reset, loading and restart

`rst_n` must establish a known control state and safe pin behavior without
assuming initialized flip-flops or memory. Reset invalidates loaded-program
status and stops execution. Starting an unloaded core must not execute stale
memory or drive pins unexpectedly.

After power loss or deselection/reselection, the host must reset/reinitialize
the design, configure ownership and reload both images before starting them.
The host contract now specifies stop/start and program-valid transitions:
BEGIN invalidates only the stopped target, contiguous chunks fill the bank, and
COMMIT validates length/CRC before enabling execution. It does not preserve the
previous image during replacement. Reset, stop, timeout recovery and fatal-fault
output behavior remain distinct. Model tests cover the complete byte-level
contract. Day 5 RTL tests cover running-peer access restrictions and SRAM port
handoff through a direct synchronous interface. The Day 6 serial controller now
validates packet framing and CRC before issuing that interface's requests.

The core's direct COMMIT remains a **trusted internal handoff**. The enclosing
Day 6 controller tracks declared length, accepted contiguous words and rolling
image CRC; it requests COMMIT only when the complete image passes validation.
A packet or chunk rejection cannot partially write its requested span. An
unexpected downstream bus error is a separate integration failure, returns
INTERNAL_ERROR and requires reset/reload; already acknowledged writes are not
rolled back.

`mpe_system` asserts reset asynchronously and releases it after two system-clock
edges. It synchronizes programmable inputs and gates outputs during reset or
disable. Setting `ena=0` resets the cores, uploads, responses, monitor
configuration and saved records. Re-enabling requires configuration and reload.
The [wrapper](../src/project.v)
passes `ena` and `rst_n` through to this reset and output control logic.

## Three priority features

**F1: native event-or-timeout.** A wait resolves to EVENT or TIMEOUT for a
selected pin condition or supported FIFO/mailbox-ready condition. Firmware
chooses the recovery path. Pin waits are implemented and tested in both model
and RTL, including immediate events, zero timeout, event-wins deadline ties,
maximum timeout, timestamp wrap and peer execution. SEND and RECV use the same
counter. The tested receiver sees a peer write one tick later. A branch directly
after resolution executes two ticks later. Timeouts do not transfer data.

**F2: coherent first-failure records.** The two cores have separate
records. Each captures cause, PC, shared timestamp, pin levels and both FIFO
counts before any transfers on that edge. The selected
record bank identifies the source. Tests cover retention,
independent clearing, wrap and same-edge acknowledgment with capture taking
priority. MAILBOX_STATUS returns live counts. [READ_SNAPSHOT_EXT](host-interface.md)
returns the stored counts with the core's record. The [monitor](timing-monitor.md#first-violation-record)
has its own record and ACK_MONITOR command. The [three-record bench](../test/core/tb_monitor_cores.v)
checks concurrent captures and independent clearing.
The standalone cores receive a shared timestamp input; Day 6's enclosing system
now supplies its 32-bit tick counter. Serial status/snapshot responses capture
their fields together before response CRC and transmission.

**F3 · Independent two-signal timing monitor.** The [detector](timing-monitor.md)
checks pulse widths, response windows and missing events. It shares the
engines' synchronized GPIO byte and observes two selected lanes. I2C data
checks ignore SDA transitions while SCL is high. The detector and record sample in
parallel. When multiple rules fire, the record saves the full mask and
the interval for the lowest rule ID. It also saves both PCs, phases,
running flags and pre-transfer FIFO counts alongside the time and pins.
The host can configure, arm, read and acknowledge the monitor while both
cores run. The [wrapper test](../test/test.py) compares UART, all four
GPIO SPI modes and I2C with the monitor disarmed and armed. The
[stalled-clock experiment](../daily_updates/Day19.md) exercises independent
monitor and core records on the same clock edge.

## Decisions still open

The v0.1 encoding, 16-bit datapath and memory mapping now have executable model
and RTL implementations. They remain provisional until complete firmware and
physical evidence justify freezing them. Resolve the following:

- Final program sizes, worst-case buffers and area for diagnostics.
- Physical integration of the selected SRAMs, including power connections,
  timing views and available placement/routing margin. Functional read latency
  is tested; macro retention in generic synthesis is not a physical fit result.
- Monitor isolation during concurrent UART and SPI workloads.
- Establish physical synchronization margins and external timing constraints
  for the [implemented pin map](pin-map.md).
- Supply a real host transport driver and validate it against hardware; the
  current software client and serial testbench are simulation infrastructure.
- Supported system clock, protocol rates and timing tolerance. Planning targets
  become supported specifications only after cycle budgets and physical checks.

Memory-bank names do not prove independent access. A Verilog array does not
prove SRAM inference. The complete design must fit and route within the 8x4
CMOS5L boundary using the real memories and constraints.

## Acceptance experiments

1. Load different images through real host pins; exercise fetch, branches,
   working-state access and GPIO. Check unloaded start, invalid selection,
   reset, lost-memory/reload and prohibited active-core writes.
2. Run each disjoint workload alone and concurrently. Compare scheduled edges,
   throughput and latency while the peer runs, waits, stops or reloads.
3. Demonstrate full-duplex UART with one engine transmitting and the other
   receiving against independent external models; inject errors and recover.
4. Run the Day 15 I2C controller against its independent testbench target.
   Check the measured SCL low interval with and without stretching. Verify
   that the monitor records an out-of-window interval while ignoring legal
   START and STOP transitions. Compare pin timing with monitoring disabled.
5. Test wait and monitor boundaries, absent events and counter wrap. Inject
   adjacent/simultaneous failures and delay host reads; prove record stability
   and supported safety properties under explicit assumptions.
6. Compare one-core, dual-core and diagnostics-inclusive implementations with
   identical footprint, flow and clock constraints. Inspect retained hardware,
   real memory placement, routing and extracted timing; account for missing
   logic before making a feasibility decision.

## Next decision sequence

The [Day 18 routed design](monitor-integration.md#extracted-results)
includes the monitor, both cores and both SRAMs. It meets the 50 ns target
at the three local corners with nominal RC extraction. Repeat routing,
power and timing checks on the submission revision and use the measured
margins and storage needs to set final capacities and supported rates.

Follow the [development checklist](development.md) and attach source revisions,
assumptions and evidence to every claimed result.
