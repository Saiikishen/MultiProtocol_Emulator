# GPIO I2C controller

One programmable engine can write to a seven-bit target, read from it, or
combine the two operations with a repeated START. At the 20 MHz project
clock the firmware generates a nominal 100 kHz bus. The dedicated
[host SPI port](host-interface.md) remains available for commands.

Check result word 255 even when the requested byte counts match.
The [cumulative stretch test](protocol-timing.md#cumulative-i2c-blocking)
shows how STOP can time out after the final byte has been recorded.

## Try a register read

From the repository root, use Python 3.11 or later.

```sh
python3 tools/run_i2c_demo.py --address 0x50 --tx 23 --reply a55a --stretch-ticks 37
```

The [demo](../tools/run_i2c_demo.py) loads a real program image and data
through the host model. Only the external [simulated target](../emulator/i2c_target.py)
receives the expected reply. It reconstructs the address and write data
from bus edges, drives SDA for reads and ACKs, and stretches the fifth
clock. The controller must retrieve both bytes through its GPIO inputs.

| Wire event | Who drives or releases SDA |
| --- | --- |
| START, `A0` | Controller sends address `50` with the write bit |
| ACK, `23`, ACK | Target accepts the address and the controller's pointer byte |
| Repeated START, `A1`, ACK | Controller requests a read at the same address, target accepts |
| `A5`, ACK | Target supplies byte one, controller requests another |
| `5A`, NACK | Target supplies byte two, controller signals the end |
| STOP | Controller releases SDA while SCL is high |

The command saves `controller.asm`, `program.hex`, `data.hex` and `result.json`
in `reports/local/i2c/`. Each HEX line holds one word. Set `--output-dir`
to keep different runs. Use an empty hex string to omit one direction.

```sh
python3 tools/run_i2c_demo.py --tx 23c0 --reply "" --stretch-ticks 0
python3 tools/run_i2c_demo.py --tx "" --reply 8081 --stretch-ticks 255
```

The demo checks successful transfers. The [firmware tests](../tests/test_i2c.py)
inject missing ACKs, a stuck bus and stretches that exceed the deadline.

## Load through the host

1. Connect GPIO 0 to SCL and GPIO 1 to SDA. Use external pull-ups on both
   lines and feed their resolved values back to the input pins. Keep
   other drivers off the bus except for the intended open-drain target.
2. With the selected core stopped, use `CONFIG_PINS` with ownership and
   open-drain masks both set to `0x03`. The firmware sets the output latch
   to zero. A one on either bus wire comes from releasing its driver.
3. Upload the [rendered firmware](../emulator/i2c.py) using BEGIN_PROGRAM,
   WRITE_PROGRAM and COMMIT_PROGRAM. The image occupies 158 of 256 instruction
   words. Initialize the header and write payload using WRITE_DATA.
   Data words are 16-bit little-endian, up to 16 words per command.
4. Read and acknowledge any old first-failure record before a new test.
   Start at entry 0. Poll STATUS until the core stops, then read words
   253–255 and the indicated number of receive words. A host START reply
   confirms the command was accepted. The transfer may still be running.
5. For a failure, retain the counters and READ_SNAPSHOT_EXT before clearing
   the record with ACK_SNAPSHOT. Ensure the bus is idle before retrying.
   A peripheral may already have applied an acknowledged write.

| Private data address | Meaning |
| --- | --- |
| 0 | Seven-bit address, unshifted. Choose a valid address for the device. |
| 1, 2 | TX and RX byte counts, each 0–125. At least one must be nonzero. |
| 3–127 | Write data, one byte per word in bits 7–0 |
| 128–252 | Read data, one byte per word, zero extended |
| 253 | Number of acknowledged write payload bytes, excluding addresses |
| 254 | Number of received bytes with all nine clocks complete |
| 255 | Result code, initialized to `FFFF` while the program runs |

For the example, write words `0050 0001 0002 0023` starting at 0. Read
`00A5 005A` at 128 and `0001 0002 0000` at 253. Only the prefix indicated
by word 254 contains fresh read data. Stopping the core externally can
leave a pending result and data from a previous run in unused slots.

| Result | Meaning | Bus behavior |
| ---: | --- | --- |
| 0 | Completed | STOP observed by firmware through released SDA |
| 1 | Address NACK, including the repeated read address | Attempt STOP |
| 2 | Data NACK | Attempt STOP, exclude that byte from the write count |
| 3 | SCL wait expired | Bounded release of both drivers, preserve timeout record |
| 4 | SDA stayed low or the bus failed the idle check | Release both drivers |
| 5 | Invalid address width or lengths | Halt before START |

A timeout while trying to finish a transfer takes priority over an earlier
NACK in the result word. A NACK alone is an ordinary bus response and
does not create a core fault. A failed WAIT saves `WAIT_TIMEOUT` when
the first-failure slot is free.

## Timing and stretching

One tick is 50 ns. In the [assembly](../firmware/i2c/controller.asm.in)
each normal bit has 100 low ticks and 100 high ticks. Delay instructions
balance the paths for loads, stores, byte boundaries and ACK decisions.
The controller samples synchronized SDA at tick 50 of the high phase.
Each START holds SDA low for 100 ticks before pulling SCL low. A repeated
START also reserves 100 ticks from the rising SCL edge to the falling SDA
edge. STOP reserves 100 ticks from rising SCL to rising SDA.

Every SCL release is followed by a bounded WAIT. If release occurs at tick
`C`, WAIT arms at `C + 2`. With the wrapper's two input stages, the first
high sample arrives at `C + 3 + stretch_ticks` under ideal pull-ups. An
event on the deadline wins. The timeout is a per-WAIT operand in the
range 1–65535, set when rendering the program.

| Extra low ticks | First high sample | Outcome with timeout 256 |
| ---: | ---: | --- |
| 254 | C + 257 | Continues |
| 255 | C + 258 | Continues on the deadline |
| 256 | C + 259 | Timeout at C + 258 |

After an SCL timeout the controller waits another 100 ticks before
cleanup, then releases its outputs and halts. This protects a data bit
if the clock returns just after the deadline. A permanently low clock
prevents STOP. If SCL returns during cleanup, a STOP-like edge can have
too little setup time. Treat result 3 as a failed transaction even if
both wires subsequently read high. Recovery of an external target may
require a separate bus-clear procedure.

## Scope

The tests model a single controller, ideal pull-ups and an independent
digital target. There is no multi-controller arbitration, ten-bit address
mode, automatic bus clear or stateful sensor firmware. Analog rise time,
board loading and pad timing need hardware measurements. The
[Day 15 verification record](../reports/day15_verification.json) covers
the tested program, models and local simulations.
