# Full-duplex UART on two programmable cores

Core 0 transmits on GPIO 0. Core 1 receives an independent stream on GPIO 1.
The SPI host uses its [dedicated pins](pin-map.md). D1 is a finite burst
test. Both cores run from private SRAM without a host refill during a burst.

The [byte timing comparison](protocol-timing.md) measures 8E1 transmit
and receive service gaps with the incoming rate up to 2% above or below
115200 baud.

## Run D1

From the repository root with Python 3.11 or later, run

```sh
python3 tools/run_uart_demo.py --framing 8E1 --baud 115200 \
  --tx 00ffa51381 --rx 9300e742ff --output-dir reports/local/uart
```

The [demo](../tools/run_uart_demo.py) loads through the binary host model,
runs each direction separately and then starts both together. It compares
every driven TX tick with independently encoded wire bits, checks the RX
words over the host interface and compares both halt times. An unexpected
drive, early halt, missing byte, record error or core snapshot fails the run.
Use `--ppm -20000` or `--ppm 20000` to change the incoming bit rate by
−2% or +2% relative to nominal. Incoming bit boundaries use a fractional
clock and an independent starting phase.

The output directory contains `tx.asm`, `rx.asm`, two program images, two
initial data images and `result.json`. The model performs host transactions
between ticks. The [pin tests](../test/README.md) exercise the physical
SPI interface in digital simulation.

## Configure a burst

1. Choose one of 8N1, 8E1 or 8N2. The [generator](../emulator/uart.py)
   renders the [transmitter](../firmware/uart/tx.asm.in) and
   [receiver](../firmware/uart/rx.asm.in) for a 20 MHz system clock.
   Assemble the rendered files, or use the generated program images.
2. Stop both engines. Clear any previous failure records after saving them.
   Set CONFIG_PINS to `01 00` on core 0 and `00 00` on core 1. Attach a
   separate receiver to GPIO 0 and an idle-high transmitter to GPIO 1.
   GPIO 0 is high impedance outside the burst. Use a pull-up if the
   receiving device needs a defined idle level then.
3. Use the [host protocol](host-interface.md) to upload each program.
   Program HEX files contain one 32-bit word per line. Send words little
   endian in blocks of at most eight and commit the CRC over the full image.
   Write the data HEX files from address zero as 16-bit little-endian
   words, up to 16 per request. Only the transmitter needs payload data.
4. Issue START_BOTH at entry zero. Allow an idle-high bit before the first
   falling edge on GPIO 1. The time to fetch the START_BOTH reply can
   exceed a frame time. Arrange external traffic before waiting for READY.
   STATUS is permitted during execution. Read DATA only on a stopped core.
5. Check the RX counters first, then read only completed records. Check
   READ_SNAPSHOT_EXT for a wait timeout. A restart resets the two counters
   in firmware. Earlier SRAM payload beyond the completed count is stale.

| Data address | Core 0 TX | Core 1 RX |
| --- | --- | --- |
| 0 | Number of bytes to send, 1–253 | Number of records requested, 1–253 |
| 1–253 | One byte per word, low byte first | Bits 7–0 hold the byte, bit 8 flags even parity error, bit 9 flags framing error |
| 254 | Unused | Number of rejected false starts |
| 255 | Unused | Number of complete records, including flagged bytes |

A count outside 1–253 stops before the first start bit. Supply a valid
count on each core. The two counts can differ.

## Timing and resource limits

| Requested baud | Ticks per bit | Generated TX baud | Error |
| ---: | ---: | ---: | ---: |
| 9,600 | 2,083 | 9,601.536 | +0.016% |
| 19,200 | 1,042 | 19,193.858 | −0.032% |
| 115,200 | 174 | 114,942.529 | −0.223% |

| Format | Data and check bits | TX words | RX words |
| --- | --- | ---: | ---: |
| 8N1 | 8 data, 1 stop | 29 | 49 |
| 8E1 | 8 data, even parity, 1 stop | 31 | 55 |
| 8N2 | 8 data, 2 stops | 29 | 52 |

Each image fits its own 256-word instruction bank. The generator accounts
for two ticks per normal instruction, three for LD and the additional stall
ticks in SLEEP. TX enables the line high for one bit, transmits LSB first
without gaps between frames and releases after the complete final stop.
The last frame and the next-byte load take different instruction paths
with the same stop duration.

RX qualifies high before waiting for low and checks the start at half a
bit, rounded down. It then takes one sample per bit. Sampling is relative
to the synchronized input. A high start sample increments the reject count
without consuming a record. Sixteen rejects during a burst stop RX. Either
wait can time out after 65,535 ticks (3.27675 ms), including a line stuck
low or no incoming start. The hardware saves WAIT_TIMEOUT and RX halts.
A byte with a parity or framing error instead consumes a record, retains
the byte and can carry both flags. RX checks both stops in 8N2. After an
invalid low stop, provide at least one high idle bit before retrying.

The tested clock offsets are discrete model cases. They do not establish
a continuous tolerance guarantee, noise immunity or measured pad timing.
The pin test covers 8E1 at 174 clocks per bit. All three formats also run
on the direct-core RTL at that divider. No board measurement is claimed.
