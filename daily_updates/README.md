# Daily updates

The [project checklist](../docs/project-status.md) tracks completed and remaining work. Each entry below describes the design and test results at that stage.

**Latest update** · [Day 28](Day28.md) measures service gaps, throughput
and blocking. The [mailbox sweep](../docs/mailbox-timing.md) shows
when a delayed receiver first causes a sender to time out.

**Current scope** · UART, SPI controller and I2C controller firmware remain in the submission plan.
Next, test bounded retries and recovery when both FIFOs are full. Earlier entries preserve the tests and plans from each day.

| Day | Work |
| --- | --- |
| [Day 1](Day1.md) | Tiny Tapeout setup and baseline build |
| [Day 2](Day2.md) | Instruction set, assembler and cycle model |
| [Day 3](Day3.md) | Host loading, pin map and memory planning |
| [Day 4](Day4.md) | Private SRAM adapters and verification |
| [Day 5](Day5.md) | Dual-core execution with SRAM |
| [Day 6](Day6.md) | SPI programming and image validation |
| [Day 7](Day7.md) | Tiny Tapeout integration and physical feasibility |
| [Day 8](Day8.md) | SPI buffer changes and routing congestion |
| [Day 9](Day9.md) | Post-route timing and SRAM power checks |
| [Day 10](Day10.md) | Electrical and antenna repairs |
| [Day 11](Day11.md) | Inter-core mailboxes and bounded waits |
| [Day 12](Day12.md) | FIFO counts at first failure and extended SPI snapshot reads |
| [Day 13](Day13.md) | Full-duplex UART firmware, parity error recovery and transmit timing during reception |
| [Day 14](Day14.md) | SPI controller modes 0–3, independent target, programmable timing and concurrent execution |
| [Day 15](Day15.md) | Open-drain I2C controller, repeated START, ACK/NACK and bounded clock stretching |
| [Day 16](Day16.md) | Standalone timing detector, pulse and response boundaries, clock deadlines and I2C phase checks |
| [Day 17](Day17.md) | First monitor violation, simultaneous core failures, independent acknowledgments and timestamp wrap |
| [Day 18](Day18.md) | Synchronized monitor integration, SPI control, I2C pin comparison, mapped cost and routed timing closure |
| [Day 19](Day19.md) | UART and SPI monitor comparisons, inclusive I2C limits and a missing clock edge |
| [Day 20](Day20.md) | Native WAIT and polling, pulse coverage, latency, jitter and deadlines with an idle and active peer |
| [Day 21](Day21.md) | Concurrent SPI and mailbox traffic, deadline checks, individual restart and timestamp rollover |
| [Day 22](Day22.md) | Delayed SPI replay, firmware recovery and failures before, on and after host acknowledgment |
| [Day 23](Day23.md) | Reproducible digital regression, three deliberate failures, firmware hashes, seeds and proof assumptions |
| [Day 24](Day24.md) | Firmware sizes, full data banks, oversized requests and readback with functional SRAM |
| [Day 25](Day25.md) | Linux SPI host, verified program reload, preserved diagnostics and interrupted response recovery |
| [Day 26](Day26.md) | GPIO ownership proofs, wait deadlines, maximum-length simulations and deliberate RTL faults |
| [Day 27](Day27.md) | Clock, I/O and SRAM timing replay, corner assumptions, warnings and six overload checks added to the plan |
| [Day 28](Day28.md) | Protocol service gaps, SPI host bandwidth and mailbox timing across 55 balanced and uneven schedules |
