# Architecture contract: provisional implementation

Status: **updated 7 December 2026**. This document records the agreed direction,
implemented components and decisions still open. Standalone dual-core RTL now
implements the provisional ISA using two private SRAM banks. The fabrication
top remains the Tiny Tapeout adder baseline; it does not instantiate the cores.
Neither the adder build nor functional core tests establish full-system
physical feasibility.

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

Update, 30 November: [Day 4](../Day4.md) implements and tests standalone
single-bank and dual-bank SRAM adapters using the exact pinned functional PDK
model. Generic synthesis retains two real macro instances. Processor/serial
host integration and all SRAM physical validation remain open; the Tiny Tapeout
top is still the original adder.

Update, 7 December: [Day 5](../Day5.md) connects two reusable cores to those SRAM
banks through a direct synchronous control interface. All 29 operations, pin
waits, per-core first-failure records and independent run control are implemented.
Local differential tests pass 369 cases and 200,827 edges against the Python
model; generic synthesis retains both SRAM instances. See the
[RTL contract](core-rtl.md) and [saved results](../reports/core_rtl_v0.1.json).
Serial loading/CDC, mailboxes, the independent monitor, complete protocol
firmware and emulator physical integration remain open.

## Purpose and agreed structure

Build a protocol emulator whose pin behavior is controlled by reloadable
firmware. Initial examples cover UART, SPI, I2C and Modbus RTU. The intended
advantage is useful concurrent operation with bounded recovery and inspectable
fault evidence. Core count alone is not a performance or novelty result.

| Element | Agreed design requirement |
| --- | --- |
| Engines | Two instances of one reusable core design, with independent PCs, registers, timers and working state. Both use a common system clock. |
| Program access | Private, independently writable program banks with independent fetch access sufficient for the documented instruction timing. No hidden shared-memory stall may invalidate that timing. |
| Host interface | SPI loading/control with explicit core selection. Program writes are allowed only to the selected stopped core; prohibited writes are rejected. The loader is distinct from firmware SPI emulation. |
| Coordination | Two directional mailboxes/FIFOs, independent run/stop control, a simultaneous-start operation and a shared timestamp. |
| Pin ownership | One engine owns each driven output. Both may observe inputs. Ownership changes require the affected engines to be stopped; conflicts are rejected. |
| I2C pins | Open-drain behavior through output enables, with external pull-ups. The design must never actively drive the bus high. |
| Diagnostics | Per-core wait and failure logic, plus an independent two-signal timing monitor with its own failure record. |

The timing-isolation requirement applies to independent programs using private
state and disjoint driven pins, under a defined host-access policy. Starting,
stopping or stalling the peer must not change scheduled pin transitions. Shared
mailbox interactions need their own explicitly documented timing. Day 5 tests
exercise private execution while the peer runs, waits, stops and reloads. This
is functional RTL evidence under the direct synchronous interface; timing
isolation through the final serial host and routed implementation remains an
acceptance requirement.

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
handoff through a direct synchronous interface.

The RTL COMMIT is currently a **trusted internal handoff**: it checks an active
upload and a declared length of 1..256 words, but does not validate completeness,
chunk order or CRC. The future serial loader must establish those properties
before issuing COMMIT. It is not yet a safe external image-loading interface.

## Four priority features

**F1: native event-or-timeout.** A wait resolves to EVENT or TIMEOUT for a
selected pin condition or supported FIFO/mailbox-ready condition. Firmware
chooses the recovery path. Pin waits are implemented and tested in both model
and RTL, including immediate events, zero timeout, event-wins deadline ties,
maximum timeout, timestamp wrap and peer execution. FIFO/mailbox conditions and
their timing remain open. Backpressure must not introduce an indefinite stall
that defeats a promised bound.

**F2: coherent first-failure records.** Each core and the monitor have separate
records. Per-core RTL records now capture cause, PC, shared timestamp and pin
levels; the selected record bank identifies the source. Tests cover retention,
independent clearing, wrap and same-edge acknowledgment/capture: new capture
wins. Monitor records, rule/interval fields and FIFO occupancy remain planned.
The enclosing system must supply the shared timestamp counter; the standalone
cores currently receive it as an input.

**F3: independent two-signal timing monitor.** Observe selected synchronized
signals while the engines execute. Planned rules cover pulse widths,
cross-signal timing windows and missing events. Define arming, phase exclusions,
boundaries, latency and observable pulse limits. The monitor must distinguish
I2C START/STOP from data-phase checks. It is not an analog measurement tool or
a complete protocol-compliance checker.

**F4: stateful I2C sensor/fault profile.** Firmware on either engine implements
a register pointer, readable data and writable configuration. Host-loaded
settings control NACK-first-N and bounded clock stretching. Define qualifying
accesses, counter resets and state across partial transactions, repeated START,
STOP and reset. Profile changes must not require changing RTL.

## Decisions still open

The v0.1 encoding, 16-bit datapath and memory mapping now have executable model
and RTL implementations. They remain provisional until complete firmware and
physical evidence justify freezing them. Resolve the following:

- Complete-program needs and any resulting ISA/capacity changes, including
  mailbox operations and arithmetic needed for full protocol parsing.
- Physical integration of the selected SRAMs, including power connections,
  timing views and available placement/routing margin. Functional read latency
  is tested; macro retention in generic synthesis is not a physical fit result.
- Mailbox/FIFO widths and depths, monitor rule count, extended snapshot layout
  and priority rules; integration of the common 32-bit timestamp counter.
- Validate the provisional host commands, concurrent status reads, program-valid
  rules and pin map in RTL; establish actual synchronization and command latency.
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
4. Demonstrate the I2C fault fixture: one engine emulates the sensor while the
   other observes the controller's UART recovery report. Correlate both with
   monitor records and the shared timestamp.
5. Test wait and monitor boundaries, absent events and counter wrap. Inject
   adjacent/simultaneous failures and delay host reads; prove record stability
   and supported safety properties under explicit assumptions.
6. Compare one-core, dual-core and diagnostics-inclusive implementations with
   identical footprint, flow and clock constraints. Inspect retained hardware,
   real memory placement, routing and extracted timing; account for missing
   logic before making a feasibility decision.

## Next decision sequence

The cycle contract, assembler, executable model, SRAM wrappers and standalone
dual-core implementation now have differential-test evidence. Next, implement
the validated serial loader and final reset/pin/timestamp wrapper, then run the
emulator through matched physical comparisons. In parallel, size complete
protocol programs and buffers; the existing small kernels do not establish
their needs. Feed measured host and physical timing back into the contracts
before freezing supported capacities and rates.

Follow the [development checklist](development.md) and attach source revisions,
assumptions and evidence to every claimed result.
