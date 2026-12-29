# Day 14 — Programmable SPI controller

Core 0 now controls an SPI peripheral on four GPIO lanes while the dedicated
host port remains available for programming and readback. All four SPI modes
exchanged different bytes in each direction. In the Day 14 cycle model,
running core 1 concurrently changed **zero SPI output transitions**.

## Reproduce a three-byte exchange

Run from the repository root with Python 3.11 or later.

```sh
python3 tools/run_spi_demo.py --mode 3 --half-ticks 50 \
  --setup-ticks 63 --hold-ticks 57 --tx 960381 --reply 42d917
```

The [current demo](../tools/run_spi_demo.py) compares an isolated transfer
with a run that uses [bit counting](../firmware/examples/bit_count.asm)
on core 1. It writes assembly, program and data images, and a short
timing report to `reports/local/spi/`. The [controller guide](../docs/spi-controller.md)
covers wiring, timing parameters, host loading and readback.

| Byte | Controller sent on MOSI | Target supplied on MISO | Received word |
| ---: | ---: | ---: | ---: |
| 1 | 96 | 42 | 0042 |
| 2 | 03 | D9 | 00D9 |
| 3 | 81 | 17 | 0017 |

The values are hexadecimal. The first byte is stored at DATA[1]. Each
received byte replaces the corresponding outgoing byte. DATA[255] reports
three complete records. For a new transfer, reload the outgoing bytes.

## How timing stays constant

At 20 MHz, a half-period of 50 ticks gives 200 kHz SCK. The active-low
select signal falls 63 ticks before the first clock edge and rises 57 ticks
after the last. Three bytes need 48 edges with 47 intervals between them.
The target therefore stays selected for 2,470 ticks, or 123.5 µs.

The [firmware](../firmware/spi/controller.asm.in) needs extra work at a byte
boundary. It stores the received byte, publishes the count and loads the
next outgoing byte. These operations add 13 ticks to that path. The
[generator](../emulator/spi.py) shortens the boundary delay by the same
amount so the next launch still occurs exactly on time.

| Mode | Clock idle | Sample | Program words | First edge | Last edge |
| ---: | --- | --- | ---: | ---: | ---: |
| 0 | Low | Rising | 56 | 152 | 2,502 |
| 1 | Low | Falling | 53 | 150 | 2,500 |
| 2 | High | Falling | 56 | 152 | 2,502 |
| 3 | High | Rising | 53 | 150 | 2,500 |

Ticks start at the first instruction fetch in the model. Modes 0 and 2
preload MOSI before selecting the target. Modes 1 and 3 launch the first
bit on the first clock edge. The bus releases 50 ticks after deselection.

## Verification

| Local check | Result |
| --- | --- |
| Python suite | 168 tests passed, including 11 new SPI tests |
| Core RTL | 422 cases passed across 380,582 clock edges and 1,141,746 comparisons |
| SRAM and host | 10 memory cases, 25 host cases and 9 controller fault cases passed |
| Wrapper RTL | Mailbox, UART and all four SPI modes passed through the external pins |
| Routed gate simulation | The same three pin tests passed with two functional SRAM models |
| Existing checks | Verilator lint and ten-step FIFO and snapshot checks passed |

- The [wire model](../emulator/spi_target.py) reconstructs the transmitted
  bytes from GPIO edges. The [target tests](../tests/test_spi_target.py)
  deliberately corrupt clock, select, data and enable traces to check
  that the model rejects them.
- The [firmware tests](../tests/test_spi.py) exercise four timing profiles,
  fixed and seeded payloads, 16-word host chunk boundaries, the maximum
  254-byte burst and invalid counts. Stopping partway through byte two
  released the bus and left a completed count of one.
- Four [direct-core cases](../test/core/README.md) transferred five bytes
  each while core 1 ran a separate program. The tests read back both
  results from the private SRAM banks.
- The [external-pin tests](../test/README.md) load each SPI mode over the
  dedicated host interface, then use a separate simulated peripheral on
  GPIO 0–3. The SPI transaction fits inside the host START reply window.

The [verification report](../reports/day14_verification.json) ties each
result to its local inputs. Reproduce the digital checks with the existing
Linux tools and pinned SRAM models.

```sh
python3 -m unittest discover -s tests
python3 tools/run_memory_rtl.py
python3 tools/run_core_rtl.py
python3 tools/run_host_rtl.py
yosys -s test/core/mailbox_formal.ys
yosys -s test/core/snapshot_formal.ys
make -C test lint
make -C test
python3 -m cocotb_tools.check_results test/results.xml
```

For the gate test, run `python3 tools/run_routed_gates.py RUN_DIRECTORY
--pdk-root PDK_ROOT` with Icarus 13 and the matching CMOS5L PDK.
The local run used the [Day 12 post-fill netlist](../reports/day12_gds_repair.json)
after checking its SHA-256 digest. The simulator used functional models
without SDF. The last [official GDS workflow](https://github.com/Saiikishen/MultiProtocol_Emulator/actions/runs/51565919823)
covered Day 13.

## Limits and next work

The firmware uses one controller, one chip select and 8-bit MSB-first
words. The target model runs outside the chip. Actual target response
times and board margins remain unmeasured. The fabrication RTL and timing
constraints are unchanged.

**[Day 15](Day15.md)** starts the 100 kHz I2C controller with open-drain signaling,
ACK/NACK handling, repeated START and bounded clock stretching. See the
[remaining checklist](../docs/project-status.md).

AI assisted the implementation, tests and documentation. Independent
wire models, deliberately invalid traces and SRAM readback check the
firmware against observations at the pins.

[Previous day](Day13.md) · [Daily index](README.md)
