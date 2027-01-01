# Load and reload programs over the SPI host port

The [Python driver](../tools/spi_host.py) controls the dedicated mode-0
host port. It sends the same requests through Linux GPIO or a simulated
Tiny Tapeout wrapper. A separate [Linux adapter](../tools/linux_gpio.py)
handles the physical lines. The [wrapper test](../test/host_driver.py)
checks the protocol through RTL pins. The GPIO binding tests use a fake
device. Board wiring, operating voltage, actual pin timing and silicon
operation still need hardware validation.

The [host timing measurements](host-timing.md) include the request,
READY polls and response fetch. They show how long a rejected RAM
transfer occupies the SPI link while a target core runs.

## Try the example without a board

From the repository root, use Python 3.11 or newer. The first command
assembles the program and checks the configuration before touching GPIO.
The second runs the loader against the RTL using the [simulation setup](regression.md#one-command-after-setup).

```sh
python3 tools/mpe_host.py check firmware/host/bit_count.json
make -C test PWD=. COCOTB_TEST_MODULES=host_driver
python3 -m cocotb_tools.check_results test/results.xml
```

[The configuration](../firmware/host/bit_count.json) runs the [bit counter](../firmware/examples/bit_count.asm)
on core 1. It has 18 instructions with image CRC `140d`. The first data
word gives a length of four. The next four words hold `01 ff aa 55`.
Their bit counts are 1, 8, 4 and 4. Word 255 should contain **17** on halt.

## Load a different program

Each top-level key selects core `"0"` or `"1"`. A two-core configuration
starts both in a single command. Filenames are relative to the JSON file.
Use a copy when experimenting so the checked-in tests keep their reference inputs.

| Field | Meaning |
| --- | --- |
| `program` | Required assembly file ending in `.asm` or a `.hex` file with eight hex digits per line. Maximum 256 instructions. |
| `data` | Up to 256 unsigned 16-bit integers or a filename with four hex digits per line. The host zero-fills the rest. |
| `owner` | Output ownership mask, default 0. Cores must own disjoint lanes. |
| `open_drain` | Subset of `owner` for drive-low or release, default 0. |
| `entry` | Starting instruction index, default 0. It must be inside the image. |

For an example that drives GPIO, generate the SPI controller's firmware
and data with the existing [demo](spi-controller.md). These commands select
mode 3 and a 100-tick half-period. Change the settings or the [assembly
template](../firmware/spi/controller.asm.in) to try different behavior.

```sh
python3 tools/run_spi_demo.py --mode 3 --half-ticks 100 --output-dir reports/local/host-spi
echo '{"0":{"program":"program.hex","data":"data.hex","owner":11}}' > reports/local/host-spi/load.json
python3 tools/mpe_host.py check reports/local/host-spi/load.json
```

The controller owns programmable lanes 0, 1 and 3. Lane 2 receives MISO
from a separate SPI target. The demo supplies a simulated reply. On a
board the connected target must supply its own response. Use the load
command below with that JSON file and `--read 0 1 3` for three returned
bytes. The host checks image format and bounds. The application must
also respect its [payload limits and status words](memory-plan.md#day-24-transfer-limits).

## Connect a Linux host

Provide a running 20 MHz system clock and hold `ena` high. Keep reserved
inputs low. Use a common ground and verify that the board and host I/O
levels match before connection. Provide external bias for inactive CS,
idle-low SCK and inactive reset while host lines are unclaimed. Only
one controller may drive each signal. MISO drives zero while idle and
needs external gating if the wire is shared. See the [pin map](pin-map.md).

| Linux GPIO argument | Wrapper signal | Linux direction |
| --- | --- | --- |
| `--pins` position 1 | `ui_in[0]` active-low CS | Output |
| Position 2 | `ui_in[1]` SCK | Output |
| Position 3 | `ui_in[2]` MOSI | Output |
| Position 4 | `uo_out[0]` MISO | Input |
| Position 5 | `uo_out[1]` READY | Input |
| Optional `--reset` | Dedicated `rst_n` | Output, active low |

Install the [official Python bindings](https://pypi.org/project/gpiod/)
only on the Linux host. The adapter uses a [grouped line request](https://libgpiod.readthedocs.io/en/v2.3/python_line_request.html).
Supply distinct line offsets on one GPIO chip. The following Bash example
uses variables for the actual offsets from your board wiring. Set them
before running it. Use `--reset` only when the host owns the reset line
and you intend to discard previous state.

```bash
python3 -m pip install 'gpiod>=2.0.2,<3'
link=(--chip "$CHIP" --pins "$CS" "$SCK" "$MOSI" "$MISO" "$READY")
python3 tools/mpe_host.py load firmware/host/bit_count.json "${link[@]}" --reset "$RST" --read 1 255 1
python3 tools/mpe_host.py inspect "${link[@]}"
python3 tools/mpe_host.py stop "${link[@]}"
python3 tools/mpe_host.py load firmware/host/bit_count.json "${link[@]}" --read 1 255 1
```

The first load pulses reset. If reset comes from the board, reset it
externally with CS high and SCK low, wait for release, then omit `--reset`.
The last load uses a known idle session and preserves earlier diagnostics
in its output. A hardware reset loses them. A low READY alone cannot tell a
new process whether an earlier command is still in progress.

`inspect` reads status, faults, FIFO counts and the monitor without clearing
them. `stop` stops both cores and reads diagnostics. `--read CORE ADDRESS COUNT`
polls that core until stopped, then fetches the requested data words.
`--polls` defaults to 32 status requests. A timeout leaves the program
running. Check `current.cores` for saved faults and check application status
words before trusting data. Only read initialized memory. Successful
communication alone says nothing about the program's result.

## What a warm reload does

1. Validate both programs, data, ownership and entries locally. Check the
   device's version, widths, chunk sizes and two 256-word banks per core.
2. Disarm the monitor and stop **both cores**, even for a one-core load.
   Save both extended snapshots, status, mailbox counts and the monitor
   record before acknowledgment. The status is the stopped state. Reads
   are separate commands. A live inspection can span several ticks.
3. Acknowledge saved faults, clear the two FIFOs and release both ownership
   masks before assigning new ones. The old monitor configuration can
   remain installed but disarmed. A stopped, unselected core can retain
   its old program and data.
4. For each selected core, issue BEGIN, write consecutive chunks of up to
   eight instructions, check the device cursor and image CRC, then COMMIT.
   BEGIN invalidates the old image. There is no rollback to it.
5. Write and read back all 256 data words in 16-word chunks, apply GPIO
   masks and verify stopped status, image length, validity and released
   outputs. Start only after every selected core passes. Warm loading can
   preserve output latches. Set the intended level before enabling a lane
   with DIR, or use a PIN instruction that sets the level directly.

## If a transaction is interrupted

Use a single owner. Each request has one CS window. Wait for READY, then
send exactly 40 zero bytes under a new CS assertion. The driver checks
the leading zero, frame length, CRC, sequence, status, payload size,
padding and return to idle. The GPIO adapter waits at least one microsecond
per half-cycle. Scheduling can lengthen the wait. The [digital timing
contract](spi-link.md) requires eight system ticks per interval. No board
transfer rate is guaranteed.

- After a READY timeout or a failed GPIO read during a fetch, the same
  Python `SpiHost` instance can call `await host.fetch_pending()`. It waits
  for READY before fetching the known reply. It never reissues the request.
  A lost complete fetch can leave READY low. Do not replay the command.
- If the original process has exited, the reply is corrupt, the device
  reports `INTERNAL_ERROR`, or transaction state is uncertain, restore
  idle levels, explicitly reset and reload. Check for any effects of the
  previous operation on external devices first. Sequence numbers do not
  prevent duplicate execution.
- On a rejected upload, fix the error and begin a fresh load. If verification
  failed before START, both cores stay stopped. Losing the START reply
  leaves execution uncertain. The CLI prints retained diagnostics on
  failure when available. Python callers can read `host.last_diagnostics`.

See the [packet definitions](host-interface.md), [driver tests](../tests/test_spi_host.py)
and [local regression](../reports/day25_regression.json) for the exact cases.
