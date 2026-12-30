# Day 22 · Reading the first fault during recovery

29 December 2026

**A retried SPI fetch returned the original failure after firmware had
cleared it and recorded a new one.** A fresh read returned the new
failure. The host then cleared the two core records and the monitor
record independently. This exercises T5.5 of the [project plan](../output/pdf/Jane_Street_ASIC_Competition_Project_Plan.pdf).

[Run the test](../test/README.md#retry-a-snapshot-during-fault-recovery) · [Pin and model results](../reports/day22_recovery.json) · [Routed result](../reports/day22_routed_gates.json) · [Serial tests](../reports/day22_host.json)

## What a host should do

If a response fetch ends early, leave the command alone and retry the
full 40-byte fetch from byte zero. Even a short transfer containing a
correct CRC leaves READY asserted. Once the complete fetch consumes
the reply, send a new READ_SNAPSHOT_EXT to inspect the live slot.

An ACK clears the **current** record. There is no record ID in the ACK
packet. If firmware can acknowledge and replace records, coordinate
ownership of the slot before clearing it from the host. In this example
both programs halt before the host issues any ACK.

## What changed while the host waited

The [pin test](../test/fault_recovery.py) uses 29 SPI commands. It
measures time from the first simultaneous high outputs on GPIO 0 and 1,
at chip timestamp 98,186. Both [core 0](../firmware/examples/fault_recovery.asm)
and [core 1](../firmware/examples/fault_peer.asm) use 13 instruction words.
GPIO 7 releases their waits. GPIO 6 remains low.

| Relative tick | Observation |
| ---: | --- |
| 2 | Core 0 receives from an empty mailbox at PC 1. It saves MAILBOX_EMPTY with counts (0, 0). |
| 4 | Both cores time out waiting for GPIO 6. Core 0 preserves its first failure. Core 1 saves WAIT_TIMEOUT. |
| 16,384 | The host begins READ_SNAPSHOT_EXT on core 0. |
| 20,667 | The host ends the fetch after 22 bytes. The response includes the original timestamp 98,188 and a valid CRC. READY stays high. |
| 24,576 | The test raises GPIO 7. Both cores see it three ticks later. |
| 24,583 | Core 0 executes ACK. Core 1 keeps its own record. |
| 24,593 | Core 0 tries a third SEND while core 1 pops the first of two words. The monitor deadline also expires. |
| 24,607 | Both cores have halted. Core 1 has stored `0x1234` and `0x1235`. Both queues are empty. |
| 90,129 | The host retries the fetch 65,536 ticks after the collision. All 22 earlier bytes match and the remaining 18 bytes are zero. |

At 20 MHz the delay from collision to retry is **3.2768 ms**. The
[monitor](../docs/host-interface.md#timing-monitor-commands) expected GPIO 6
to rise within 14 ticks of GPIO 7. Its MISSING record and the new
MAILBOX_FULL record share timestamp **122,779**. Both report GPIO `0x90`
and pre-transfer queue depths (2, 0). The monitor also places the cores
at PCs 10 and 5 in EXEC. The receive succeeds because the FIFO has data.
Space for a new send becomes available on the following edge.

A second unanswered trigger after HALT leaves the earlier monitor context
intact. The host checks the saved records after each independent clear.
The [cycle replay](../tools/check_recovery.py), RTL and functional routed
test agreed on the 24,608 pairs of output and enable bytes through HALT.
Only the pin simulations exercise SPI wire timing.

## When a new failure coincides with a host ACK

The [integrated serial bench](../test/host/ack_checks.vh) repeats three
offsets for each core. The target already holds a timeout record. A full
SEND fails while the peer receives. The bench sends a real ACK_SNAPSHOT
packet and uses internal probes to check its precise consumption edge.

| Failure relative to ACK | Next read of the target |
| --- | --- |
| One tick before | Empty. The occupied slot ignored the new failure, then ACK cleared the old record. |
| Same tick | MAILBOX_FULL. New capture wins. |
| One tick after | MAILBOX_FULL. The cleared slot accepts the next failure. |

All six cases retained the peer timeout and the monitor WIDTH record.
The [serial report](../reports/day22_host.json) covers 67 cases with
457,462 checks plus nine controller fault cases with 1,237 checks.

## How we checked the checks

In an isolated copy, substituting NOP for the firmware ACK left the
retried response correct. The fresh read caught the stale record at PC 1
instead of PC 10. Restoring ACK passed. Another temporary change allowed
RTL capture only when the slot was already empty. The one-tick-early
case passed and the same-edge case failed as expected.

The [model tests](../tests/test_fault_recovery.py) also checked the
65,535-tick wait limit with no trigger, simultaneous capture at timestamp
zero, altered response bytes and rejected logs. The local regression
passed 249 Python tests, 431 dual-core cases, 154 timing cases, lint,
all four standard wrapper tests and the Day 21 stream comparison.
The three [ten-step formal checks](../test/core/README.md) passed and
produced the required witnesses.

AI assisted with the firmware, test design, analysis and documentation.
The [existing routed netlist](../reports/day18_gds_repair.json) uses
functional cells and SRAM models without SDF. The production RTL and
constraints are unchanged. No board or silicon measurements were taken.

**Next step.** Repeat the protocol examples and failure tests together
from a clean checkout, collect seeds and proof assumptions, and verify
that an intentionally failing test stops the regression.

[Previous day](Day21.md) · [Daily index](README.md) · [Next day](Day23.md)
