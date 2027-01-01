# GPIO SPI controller

One programmable core can exchange 1–254 bytes with an external peripheral
in one active-low chip-select window. Each byte travels most significant
bit first. The host sends commands through the separate [mode-0 loader](spi-link.md).
It can fetch the START response while the GPIO transaction is already running.

See the [byte timing comparison](protocol-timing.md) for 200 and 250 kHz
bursts in all four modes, with and without a running peer.

## Run a transfer

From the repository root, use Python 3.11 or later.

```sh
python3 tools/run_spi_demo.py --mode 3 --half-ticks 50 \
  --setup-ticks 63 --hold-ticks 57 --tx 960381 --reply 42d917
```

The [demo](../tools/run_spi_demo.py) loads core 0 with the binary host model.
It first runs the controller alone, then repeats the transfer while core 1
[counts set bits](../firmware/examples/bit_count.asm) in eight bytes.
The model compares every output transition, checks the bytes decoded at
both ends and reads back the expected count of 29 from core 1's SRAM.
An [independent target](../emulator/spi_target.py) changes MISO in response
to observed edges. The supplied reply belongs to this simulated target.

The command writes rendered assembly, `program.hex`, `data.hex` and a
`result.json` timing summary under `reports/local/spi/`. Each HEX line
holds one word. Select a fresh output directory with `--output-dir` to
keep multiple runs.

## Connect the target

| GPIO | Signal | Controller direction | Function |
| --- | --- | --- | --- |
| 0 | SCK | Output | Idle level set by CPOL |
| 1 | MOSI | Output | Controller sends bit 7 first |
| 2 | MISO | Input | Target supplies bit 7 first |
| 3 | CS_N | Output | Low for the entire burst |

Configure ownership `0x0b` and open-drain mask `0x00`. The firmware first
sets the output latch to the idle levels, then enables all three outputs
together. An external pull-up on CS_N keeps the peripheral deselected when
the engine halts or resets. The example uses one target. It does not
implement target firmware, arbitration or detection of a missing device.

| Mode | CPOL | CPHA | First bit | Sample edge | Change data on |
| ---: | ---: | ---: | --- | --- | --- |
| 0 | 0 | 0 | Preloaded | Rising | Falling |
| 1 | 0 | 1 | First rising edge | Falling | Rising |
| 2 | 1 | 0 | Preloaded | Falling | Rising |
| 3 | 1 | 1 | First falling edge | Rising | Falling |

## Program and read back

1. Stop the engine. Save and clear any old failure record, then set CONFIG_PINS.
2. Render the [assembly template](../firmware/spi/controller.asm.in) using
   [controller_source](../emulator/spi.py). Select mode and timing when
   generating the image. The program occupies 56 words in modes 0 and 2,
   or 53 words in modes 1 and 3. Changing mode or timing requires reloading.
3. Follow the [host protocol](host-interface.md). Use BEGIN_PROGRAM, consecutive
   WRITE_PROGRAM requests of up to eight little-endian 32-bit words and
   COMMIT_PROGRAM with the complete image checksum.
4. Use WRITE_DATA requests of up to 16 little-endian 16-bit words. Put
   the byte count in DATA[0] and one outgoing byte in the low eight bits
   of each subsequent word. Set up the peripheral before START at PC 0.
5. Poll STATUS until stopped, check READ_SNAPSHOT_EXT, then read DATA[255].
   On a normal completion it equals DATA[0]. DATA[1..count] now contains
   the received bytes with clear upper bits. Rewrite the outgoing data
   before repeating a transfer.

DATA[255] is cleared before count validation. Invalid counts cause HALT
without enabling outputs. In a valid burst the engine stores each received
byte before updating the count. A host STOP immediately releases the pins
and can interrupt this sequence. Only the count-confirmed prefix should be
used, and the target may require recovery. Do not assume that a partial
transaction obeys the normal select hold time.

## Timing contract

At 20 MHz one tick is 50 ns. A half-period of H ticks gives
`SCK = 20,000,000 / (2 × H)` Hz. All timing inputs are integers.

| Parameter | Range in ticks | Measurement |
| --- | ---: | --- |
| `--half-ticks` | 40–65,535 | Between adjacent SCK edges, including byte boundaries |
| `--setup-ticks` | 6–65,535 | CS_N falling to first SCK edge |
| `--hold-ticks` | 20–65,535 | Last SCK edge to CS_N rising |

The controller also waits H ticks before selecting and H ticks after
deselecting. For N bytes, CS_N stays low for
`setup + (16 × N − 1) × H + hold` ticks. The default three-byte example
has 48 edges and holds CS_N low for 2,470 ticks, or 123.5 µs.

The loop takes 26 ticks from a sample edge to the next launch within a
byte and 39 ticks across a byte boundary before adding the programmed
SLEEP stalls. The second path includes a three-tick load and two stores.
The firmware compensates the two paths separately. The IN instruction
executes two clocks after the sample edge so it reads the matching
two-stage synchronized GPIO sample. A target still has to meet physical
setup and hold margins.

The model checks half-periods of 40, 43, 50 and 100 ticks. The external
pin regression uses 50 ticks (200 kHz) in all four modes. The accepted
parameter ranges are firmware limits. Actual pad delays, peripheral
response time and board signal quality require hardware measurement.
