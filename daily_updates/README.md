# Daily updates

The [project checklist](../docs/project-status.md) tracks completed and remaining work. Each entry below describes the design and test results at that stage.

**Latest update** · [Day 15](Day15.md) covers 100 kHz I2C reads, writes and clock stretching.
The [controller guide](../docs/i2c-controller.md) shows how to load a transfer and interpret a timeout.

**Current scope** · UART, SPI controller and I2C controller firmware remain in the submission plan.
The next milestone is the independent timing monitor. Earlier entries preserve the tests and plans from each day.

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
| [Day 13](Day13.md) | Full-duplex UART firmware, fault recovery and an independent Modbus CRC reference |
| [Day 14](Day14.md) | SPI controller modes 0–3, independent target, programmable timing and concurrent CRC |
| [Day 15](Day15.md) | Open-drain I2C controller, repeated START, ACK/NACK and bounded clock stretching |
