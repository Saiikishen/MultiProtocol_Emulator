# Day 23 · Reproducing the digital regression

30 December 2026

**Three broken runs had to fail before the healthy design could pass.**
The tests detected a short wait, a missing host response and an unknown
output. The unchanged design then matched all four saved comparison
reports from Days 19–22.

[Run the suite](../docs/regression.md) · [Results](../reports/day23_regression.json) · [Seeds and firmware](../reports/day23_manifest.json) · [Proof assumptions](../docs/formal-checks.md)

## What we tested

The run started from a fresh local clone of [Day 22](https://github.com/Saiikishen/MultiProtocol_Emulator/commit/7bd727926921c98f8c261e0639f093cbf6c0d87b).
We added the Day 23 verification files and two cached IHP SRAM models,
verified both model hashes and checked the production RTL, emulator
and firmware against the baseline. The clone used the tracked reference
reports for expected results and started with no local build products.

Each fault ran in its own temporary directory. The [pin test](../test/try_handshake.py)
caught a 19-tick request where it expected 20, timed out waiting for
CONFIG_PINS when READY was held low, and rejected an X on MISO. Each
make invocation exited with code 2. The runner checked the failing test
name, assertion or exception, diagnostic and seed. The original handshake
then passed with a response and with no peer response.

| Healthy run | Result |
| --- | ---: |
| Python tests | 256 |
| Memory RTL cases | 10 |
| Dual-core RTL cases | 431 |
| Serial host cases | 67 |
| Controller fault cases | 9 |
| Timing cases | 154 |
| Wrapper pin tests | 8 |
| Ten-step assertions and reachability checks | 3 harnesses |

Verilator lint passed. The [formal checks](../docs/formal-checks.md)
covered FIFO ordering, core snapshots and monitor record retention.
The second query in each script had to exhibit a reachable corner case.
The proofs are bounded. GPIO ownership and general wait bounds remain open.

## What the firmware produced

The manifest identifies 11 standalone assembly images and seven generated
programs. The runner compared the exported word files with the saved
program hashes. The UART example sent `00 ff a5 13 81` and received
`93 00 e7 42 ff` in 8E1 at a nominal 115,200 baud. Each SPI mode sent
`96 03 81` and received `42 d9 17`. The 100 kHz I2C controller wrote
`23` and read `a5 5a` from the simulated peripheral at `0x50`.

All ten monitor comparisons matched the recorded digests and records
across **68,278 samples**. The [WAIT benchmark](Day20.md),
[mailbox stream](Day21.md) and [fault recovery](Day22.md) reproduced
their saved outputs byte for byte. The regression checks the current RTL
against those observations. It does not re-run the physical flow.

AI assisted with the runner, tests and documentation. The deliberately
failing simulations, independent pin expectations and separate assertion
and witness checks provide evidence for the tested cases. There were no
new board measurements, gate simulations or timing claims on Day 23.

**Next step.** Check the largest supported firmware images and data buffers
against each core's available memory before fixing the release parameters.

[Previous day](Day22.md) · [Daily index](README.md) · [Next day](Day24.md)
