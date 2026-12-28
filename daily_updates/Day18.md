# Day 18 · The timing monitor joins the dual-core chip

26–27 December 2026

The monitor now observes the same synchronized GPIO byte as both engines.
In a stretched I2C read, it recorded a **137-tick SCL low** against a
130-tick limit. With monitoring off and on, all **11,320 pin samples**
matched. RTL, mapped and routed simulations returned the same 24-byte
record through SPI.

[Integration and reproduction guide](../docs/monitor-integration.md) ·
[Verification](../reports/day18_verification.json) ·
[Area](../reports/day18_area.json) · [Routed timing](../reports/day18_gds_repair.json)

## What changed

[Day 17](Day17.md) established what the first-violation record saves. Today
the [system](../src/mpe_system.v) supplies the synchronized pins, timestamp,
both PCs, execution phases, running flags and FIFO counts. A hit captures
the state on the deciding edge before either engine commits its next state.
The monitor uses no SRAM space and requires no firmware changes.

We brought forward four [SPI commands](../docs/host-interface.md#timing-monitor-commands)
to make the monitor usable through the existing pins and keep its settings
and record observable through synthesis. Configure while disarmed, arm the
monitor, read the record and acknowledge it. The two core records have
independent acknowledgments. A hit on the same edge as a monitor ACK
replaces the old record.

## Two ways to check the timestamp

1. The [serial bench](../test/host/monitor_checks.vh) drives 30 hand-scored
   traces. A byte sampled at edge `n` reaches the monitor and cores at
   `n + 2`. All 17 expected decisions arrived on the specified edge.
   Fifteen traces stayed clear. A deliberately early expectation failed.
2. The [wrapper test](../test/README.md) observes only external pins. The
   target releases SCL after tick 326,497. The first input stage sees the
   rise one tick later. The saved timestamp is 326,500, with core 0 still
   waiting at PC 77. The host reads the expected data `a5 5a` and clears
   the violation without disarming the monitor.

A separate serial case releases both cores from WAIT on a simultaneous WIDTH
and MISSING violation. SPI returns the old PCs 3 and 2 and FIFO depths 2 and
1. The live depths later fall to 1 and 0. A new hit during ACK then replaces
the monitor record while core 1 retains its earlier timeout.

## Local results

| Check | Result |
| --- | --- |
| Python | 230 tests passed, including full response comparison for all 30 traces |
| Serial host | 57 cases and 424,457 checks passed |
| Controller faults | 9 cases and 1,237 checks passed |
| Core and SRAM | 431 core cases, 1,285,122 comparisons, the three-record bench and 10 memory cases passed |
| Standalone detector and record | 154 cases and 294,077 samples including reset passed |
| Bounded checks | All three ten-step assertion runs passed and reached their required witnesses |
| Wrapper | Lint passed. Mailbox, UART, GPIO SPI and I2C passed in RTL and on the mapped and routed netlists |
| Physical timing | Setup, hold, slew, capacitance and fanout passed at all three measured corners after routing |
| Local GDS | [Netgen LVS](../docs/monitor-integration.md#layout-verification) matched the powered netlist with zero errors |

## Cost and next work

The matched dual-core maps retain both SRAMs and all 109 monitor record
bits reach the SPI reply. Standard-cell area increases by **9.14%**,
including host control and readback. Combined cell and SRAM area rises
from 33.21% to 35.05% of the die.

The [pre-placement screen](../reports/day18_timing.json) identified risks
on the unbuffered reset path, SRAM addresses and monitor record. The
physical build below includes the clock tree and extracted wire delays.

### Timing closure · 27 December

The [routed implementation](../docs/monitor-integration.md#extracted-results)
meets the original **50 ns period** with **25.531 ns minimum setup slack**
and **81.3 ps minimum hold slack**. The 109 monitor bits have at least
177.6 ps hold margin. The SDC, RTL and SRAM models are unchanged.

The new layout initially overflowed Metal3 by 17 units. An 18% routing
reserve cleared congestion and kept the zero-overflow check. OpenROAD
buffered the reset distribution and repaired short paths. The final
layout-specific repair split four overloaded clock branches, reduced
signal loads including two long SRAM output wires and added three antenna
diodes. The final checks found no routing, antenna or electrical violations.

These are local results with nominal RC extraction and a −55 °C SRAM
proxy at the −40 °C fast logic corner. The separate
[post-fill pin test](../reports/day18_routed_gates.json) uses functional
models without delay annotation.

**Day 19** can extend the pin test to 29, 30 and 31 ticks of stretch,
giving 129, 130 and 131 ticks low. Keep the firmware timeout fixed and
check that only the last case fills the monitor record. Then compare
UART and GPIO SPI traces with monitoring off and on.

The official Tiny Tapeout run and the full matched one-core and dual-core
comparison remain on the [checklist](../docs/project-status.md).

AI assisted design, implementation, tests, measurements and documentation.
Explicit edge schedules, pin observations, deliberately incorrect expectations
and bounded checks provide independent checks on the model and RTL.

[Previous day](Day17.md) · [Daily index](README.md) · [Next day](Day19.md)
